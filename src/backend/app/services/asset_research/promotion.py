"""Fail-closed T2 evidence checks and exhaustive 7-state disclosure state machine (IT209-08)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import UTC, datetime
from hmac import compare_digest

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset_research import AssetModelRegistry, AssetModelStatusEvent
from app.schemas.asset_research import (
    AssetType,
    DisclosureTierVerdict,
    PromotionEvidenceMetrics,
    PromotionScope,
    PromotionScopeType,
)
from app.services.asset_research.data import canonical_json_hash

MAX_POOLED_CONCENTRATION_SHARE = 0.25
MIN_POOLED_ACTIVE_INSTRUMENTS = 4
MIN_HISTORY_BARS = 30
MIN_NEFF_PROBABILITIES = 10.0
MIN_NEFF_OOF_CALIBRATED = 30.0
MIN_MATURED_FORWARD_OUTCOMES = 60
MIN_PROMOTION_SAMPLE_COUNT = 200
MIN_UNIQUE_EVAL_DAYS = 60
OOF_INTERVAL_80_LOWER = 0.70
OOF_INTERVAL_80_UPPER = 0.90


def _as_utc(value: datetime) -> datetime:
    """Normalize SQLite's naive DATETIME reads and aware production reads."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def minimum_forward_shadow_days(asset_type: str) -> int:
    """Return the wall-clock forward shadow threshold (90d for crypto, 60d otherwise)."""
    return 90 if asset_type == "crypto" else 60


def promotion_scope_from_registry_record(record: AssetModelRegistry) -> PromotionScope | None:
    """Rebuild the normalized promotion scope from one registry projection."""
    if not isinstance(record.scope_parameters_json, Mapping):
        return None

    scope_parameters = dict(record.scope_parameters_json)
    quote_or_settlement_asset = scope_parameters.pop("quote_or_settlement_asset", None)
    if quote_or_settlement_asset is not None and not isinstance(quote_or_settlement_asset, str):
        return None

    try:
        return PromotionScope(
            scope_type=record.promotion_scope_type,
            asset_type=record.asset_type,
            instrument_class=record.instrument_class,
            canonical_id=record.canonical_id_scope,
            venue=record.venue_scope,
            product_type=record.product_type_scope,
            quote_or_settlement_asset=quote_or_settlement_asset,
            signal_head=record.signal_head,
            horizon_code=record.horizon_code,
            scope_parameters=scope_parameters,
        )
    except (TypeError, ValidationError):
        return None


def verified_promotion_scope(record: AssetModelRegistry) -> PromotionScope | None:
    """Return a scope only when its registry projection reproduces its key."""
    scope = promotion_scope_from_registry_record(record)
    stored_key = record.promotion_scope_key
    if scope is None or not isinstance(stored_key, str):
        return None
    if not compare_digest(scope.scope_key(), stored_key):
        return None
    return scope


def _pooled_concentration_ok(metrics: PromotionEvidenceMetrics) -> bool:
    """Enforce the v2 0.25 pooled concentration ceiling and >= 4 active instruments."""
    eval_share = (
        metrics.max_eval_sample_share
        if metrics.max_eval_sample_share is not None
        else metrics.max_instrument_share
    )
    if eval_share is None or eval_share > MAX_POOLED_CONCENTRATION_SHARE:
        return False
    if (
        metrics.max_instrument_share is not None
        and metrics.max_instrument_share > MAX_POOLED_CONCENTRATION_SHARE
    ):
        return False
    if (
        metrics.max_training_weight is not None
        and metrics.max_training_weight > MAX_POOLED_CONCENTRATION_SHARE
    ):
        return False
    if (
        metrics.active_pooled_instrument_count is not None
        and metrics.active_pooled_instrument_count < MIN_POOLED_ACTIVE_INSTRUMENTS
    ):
        return False
    return metrics.cross_instrument_extrapolation_reviewed is True


