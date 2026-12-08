"""Historical maturity-anchored scoring for multi-horizon distributions and auxiliary projections (IT209-09)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset_forecast import AssetTermForecast, AssetTermMetricProjection
from app.models.asset_research import (
    AssetInstrument,
    AssetSignalOutcome,
    AssetSignalPrediction,
    AssetSourceSnapshot,
)
from app.schemas.asset_research import InstrumentIdentity, RawAssetSnapshot
from app.services.asset_research.term_outcome_quotes import (
    DEFAULT_MATURITY_GRACE_PERIOD as DEFAULT_MATURITY_GRACE_PERIOD,
)
from app.services.asset_research.term_outcome_quotes import (
    TERM_DISTRIBUTION_EVALUATOR_VERSION as TERM_DISTRIBUTION_EVALUATOR_VERSION,
)
from app.services.asset_research.term_outcome_quotes import (
    _as_utc,
    _extract_primary_price,
    _interval_hit,
    _parse_dt,
    _pinball_losses,
    _score_auxiliary_projection,
    _top_level_observation_ts,
)
from app.services.asset_research.term_outcome_quotes import (
    extract_maturity_observation_time as extract_maturity_observation_time,
)
from app.services.asset_research.term_outcome_quotes import (
    is_term_distribution_outcome as is_term_distribution_outcome,
)


async def score_term_distribution_outcomes_for_maturity(
    db: AsyncSession,
    *,
    prediction: AssetSignalPrediction,
    entry_snapshot: AssetSourceSnapshot,
    entry_identity: InstrumentIdentity,
    observed_snapshot: RawAssetSnapshot | None,
    target_maturity_at: datetime,
    evaluated_at: datetime,
    grace_period: timedelta = DEFAULT_MATURITY_GRACE_PERIOD,
) -> list[AssetSignalOutcome]:
    """Score pending term-distribution outcomes matching ``target_maturity_at``."""
    target_utc = _as_utc(target_maturity_at)
    eval_utc = _as_utc(evaluated_at)
    if eval_utc < target_utc:
        return []

    forecasts = list(
        (
            await db.execute(
                select(AssetTermForecast).where(AssetTermForecast.prediction_id == prediction.id)
            )
        ).scalars()
    )
    if not forecasts:
        return []
    forecast_by_horizon = {tf.horizon_code: tf for tf in forecasts}
    forecast_ids = [tf.id for tf in forecasts]
    projections = list(
        (
            await db.execute(
                select(AssetTermMetricProjection).where(
                    AssetTermMetricProjection.term_forecast_id.in_(forecast_ids)
                )
            )
        ).scalars()
    )
    projections_by_forecast: dict[str, list[AssetTermMetricProjection]] = {}
    for proj in projections:
        projections_by_forecast.setdefault(proj.term_forecast_id, []).append(proj)

    pending_outcomes = list(
        (
            await db.execute(
                select(AssetSignalOutcome)
                .where(
                    AssetSignalOutcome.prediction_id == prediction.id,
                    AssetSignalOutcome.status == "PENDING",
                    AssetSignalOutcome.maturity_at.is_not(None),
                )
                .order_by(AssetSignalOutcome.horizon_code, AssetSignalOutcome.id)
            )
        ).scalars()
    )
    due_for_target = [
        out
        for out in pending_outcomes
        if out.maturity_at is not None
        and _as_utc(out.maturity_at) == target_utc
        and is_term_distribution_outcome(out, forecast_by_horizon)
    ]
    if not due_for_target:
        return []

    if (
        entry_identity.canonical_id != prediction.canonical_id
        or entry_identity.asset_type != prediction.asset_type
        or entry_identity.metadata_version != prediction.identity_version
    ):
        for out in due_for_target:
            out.status = "UNSCORABLE"
            out.reason_codes_json = ["COMMON.OUTCOME_IDENTITY_MISMATCH"]
            out.scored_at = eval_utc
        await db.flush()
        return due_for_target

    if observed_snapshot is not None and (
        observed_snapshot.identity.canonical_id != prediction.canonical_id
        or observed_snapshot.identity.asset_type != prediction.asset_type
        or observed_snapshot.identity.metadata_version != prediction.identity_version
    ):
        for out in due_for_target:
            out.status = "UNSCORABLE"
            out.reason_codes_json = ["COMMON.OUTCOME_IDENTITY_MISMATCH"]
            out.scored_at = eval_utc
        await db.flush()
        return due_for_target

    exit_observed_at = (
        extract_maturity_observation_time(observed_snapshot, target_maturity_at=target_utc)
        if observed_snapshot is not None
        else None
    )
    if observed_snapshot is None or exit_observed_at is None:
        if eval_utc - target_utc <= grace_period:
            for out in due_for_target:
                out.reason_codes_json = ["COMMON.MATURITY_OBSERVATION_PENDING"]
            await db.flush()
            return due_for_target
        for out in due_for_target:
            out.status = "UNSCORABLE"
            out.reason_codes_json = ["COMMON.MATURITY_OBSERVATION_MISSING"]
            out.scored_at = eval_utc
        await db.flush()
        return due_for_target

    license_status = str(
        observed_snapshot.source_manifest.get("license_status") or "UNKNOWN"
    ).upper()
    if license_status not in {"APPROVED", "RESEARCH_APPROVED"}:
        for out in due_for_target:
            out.status = "UNSCORABLE"
            out.reason_codes_json = ["COMMON.SOURCE_LICENSE_BLOCKED"]
            out.scored_at = eval_utc
        await db.flush()
        return due_for_target

    raw_entry_payload = dict(entry_snapshot.raw_fields_json or {})
    entry_fields = (
        dict(raw_entry_payload["fields"])
        if isinstance(raw_entry_payload.get("fields"), Mapping)
        else raw_entry_payload
    )
    entry_history = (
        [r for r in raw_entry_payload.get("history_rows", []) if isinstance(r, Mapping)]
        if isinstance(raw_entry_payload.get("history_rows"), list)
        else []
    )
    observed_fields = dict(observed_snapshot.raw_fields or {})
    observed_history = [r for r in (observed_snapshot.history_rows or []) if isinstance(r, Mapping)]

    top_ts = _top_level_observation_ts(observed_fields)
    rescheduled_from = _parse_dt(observed_fields.get("rescheduled_from_maturity_at"))
    allow_top_level = bool(
        (
            _as_utc(observed_snapshot.cutoff_at) == target_utc
            and (top_ts is None or top_ts == target_utc)
        )
        or top_ts == target_utc
        or (rescheduled_from == target_utc and top_ts is not None and top_ts > target_utc)
    )

    for out in due_for_target:
        _apply_due_term_outcome_score(
            out=out,
            tf=forecast_by_horizon[out.horizon_code],
            projections=projections_by_forecast.get(forecast_by_horizon[out.horizon_code].id, []),
            prediction=prediction,
            entry_fields=entry_fields,
            entry_history=entry_history,
            entry_identity=entry_identity,
            observed_snapshot=observed_snapshot,
            observed_fields=observed_fields,
            observed_history=observed_history,
            target_utc=target_utc,
            eval_utc=eval_utc,
            exit_observed_at=exit_observed_at,
            allow_top_level=allow_top_level,
            grace_period=grace_period,
        )

    await db.flush()
    return due_for_target


def _apply_due_term_outcome_score(
    *,
    out: AssetSignalOutcome,
    tf: AssetTermForecast,
    projections: Sequence[AssetTermMetricProjection],
    prediction: AssetSignalPrediction,
    entry_fields: Mapping[str, object],
    entry_history: Sequence[Mapping[str, object]],
    entry_identity: InstrumentIdentity,
    observed_snapshot: RawAssetSnapshot,
    observed_fields: Mapping[str, object],
    observed_history: Sequence[Mapping[str, object]],
    target_utc: datetime,
    eval_utc: datetime,
    exit_observed_at: datetime,
    allow_top_level: bool,
    grace_period: timedelta,
) -> None:
    if tf.disclosure_tier == "INSUFFICIENT_DATA":
        out.status = "UNSCORABLE"
        out.reason_codes_json = list(tf.reason_codes_json or ["COMMON.INSUFFICIENT_DATA"])
        out.scored_at = eval_utc
        return

    entry_quote = (
        (Decimal(str(tf.base_reference_value)), tf.return_basis)
        if tf.base_reference_value is not None and Decimal(str(tf.base_reference_value)) > 0
        else _extract_primary_price(
            asset_type=prediction.asset_type,
            fields=entry_fields,
            history_rows=entry_history,
            target_at=prediction.as_of_at,
            is_entry=True,
            identity=entry_identity,
            allow_top_level_fields=True,
        )
    )
    exit_quote = _extract_primary_price(
        asset_type=prediction.asset_type,
        fields=observed_fields,
        history_rows=observed_history,
        target_at=target_utc,
        is_entry=False,
        identity=observed_snapshot.identity,
        allow_top_level_fields=allow_top_level,
    )
    if entry_quote is None or exit_quote is None:
        if eval_utc - target_utc <= grace_period:
            out.reason_codes_json = ["COMMON.MATURITY_OBSERVATION_PENDING"]
            return
        out.status = "UNSCORABLE"
        out.reason_codes_json = ["COMMON.MATURITY_OBSERVATION_MISSING"]
        out.scored_at = eval_utc
        return

    entry_price, entry_basis = entry_quote
    exit_price, exit_basis = exit_quote
    gross_return = exit_price / entry_price - Decimal("1")
    total_cost = Decimal(str(tf.cost_rate_assumed or 0))
    net_return = gross_return - total_cost
    tau = Decimal(str(tf.neutral_band_tau or 0))

    actual_return_f = float(gross_return)
    actual_band = "UP" if gross_return > tau else "DOWN" if gross_return < -tau else "FLAT"
    actual_gross_up = bool(gross_return > Decimal("0"))

    ret_quantiles = (
        tf.return_quantiles_json if isinstance(tf.return_quantiles_json, Mapping) else {}
    )
    in_p10_p90 = _interval_hit(actual_return_f, ret_quantiles, "p10", "p90")
    in_p25_p75 = _interval_hit(actual_return_f, ret_quantiles, "p25", "p75")
    pinball = _pinball_losses(actual_return_f, ret_quantiles)

    prob_applicable = tf.disclosure_tier != "SCENARIO_CONE_ONLY" and all(
        p is not None
        for p in (
            tf.up_probability,
            tf.flat_probability,
            tf.down_probability,
            tf.gross_up_probability,
        )
    )
    brier_score: float | None = None
    gross_up_brier: float | None = None
    log_loss: float | None = None
    success_label: bool | None = None
    if prob_applicable:
        probs_map = {
            "UP": float(tf.up_probability),  # type: ignore[arg-type]
            "FLAT": float(tf.flat_probability),  # type: ignore[arg-type]
            "DOWN": float(tf.down_probability),  # type: ignore[arg-type]
        }
        brier_score = (
            sum((probs_map[k] - float(k == actual_band)) ** 2 for k in ("UP", "FLAT", "DOWN")) / 3.0
        )
        gross_up_brier = (float(tf.gross_up_probability) - float(actual_gross_up)) ** 2  # type: ignore[arg-type]
        log_loss = -math.log(max(min(probs_map[actual_band], 1.0), 1e-15))
        success_label = max(probs_map, key=lambda k: probs_map[k]) == actual_band

    aux_source_fields = observed_fields if allow_top_level else {}
    aux_results = [
        _score_auxiliary_projection(
            proj,
            entry_fields=entry_fields,
            observed_fields=aux_source_fields,
            identity=entry_identity,
            exit_observed_at=exit_observed_at,
        )
        for proj in projections
    ]

    out.status = "SCORED"
    out.maturity_reason = tf.maturity_reason or out.maturity_reason or "HORIZON_REACHED"
    out.entry_at = _as_utc(prediction.as_of_at)
    out.exit_at = exit_observed_at
    out.entry_price = entry_price
    out.entry_price_basis = entry_basis
    out.exit_price = exit_price
    out.exit_price_basis = exit_basis
    out.currency = tf.currency or observed_snapshot.identity.currency
    out.gross_return = gross_return
    out.net_return = net_return
    out.total_cost = total_cost
    out.success_label = success_label
    out.reason_codes_json = []
    out.scored_at = eval_utc
    out.metrics_json = {
        "primary_metric_code": tf.primary_metric_code,
        "requested_horizon_code": tf.requested_horizon_code,
        "effective_horizon_code": tf.effective_horizon_code,
        "disclosure_tier": tf.disclosure_tier,
        "actual_return": actual_return_f,
        "actual_net_return": float(net_return),
        "actual_band_label": actual_band,
        "actual_gross_up": actual_gross_up,
        "neutral_band_tau": float(tau),
        "in_p10_p90": in_p10_p90,
        "in_p25_p75": in_p25_p75,
        "pinball_losses": pinball,
        "probability_metrics_applicable": prob_applicable,
        "brier_score": brier_score,
        "gross_up_brier_score": gross_up_brier,
        "log_loss": log_loss,
        "entry_at": _as_utc(prediction.as_of_at).isoformat(),
        "maturity_at": target_utc.isoformat(),
        "exit_observed_at": exit_observed_at.isoformat(),
        "scored_at": eval_utc.isoformat(),
        "canonical_id": prediction.canonical_id,
        "auxiliary_outcomes": aux_results,
    }


@dataclass(frozen=True, slots=True)
class TermDistributionAggregateReport:
    """Deduplicated distribution scorecard separating interval vs probability denominators."""

    n_total_scored_rows: int
    n_deduplicated_events: int
    n_interval_scored: int
    n_probability_scored: int
    interval_80_coverage: float | None
    interval_50_coverage: float | None
    mean_brier_score: float | None
    mean_log_loss: float | None


def aggregate_term_distribution_scorecard(
    outcomes: Sequence[AssetSignalOutcome],
    *,
    dedupe_expiry_capped_horizons: bool = True,
) -> TermDistributionAggregateReport:
    """Aggregate scored term-distribution outcomes with exit-event deduplication."""
    scored = [out for out in outcomes if out.status == "SCORED"]
    deduped_by_event: dict[tuple[str, ...], AssetSignalOutcome] = {}
    horizon_rank = {"1d": 1, "7d": 2, "30d": 3, "90d": 4, "180d": 5, "365d": 6}
    ordered = sorted(
        scored,
        key=lambda o: (
            horizon_rank.get(o.horizon_code, 99),
            _as_utc(o.entry_at).isoformat() if o.entry_at else "",
            str(o.id or ""),
        ),
    )
    for out in ordered:
        metrics = out.metrics_json if isinstance(out.metrics_json, Mapping) else {}
        canonical_id = str(metrics.get("canonical_id") or out.prediction_id)
        primary_metric = str(metrics.get("primary_metric_code") or out.outcome_kind)
        entry_iso = (
            str(metrics.get("entry_at"))
            if metrics.get("entry_at")
            else (_as_utc(out.entry_at).isoformat() if out.entry_at else "")
        )
        maturity_iso = (
            str(metrics.get("maturity_at"))
            if metrics.get("maturity_at")
            else (_as_utc(out.maturity_at).isoformat() if out.maturity_at else out.horizon_code)
        )
        event_key: tuple[str, ...] = (
            (canonical_id, primary_metric, entry_iso, maturity_iso)
            if dedupe_expiry_capped_horizons
            else (canonical_id, out.horizon_code, primary_metric, entry_iso, maturity_iso)
        )
        if event_key not in deduped_by_event:
            deduped_by_event[event_key] = out

    interval_80_hits: list[float] = []
    interval_50_hits: list[float] = []
    briers: list[float] = []
    log_losses: list[float] = []

    for out in deduped_by_event.values():
        metrics = out.metrics_json if isinstance(out.metrics_json, Mapping) else {}
        hit_80 = metrics.get("in_p10_p90")
        hit_50 = metrics.get("in_p25_p75")
        if isinstance(hit_80, bool):
            interval_80_hits.append(1.0 if hit_80 else 0.0)
        if isinstance(hit_50, bool):
            interval_50_hits.append(1.0 if hit_50 else 0.0)

        if metrics.get("probability_metrics_applicable") is True:
            brier = metrics.get("brier_score")
            ll = metrics.get("log_loss")
            if (
                isinstance(brier, (int, float))
                and not isinstance(brier, bool)
                and math.isfinite(brier)
            ):
                briers.append(float(brier))
            if isinstance(ll, (int, float)) and not isinstance(ll, bool) and math.isfinite(ll):
                log_losses.append(float(ll))

    return TermDistributionAggregateReport(
        n_total_scored_rows=len(scored),
        n_deduplicated_events=len(deduped_by_event),
        n_interval_scored=len(interval_80_hits),
        n_probability_scored=len(briers),
        interval_80_coverage=(
            sum(interval_80_hits) / len(interval_80_hits) if interval_80_hits else None
        ),
        interval_50_coverage=(
            sum(interval_50_hits) / len(interval_50_hits) if interval_50_hits else None
        ),
        mean_brier_score=(sum(briers) / len(briers) if briers else None),
        mean_log_loss=(sum(log_losses) / len(log_losses) if log_losses else None),
    )


async def score_term_distribution_outcomes_by_id(
    db: AsyncSession,
    *,
    prediction_id: str,
    observed_snapshot: RawAssetSnapshot | None = None,
    target_maturity_at: datetime | None = None,
    evaluated_at: datetime | None = None,
    grace_period: timedelta = DEFAULT_MATURITY_GRACE_PERIOD,
) -> list[AssetSignalOutcome]:
    """Load prediction/entry snapshot and score due ``AssetTermForecast`` outcomes."""
    prediction = await db.get(AssetSignalPrediction, prediction_id)
    if prediction is None:
        return []
    entry_snapshot = await db.get(AssetSourceSnapshot, prediction.snapshot_id)
    if entry_snapshot is None:
        return []
    entry_instrument = await db.get(AssetInstrument, entry_snapshot.instrument_id)
    entry_identity: InstrumentIdentity | None = None
    if entry_instrument is not None:
        try:
            entry_identity = InstrumentIdentity.model_validate(entry_instrument.identity_json)
        except ValueError:
            entry_identity = None
    resolved_target = _as_utc(
        target_maturity_at
        if target_maturity_at is not None
        else (observed_snapshot.cutoff_at if observed_snapshot is not None else datetime.now(UTC))
    )
    resolved_eval = _as_utc(
        evaluated_at
        if evaluated_at is not None
        else (
            max(resolved_target, _as_utc(observed_snapshot.cutoff_at))
            if observed_snapshot is not None
            else resolved_target
        )
    )
    if entry_identity is None:
        due = list(
            (
                await db.execute(
                    select(AssetSignalOutcome).where(
                        AssetSignalOutcome.prediction_id == prediction.id,
                        AssetSignalOutcome.status == "PENDING",
                        AssetSignalOutcome.maturity_at == resolved_target,
                    )
                )
            ).scalars()
        )
        for out in due:
            out.status = "UNSCORABLE"
            out.reason_codes_json = ["COMMON.OUTCOME_ENTRY_IDENTITY_MISSING"]
            out.scored_at = resolved_eval
        await db.flush()
        return due
    return await score_term_distribution_outcomes_for_maturity(
        db,
        prediction=prediction,
        entry_snapshot=entry_snapshot,
        entry_identity=entry_identity,
        observed_snapshot=observed_snapshot,
        target_maturity_at=resolved_target,
        evaluated_at=resolved_eval,
        grace_period=grace_period,
    )


async def partition_and_score_due_term_outcomes(
    db: AsyncSession,
    *,
    prediction: AssetSignalPrediction,
    entry_snapshot: AssetSourceSnapshot,
    entry_identity: InstrumentIdentity | None,
    outcomes: Sequence[AssetSignalOutcome],
    observed_snapshot: RawAssetSnapshot,
) -> list[AssetSignalOutcome]:
    """Score due term outcomes and return remaining pending legacy outcomes."""
    forecasts = list(
        (
            await db.execute(
                select(AssetTermForecast).where(AssetTermForecast.prediction_id == prediction.id)
            )
        ).scalars()
    )
    forecast_by_horizon = {tf.horizon_code: tf for tf in forecasts}
    if forecast_by_horizon and entry_identity is not None:
        obs_cutoff = _as_utc(observed_snapshot.cutoff_at)
        due_mats = sorted(
            {
                _as_utc(out.maturity_at)
                for out in outcomes
                if out.status == "PENDING"
                and out.maturity_at is not None
                and _as_utc(out.maturity_at) <= obs_cutoff
                and is_term_distribution_outcome(out, forecast_by_horizon)
            }
        )
        for mat_at in due_mats:
            await score_term_distribution_outcomes_for_maturity(
                db,
                prediction=prediction,
                entry_snapshot=entry_snapshot,
                entry_identity=entry_identity,
                observed_snapshot=observed_snapshot,
                target_maturity_at=mat_at,
                evaluated_at=obs_cutoff,
            )
    return [
        out
        for out in outcomes
        if out.status == "PENDING" and not is_term_distribution_outcome(out, forecast_by_horizon)
    ]
