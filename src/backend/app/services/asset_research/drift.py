"""Lightweight drift monitors and separated 3-counter shadow-schedule telemetry."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from scipy.stats import ks_2samp
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset_forecast import AssetTermForecast
from app.models.asset_research import (
    AssetSignalOutcome,
    AssetSignalPrediction,
    AssetSignalRun,
)
from app.services.asset_research.calendar import STANDARD_HORIZON_CODES


@dataclass(frozen=True, slots=True)
class DriftReport:
    """Machine-readable drift result with a fail-closed promotion signal."""

    reference_count: int
    current_count: int
    prediction_drift_psd: float
    calibration_drift_psd: float
    data_drift_psd: float
    psd_threshold: float
    flagged: bool


@dataclass(frozen=True, slots=True)
class ShadowScheduleMonitoringSnapshot:
    """Separated 3-counter shadow schedule disclosure (IT209-25 / FR-10 + E5-SHADOW).

    Separates:
    1. ``trigger_count`` — all schedule fire/retry/duplicate/fenced trigger attempts;
    2. ``predictions_emitted_count`` — distinct immutable prediction batches committed;
    3. ``outcomes_matured_count`` — genuinely matured & ``SCORED`` horizon outcomes
       (never conflated with emitted predictions or unmatured ``180d/365d`` cohorts).
    """

    trigger_count: int
    predictions_emitted_count: int
    outcomes_matured_count: int
    duplicate_reused_triggers_count: int
    failed_triggers_count: int
    lease_fenced_rejections_count: int
    term_outcomes_matured_count: int
    term_outcomes_pending_count: int
    term_outcomes_matured_by_horizon: dict[str, int]
    term_outcomes_pending_by_horizon: dict[str, int]
    pending_wall_clock_horizons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "trigger_count": self.trigger_count,
            "predictions_emitted_count": self.predictions_emitted_count,
            "outcomes_matured_count": self.outcomes_matured_count,
            "duplicate_reused_triggers_count": self.duplicate_reused_triggers_count,
            "failed_triggers_count": self.failed_triggers_count,
            "lease_fenced_rejections_count": self.lease_fenced_rejections_count,
            "term_outcomes_matured_count": self.term_outcomes_matured_count,
            "term_outcomes_pending_count": self.term_outcomes_pending_count,
            "term_outcomes_matured_by_horizon": dict(self.term_outcomes_matured_by_horizon),
            "term_outcomes_pending_by_horizon": dict(self.term_outcomes_pending_by_horizon),
            "pending_wall_clock_horizons": list(self.pending_wall_clock_horizons),
        }


async def collect_shadow_schedule_monitoring(
    db: AsyncSession,
    *,
    schedule_id: str | None = None,
    canonical_id: str | None = None,
    asset_type: str | None = None,
    owner_scope: str | None = None,
    min_matured_for_promotion: int = 60,
    lease_fenced_rejections_count: int = 0,
) -> ShadowScheduleMonitoringSnapshot:
    """Compute separated ``trigger_count``, ``predictions_emitted_count``, and ``outcomes_matured_count``."""
    run_stmt = select(AssetSignalRun).where(AssetSignalRun.schedule_id.is_not(None))
    if schedule_id is not None:
        run_stmt = run_stmt.where(AssetSignalRun.schedule_id == schedule_id)
    if asset_type is not None:
        run_stmt = run_stmt.where(AssetSignalRun.asset_type == asset_type)
    if owner_scope is not None:
        run_stmt = run_stmt.where(AssetSignalRun.owner_scope == owner_scope)

    runs = list((await db.execute(run_stmt)).scalars().all())
    if canonical_id is not None and runs:
        filtered_runs: list[AssetSignalRun] = []
        pred_ids_all = [r.prediction_id for r in runs if r.prediction_id is not None]
        pred_canon_map: dict[str, str] = {}
        if pred_ids_all:
            pred_rows = (
                await db.execute(
                    select(AssetSignalPrediction.id, AssetSignalPrediction.canonical_id).where(
                        AssetSignalPrediction.id.in_(pred_ids_all)
                    )
                )
            ).all()
            pred_canon_map = {str(pid): str(cid) for pid, cid in pred_rows}
        for run in runs:
            cfg_canon = str((run.schedule_config_json or {}).get("canonical_id") or "")
            linked_canon = pred_canon_map.get(str(run.prediction_id or ""), "")
            if cfg_canon == canonical_id or linked_canon == canonical_id:
                filtered_runs.append(run)
        runs = filtered_runs

    duplicate_hits = 0
    failed_count = 0
    reused_runs = 0
    emitted_prediction_ids: set[str] = set()
    linked_prediction_ids: set[str] = set()

    for run in runs:
        counts = run.counts_json or {}
        dup = max(0, int(counts.get("duplicate_triggers") or 0))
        duplicate_hits += dup
        if run.status == "FAILED":
            failed_count += 1
        elif run.status == "SUCCEEDED" and run.prediction_id is not None:
            pid = str(run.prediction_id)
            linked_prediction_ids.add(pid)
            if run.prediction_link_role == "CREATED":
                emitted_prediction_ids.add(pid)
            elif run.prediction_link_role == "REUSED":
                reused_runs += 1

    # Fallback if a legacy row reused an already-existing prediction without a CREATED run in filter scope
    if not emitted_prediction_ids and linked_prediction_ids:
        emitted_prediction_ids = set(linked_prediction_ids)

    fenced_count = max(0, int(lease_fenced_rejections_count))
    trigger_count = len(runs) + duplicate_hits + fenced_count
    predictions_emitted_count = len(emitted_prediction_ids)

    matured_by_h: dict[str, int] = dict.fromkeys(STANDARD_HORIZON_CODES, 0)
    pending_by_h: dict[str, int] = dict.fromkeys(STANDARD_HORIZON_CODES, 0)
    term_matured_total = 0
    term_pending_total = 0
    legacy_scored_total = 0
    has_term_forecasts = False

    if emitted_prediction_ids:
        tf_count_rows = list(
            (
                await db.execute(
                    select(AssetTermForecast.id).where(
                        AssetTermForecast.prediction_id.in_(emitted_prediction_ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        has_term_forecasts = bool(tf_count_rows)

        outcomes = list(
            (
                await db.execute(
                    select(AssetSignalOutcome).where(
                        AssetSignalOutcome.prediction_id.in_(emitted_prediction_ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        matured_counter: Counter[str] = Counter()
        pending_counter: Counter[str] = Counter()
        for out in outcomes:
            is_term = str(out.outcome_kind).endswith(".term_distribution")
            if is_term:
                if out.status == "SCORED":
                    term_matured_total += 1
                    matured_counter[out.horizon_code] += 1
                elif out.status == "PENDING":
                    term_pending_total += 1
                    pending_counter[out.horizon_code] += 1
            elif out.status == "SCORED":
                legacy_scored_total += 1

        for h in STANDARD_HORIZON_CODES:
            matured_by_h[h] = int(matured_counter.get(h, 0))
            pending_by_h[h] = int(pending_counter.get(h, 0))

    outcomes_matured_count = term_matured_total if has_term_forecasts else legacy_scored_total
    pending_wall_clock = tuple(
        h for h in STANDARD_HORIZON_CODES if matured_by_h.get(h, 0) < min_matured_for_promotion
    )

    return ShadowScheduleMonitoringSnapshot(
        trigger_count=trigger_count,
        predictions_emitted_count=predictions_emitted_count,
        outcomes_matured_count=outcomes_matured_count,
        duplicate_reused_triggers_count=duplicate_hits + reused_runs,
        failed_triggers_count=failed_count,
        lease_fenced_rejections_count=fenced_count,
        term_outcomes_matured_count=term_matured_total,
        term_outcomes_pending_count=term_pending_total,
        term_outcomes_matured_by_horizon=matured_by_h,
        term_outcomes_pending_by_horizon=pending_by_h,
        pending_wall_clock_horizons=pending_wall_clock,
    )


def detect_drift(
    *,
    reference_probabilities: Sequence[float],
    current_probabilities: Sequence[float],
    reference_actual_rates: Sequence[float],
    current_actual_rates: Sequence[float],
    reference_feature_values: Sequence[float],
    current_feature_values: Sequence[float],
    psd_threshold: float = 0.1,
) -> DriftReport:
    """Detect drift using bounded two-sample PSI-style distances."""
    prediction_distance = _psd(reference_probabilities, current_probabilities)
    calibration_distance = _psd(reference_actual_rates, current_actual_rates)
    data_distance = _psd(reference_feature_values, current_feature_values)
    flagged = (
        max(
            prediction_distance,
            calibration_distance,
            data_distance,
        )
        > psd_threshold
    )
    return DriftReport(
        reference_count=len(reference_probabilities),
        current_count=len(current_probabilities),
        prediction_drift_psd=prediction_distance,
        calibration_drift_psd=calibration_distance,
        data_drift_psd=data_distance,
        psd_threshold=psd_threshold,
        flagged=flagged,
    )


def _psd(reference: Sequence[float], current: Sequence[float]) -> float:
    if not reference or not current:
        return 1.0
    try:
        result = ks_2samp(reference, current)
        return max(0.0, min(1.0, 1.0 - result.pvalue))
    except (TypeError, ValueError):
        return 1.0