def has_complete_t2_metrics(
    record: AssetModelRegistry, *, approved_at: datetime | None = None
) -> bool:
    """Return whether a projected registry row carries all required T2 evidence."""
    try:
        metrics = PromotionEvidenceMetrics.model_validate(record.metrics_json)
    except ValidationError:
        return False

    if metrics.head_spec_hash != record.head_spec_hash:
        return False
    effective_approved_at = approved_at if approved_at is not None else record.approved_at
    if effective_approved_at is None:
        return False
    if _as_utc(record.training_cutoff_at) > _as_utc(effective_approved_at):
        return False
    if (
        metrics.sample_count < MIN_PROMOTION_SAMPLE_COUNT
        or metrics.unique_evaluation_days < MIN_UNIQUE_EVAL_DAYS
    ):
        return False
    if metrics.evaluation_artifact_hash == "0" * 64:
        return False
    if metrics.model_card_hash == "0" * 64:
        return False
    if metrics.drift_report_hash == "0" * 64:
        return False
    if metrics.market_regime_count < 3:
        return False
    if not all(
        (
            metrics.walk_forward_train_before_test,
            metrics.overlap_purged,
            metrics.embargo_applied,
            metrics.vintage_data_enforced,
            metrics.block_length_covers_max_overlap,
            metrics.reliability_reviewed,
            metrics.tail_risk_approved,
            metrics.maximum_drawdown_approved,
            metrics.coverage_approved,
            metrics.data_failure_rate_approved,
            metrics.multiple_comparisons_controlled,
        )
    ):
        return False
    if metrics.n_eff is not None and metrics.n_eff < MIN_NEFF_OOF_CALIBRATED:
        return False
    if metrics.oof_interval_80_coverage is not None and not (
        OOF_INTERVAL_80_LOWER <= metrics.oof_interval_80_coverage <= OOF_INTERVAL_80_UPPER
    ):
        return False
    if metrics.brier_skill_score <= 0:
        return False
    if metrics.bss_ci95_lower is not None and metrics.bss_ci95_lower <= 0:
        return False
    if metrics.mean_net_utility <= 0 or metrics.delta_net_utility_ci_lower < 0:
        return False
    if metrics.forward_shadow_days < minimum_forward_shadow_days(record.asset_type):
        return False
    if (
        metrics.matured_forward_outcomes is not None
        and metrics.matured_forward_outcomes < MIN_MATURED_FORWARD_OUTCOMES
    ):
        return False
    if record.promotion_scope_type == "POOLED" and not _pooled_concentration_ok(metrics):
        return False
    if (
        record.asset_type == "futures"
        and record.promotion_scope_type == "INSTRUMENT_SPECIFIC"
        and (
            metrics.futures_contract_month_count is None or metrics.futures_contract_month_count < 3
        )
    ):
        return False
    if (
        record.asset_type == "option"
        and record.promotion_scope_type == "INSTRUMENT_SPECIFIC"
        and (
            metrics.option_expiry_count is None
            or metrics.option_expiry_count < 2
            or metrics.option_strike_count is None
            or metrics.option_strike_count < 2
        )
    ):
        return False
    return True


def classify_disclosure_tier(
    *,
    asset_type: AssetType,
    has_required_pit_fields: bool = True,
    history_bar_count: int = MIN_HISTORY_BARS,
    n_eff: float | None = None,
    oof_evaluated: bool = False,
    oof_interval_80_coverage: float | None = None,
    baseline_brier_score: float | None = None,
    bss_ci95_lower: float | None = None,
    multiple_comparisons_controlled: bool = False,
    forward_shadow_days: int = 0,
    matured_forward_outcomes: int = 0,
    sample_count: int = 0,
    unique_evaluation_days: int = 0,
    mean_net_utility: float | None = None,
    delta_net_utility_ci_lower: float | None = None,
    scope_type: PromotionScopeType = "INSTRUMENT_SPECIFIC",
    max_eval_sample_share: float | None = None,
    max_training_weight: float | None = None,
    active_pooled_instrument_count: int | None = None,
    approvals_complete: bool = False,
    missing_reason_codes: list[str] | None = None,
) -> DisclosureTierVerdict:
    """Classify a forecast head into the mutually exclusive 7-state disclosure state machine."""
    # 1. INSUFFICIENT_DATA -> INELIGIBLE
    if not has_required_pit_fields or history_bar_count < MIN_HISTORY_BARS:
        codes = list(missing_reason_codes or [])
        if not codes:
            codes.append("COMMON.INSUFFICIENT_HISTORY_BARS")
        return DisclosureTierVerdict(
            disclosure_tier="INSUFFICIENT_DATA",
            registry_status="INELIGIBLE",
            reason_codes=codes,
            probabilities_allowed=False,
            quantiles_allowed=False,
        )

    # 2. SCENARIO_CONE_ONLY -> INELIGIBLE (hard prohibition on probability emission when N_eff < 10)
    if n_eff is not None and (not math.isfinite(n_eff) or n_eff < MIN_NEFF_PROBABILITIES):
        return DisclosureTierVerdict(
            disclosure_tier="SCENARIO_CONE_ONLY",
            registry_status="INELIGIBLE",
            reason_codes=["COMMON.NEFF_BELOW_PROBABILITY_THRESHOLD"],
            probabilities_allowed=False,
            quantiles_allowed=True,
        )

    # 3. BASELINE_UNCALIBRATED -> CANDIDATE_UNVERIFIED
    interval_calibrated = (
        oof_evaluated
        and n_eff is not None
        and baseline_brier_score is not None
        and math.isfinite(baseline_brier_score)
        and baseline_brier_score > 0.0
        and oof_interval_80_coverage is not None
        and math.isfinite(oof_interval_80_coverage)
        and OOF_INTERVAL_80_LOWER <= oof_interval_80_coverage <= OOF_INTERVAL_80_UPPER
    )
    if not interval_calibrated:
        reason = (
            "COMMON.OOF_NOT_EVALUATED"
            if not oof_evaluated or n_eff is None
            else "COMMON.OOF_INTERVAL_COVERAGE_OUT_OF_BAND"
        )
        return DisclosureTierVerdict(
            disclosure_tier="BASELINE_UNCALIBRATED",
            registry_status="CANDIDATE_UNVERIFIED",
            reason_codes=[reason],
            probabilities_allowed=True,
            quantiles_allowed=True,
        )

    assert n_eff is not None
    # 4. LOW_POWER_RESEARCH -> SHADOW_ONLY (10 <= N_eff < 30 and OOF interval calibrated)
    if n_eff < MIN_NEFF_OOF_CALIBRATED:
        return DisclosureTierVerdict(
            disclosure_tier="LOW_POWER_RESEARCH",
            registry_status="SHADOW_ONLY",
            reason_codes=["COMMON.LOW_POWER_SAMPLE_SIZE"],
            probabilities_allowed=True,
            quantiles_allowed=True,
        )

    # 5. OOF_CALIBRATED -> SHADOW_ONLY (N_eff >= 30 & calibrated, but paired dual-baseline BSS CI95 <= 0)
    oof_skillful = (
        multiple_comparisons_controlled
        and bss_ci95_lower is not None
        and math.isfinite(bss_ci95_lower)
        and bss_ci95_lower > 0.0
    )
    if not oof_skillful:
        return DisclosureTierVerdict(
            disclosure_tier="OOF_CALIBRATED",
            registry_status="SHADOW_ONLY",
            reason_codes=["COMMON.OOF_NO_SIGNIFICANT_BASELINE_GAIN"],
            probabilities_allowed=True,
            quantiles_allowed=True,
        )

    # 6 & 7. OOF_SKILLFUL_PENDING_SHADOW vs PROMOTED_SKILLFUL
    pending_reasons: list[str] = []
    if forward_shadow_days < minimum_forward_shadow_days(asset_type):
        pending_reasons.append("COMMON.SHADOW_WALL_CLOCK_DAYS_PENDING")
    if matured_forward_outcomes < MIN_MATURED_FORWARD_OUTCOMES:
        pending_reasons.append("COMMON.SHADOW_MATURED_OUTCOMES_PENDING")
    if sample_count < MIN_PROMOTION_SAMPLE_COUNT or unique_evaluation_days < MIN_UNIQUE_EVAL_DAYS:
        pending_reasons.append("COMMON.PROMOTION_SAMPLE_SIZE_PENDING")
    if (
        mean_net_utility is None
        or not math.isfinite(mean_net_utility)
        or mean_net_utility <= 0.0
        or delta_net_utility_ci_lower is None
        or not math.isfinite(delta_net_utility_ci_lower)
        or delta_net_utility_ci_lower < 0.0
    ):
        pending_reasons.append("COMMON.PAIRED_NET_UTILITY_NOT_PROVEN")
    if scope_type == "POOLED" and (
        max_eval_sample_share is None
        or max_eval_sample_share > MAX_POOLED_CONCENTRATION_SHARE
        or (
            max_training_weight is not None and max_training_weight > MAX_POOLED_CONCENTRATION_SHARE
        )
        or (
            active_pooled_instrument_count is not None
            and active_pooled_instrument_count < MIN_POOLED_ACTIVE_INSTRUMENTS
        )
    ):
        pending_reasons.append("COMMON.POOLED_CONCENTRATION_EXCEEDED")
    if not approvals_complete:
        pending_reasons.append("COMMON.MULTI_ROLE_APPROVAL_PENDING")

    if pending_reasons:
        return DisclosureTierVerdict(
            disclosure_tier="OOF_SKILLFUL_PENDING_SHADOW",
            registry_status="SHADOW_QUALIFYING",
            reason_codes=pending_reasons,
            probabilities_allowed=True,
            quantiles_allowed=True,
        )

    return DisclosureTierVerdict(
        disclosure_tier="PROMOTED_SKILLFUL",
        registry_status="PROMOTED",
        reason_codes=["COMMON.T2_GATE_PASSED"],
        probabilities_allowed=True,
        quantiles_allowed=True,
    )


def has_required_model_approvals(record: AssetModelRegistry) -> bool:
    """Return whether the immutable registry evidence names every required approver."""
    required = {"model_quality", "product", "compliance", "data_license", "security"}
    approvals = record.approval_set_json or {}
    if not record.evidence_uri or not record.evidence_content_hash:
        return False
    if not isinstance(approvals, Mapping):
        return False
    for name in required:
        value = approvals.get(name)
        if value is True:
            continue
        if isinstance(value, Mapping) and value.get("approved") is True:
            continue
        return False
    return True


async def has_matching_promotion_event(
    db: AsyncSession, *, record: AssetModelRegistry, as_of_at: datetime
) -> bool:
    """Require a pre-cutoff immutable ``SHADOW/SHADOW_QUALIFYING -> PROMOTED`` evidence event."""
    if record.approved_at is None:
        return False

    events = list(
        (
            await db.execute(
                select(AssetModelStatusEvent).where(
                    AssetModelStatusEvent.model_registry_id == record.id,
                    AssetModelStatusEvent.from_status.in_(("SHADOW", "SHADOW_QUALIFYING")),
                    AssetModelStatusEvent.to_status == "PROMOTED",
                    AssetModelStatusEvent.evidence_uri == record.evidence_uri,
                    AssetModelStatusEvent.evidence_content_hash == record.evidence_content_hash,
                )
            )
        ).scalars()
    )
    expected_metrics_hash = canonical_json_hash(record.metrics_json)
    approved_at = _as_utc(record.approved_at)
    cutoff_at = _as_utc(as_of_at)
    return any(
        bool(event.reason_codes_json)
        and approved_at <= _as_utc(event.created_at) <= cutoff_at
        and canonical_json_hash(event.metrics_snapshot_json) == expected_metrics_hash
        for event in events
    )
