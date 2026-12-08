"""Date-bucket effective sample size N_eff(h) and 7-state disclosure state machine (IT209-10)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np

from app.schemas.asset_research_parts.common import AssetType, DisclosureTier, ModelStatus
from app.services.asset_research.forecasting.canonical_cdf import TerminalDistributionSummary
from app.services.asset_research.promotion import (
    MAX_POOLED_CONCENTRATION_SHARE,
    MIN_HISTORY_BARS,
    MIN_POOLED_ACTIVE_INSTRUMENTS,
    classify_disclosure_tier,
)

DEFAULT_MISSING_OVERLAP_CORRELATION = 0.70
DEFAULT_MIN_CORRELATION_OVERLAP_BUCKETS = 10


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class MaturedBucketSample:
    """One matured scorable observation used to compute active date-bucket ``N_eff(h)``."""

    canonical_id: str
    as_of_at: datetime
    effective_calendar_days: float
    residual: float | None = None
    eval_weight: float = 1.0


@dataclass(frozen=True, slots=True)
class NeffComputationResult:
    """Detailed audit breakdown of ``N_eff(h)`` across non-empty matured date buckets."""

    n_eff: float
    total_samples: int
    active_bucket_count: int
    distinct_instrument_count: int
    bucket_width_days: int
    max_eval_sample_share: float
    max_training_weight: float
    degraded_to_single_instrument: bool
    fallback_correlation_pairs: int
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GatedTermForecastOutput:
    """Disclosure-gated terminal forecast enforcing SCENARIO_CONE_ONLY / INSUFFICIENT_DATA nulling."""

    disclosure_tier: DisclosureTier
    registry_status: ModelStatus
    n_eff: float
    up_probability: float | None
    flat_probability: float | None
    down_probability: float | None
    gross_up_probability: float | None
    return_quantiles: dict[str, float]
    price_quantiles: dict[str, float]
    reason_codes: tuple[str, ...]


def _estimate_positive_correlation_matrix(
    *,
    instruments: Sequence[str],
    bucket_residuals: Mapping[int, Mapping[str, float]],
    min_overlap_buckets: int = DEFAULT_MIN_CORRELATION_OVERLAP_BUCKETS,
    fallback_rho: float = DEFAULT_MISSING_OVERLAP_CORRELATION,
) -> tuple[dict[tuple[str, str], float], int]:
    """Estimate pairwise positive-part residual correlations ``R_ij = max(0, rho_ij)``."""
    corr_map: dict[tuple[str, str], float] = {}
    fallback_pairs = 0
    inst_list = list(instruments)
    for idx_i, inst_i in enumerate(inst_list):
        corr_map[(inst_i, inst_i)] = 1.0
        for idx_j in range(idx_i + 1, len(inst_list)):
            inst_j = inst_list[idx_j]
            paired_i: list[float] = []
            paired_j: list[float] = []
            for res_in_bucket in bucket_residuals.values():
                if inst_i in res_in_bucket and inst_j in res_in_bucket:
                    paired_i.append(res_in_bucket[inst_i])
                    paired_j.append(res_in_bucket[inst_j])
            if len(paired_i) < max(2, int(min_overlap_buckets)):
                rho_pos = max(0.0, min(1.0, float(fallback_rho)))
                fallback_pairs += 1
            else:
                arr_i = np.asarray(paired_i, dtype=np.float64)
                arr_j = np.asarray(paired_j, dtype=np.float64)
                std_i = float(np.std(arr_i, ddof=1))
                std_j = float(np.std(arr_j, ddof=1))
                if std_i <= 1e-12 or std_j <= 1e-12:
                    rho_pos = max(0.0, min(1.0, float(fallback_rho)))
                    fallback_pairs += 1
                else:
                    cov = float(np.mean((arr_i - np.mean(arr_i)) * (arr_j - np.mean(arr_j)))) * (
                        len(paired_i) / (len(paired_i) - 1.0)
                    )
                    raw_rho = cov / (std_i * std_j)
                    rho_pos = (
                        max(0.0, min(1.0, raw_rho))
                        if math.isfinite(raw_rho)
                        else float(fallback_rho)
                    )
            corr_map[(inst_i, inst_j)] = rho_pos
            corr_map[(inst_j, inst_i)] = rho_pos
    return corr_map, fallback_pairs


def compute_active_bucket_neff(
    samples: Sequence[MaturedBucketSample],
    *,
    pooled_mode: bool = False,
    training_weights_by_instrument: Mapping[str, float] | None = None,
    min_overlap_buckets: int = DEFAULT_MIN_CORRELATION_OVERLAP_BUCKETS,
    fallback_correlation: float = DEFAULT_MISSING_OVERLAP_CORRELATION,
) -> NeffComputationResult:
    """Compute ``N_eff(h)`` counting ONLY non-empty active matured date buckets per PLAN §4.3."""
    valid_samples = [
        s
        for s in samples
        if s.canonical_id.strip()
        and math.isfinite(s.effective_calendar_days)
        and s.effective_calendar_days > 0
        and math.isfinite(s.eval_weight)
        and s.eval_weight > 0
    ]
    if not valid_samples:
        return NeffComputationResult(
            n_eff=0.0,
            total_samples=0,
            active_bucket_count=0,
            distinct_instrument_count=0,
            bucket_width_days=0,
            max_eval_sample_share=0.0,
            max_training_weight=0.0,
            degraded_to_single_instrument=False,
            fallback_correlation_pairs=0,
            reason_codes=("FORECAST.NO_MATURED_SAMPLES",),
        )

    eff_days_arr = np.asarray([s.effective_calendar_days for s in valid_samples], dtype=np.float64)
    bucket_width = max(1, int(round(float(np.median(eff_days_arr)))))
    epoch_date = min(_as_utc(s.as_of_at).date() for s in valid_samples)

    counts_by_inst: dict[str, int] = {}
    bucket_weights: dict[int, dict[str, float]] = {}
    bucket_residual_sums: dict[int, dict[str, list[float]]] = {}

    for sample in valid_samples:
        inst = sample.canonical_id.strip()
        counts_by_inst[inst] = counts_by_inst.get(inst, 0) + 1
        day_offset = (_as_utc(sample.as_of_at).date() - epoch_date).days
        b_idx = day_offset // bucket_width
        w_map = bucket_weights.setdefault(b_idx, {})
        w_map[inst] = w_map.get(inst, 0.0) + float(sample.eval_weight)
        if sample.residual is not None and math.isfinite(sample.residual):
            bucket_residual_sums.setdefault(b_idx, {}).setdefault(inst, []).append(
                float(sample.residual)
            )

    total_n = len(valid_samples)
    distinct_k = len(counts_by_inst)
    max_eval_share = max(c / total_n for c in counts_by_inst.values())

    if training_weights_by_instrument:
        pos_tw = [
            float(w)
            for w in training_weights_by_instrument.values()
            if isinstance(w, (int, float))
            and not isinstance(w, bool)
            and math.isfinite(w)
            and w > 0
        ]
        tw_sum = sum(pos_tw)
        max_train_w = (max(pos_tw) / tw_sum) if tw_sum > 0 else 0.0
    else:
        max_train_w = max_eval_share if (pooled_mode or distinct_k > 1) else 1.0

    reasons: list[str] = []
    is_cross_sectional = pooled_mode or distinct_k > 1
    degraded = False
    if is_cross_sectional:
        if distinct_k < MIN_POOLED_ACTIVE_INSTRUMENTS:
            degraded = True
            reasons.append("FORECAST.POOLED_COHORT_DEGRADED_LT_4_INSTRUMENTS")
        if max_eval_share > MAX_POOLED_CONCENTRATION_SHARE + 1e-12:
            degraded = True
            reasons.append("FORECAST.POOLED_EVAL_SHARE_EXCEEDS_025")
        if (
            training_weights_by_instrument is not None
            and max_train_w > MAX_POOLED_CONCENTRATION_SHARE + 1e-12
        ):
            degraded = True
            reasons.append("FORECAST.POOLED_TRAINING_WEIGHT_EXCEEDS_025")

    # Active buckets B_h^active: ONLY non-empty buckets with matured observations
    active_buckets = sorted(bucket_weights.keys())
    if degraded or distinct_k == 1:
        n_eff_total = float(len(active_buckets))
        return NeffComputationResult(
            n_eff=n_eff_total,
            total_samples=total_n,
            active_bucket_count=len(active_buckets),
            distinct_instrument_count=distinct_k,
            bucket_width_days=bucket_width,
            max_eval_sample_share=float(max_eval_share),
            max_training_weight=float(max_train_w),
            degraded_to_single_instrument=degraded,
            fallback_correlation_pairs=0,
            reason_codes=tuple(reasons),
        )

    bucket_mean_residuals: dict[int, dict[str, float]] = {
        b_idx: {inst: float(np.mean(vals)) for inst, vals in inst_map.items()}
        for b_idx, inst_map in bucket_residual_sums.items()
    }
    corr_map, fallback_pairs = _estimate_positive_correlation_matrix(
        instruments=sorted(counts_by_inst.keys()),
        bucket_residuals=bucket_mean_residuals,
        min_overlap_buckets=min_overlap_buckets,
        fallback_rho=fallback_correlation,
    )
    if fallback_pairs > 0:
        reasons.append("FORECAST.CORRELATION_FALLBACK_070")

    n_eff_sum = 0.0
    for b_idx in active_buckets:
        w_raw_map = bucket_weights[b_idx]
        if len(w_raw_map) <= 1:
            n_eff_sum += 1.0
            continue
        insts_b = sorted(w_raw_map.keys())
        w_vec = np.asarray([w_raw_map[i] for i in insts_b], dtype=np.float64)
        w_vec = w_vec / float(np.sum(w_vec))
        r_mat = np.asarray(
            [[corr_map[(i, j)] for j in insts_b] for i in insts_b],
            dtype=np.float64,
        )
        quad = float(w_vec @ r_mat @ w_vec)
        quad = min(max(quad, 1.0 / len(insts_b)), 1.0)
        n_eff_sum += 1.0 / quad

    return NeffComputationResult(
        n_eff=float(n_eff_sum),
        total_samples=total_n,
        active_bucket_count=len(active_buckets),
        distinct_instrument_count=distinct_k,
        bucket_width_days=bucket_width,
        max_eval_sample_share=float(max_eval_share),
        max_training_weight=float(max_train_w),
        degraded_to_single_instrument=False,
        fallback_correlation_pairs=fallback_pairs,
        reason_codes=tuple(reasons),
    )


def gate_terminal_forecast_by_state_machine(
    *,
    distribution_summary: TerminalDistributionSummary | None,
    neff_result: NeffComputationResult,
    asset_type: AssetType,
    has_required_pit_fields: bool = True,
    history_bar_count: int = MIN_HISTORY_BARS,
    oof_evaluated: bool = False,
    oof_interval_80_coverage: float | None = None,
    baseline_brier_score: float | None = 0.20,
    bss_ci95_lower: float | None = None,
    multiple_comparisons_controlled: bool = False,
    forward_shadow_days: int = 0,
    matured_forward_outcomes: int = 0,
    sample_count: int = 0,
    unique_evaluation_days: int = 0,
    mean_net_utility: float | None = None,
    delta_net_utility_ci_lower: float | None = None,
    approvals_complete: bool = False,
    is_pooled: bool = False,
) -> GatedTermForecastOutput:
    """Apply the 7-state disclosure state machine and hard probability nulling when ``N_eff < 10``."""
    verdict = classify_disclosure_tier(
        asset_type=asset_type,
        has_required_pit_fields=has_required_pit_fields and distribution_summary is not None,
        history_bar_count=history_bar_count,
        n_eff=neff_result.n_eff,
        oof_evaluated=oof_evaluated,
        oof_interval_80_coverage=oof_interval_80_coverage,
        baseline_brier_score=baseline_brier_score,
        bss_ci95_lower=bss_ci95_lower,
        multiple_comparisons_controlled=multiple_comparisons_controlled,
        forward_shadow_days=forward_shadow_days,
        matured_forward_outcomes=matured_forward_outcomes,
        sample_count=sample_count,
        unique_evaluation_days=unique_evaluation_days,
        mean_net_utility=mean_net_utility,
        delta_net_utility_ci_lower=delta_net_utility_ci_lower,
        scope_type="POOLED" if is_pooled else "INSTRUMENT_SPECIFIC",
        max_eval_sample_share=neff_result.max_eval_sample_share if is_pooled else None,
        max_training_weight=neff_result.max_training_weight if is_pooled else None,
        active_pooled_instrument_count=(
            neff_result.distinct_instrument_count if is_pooled else None
        ),
        approvals_complete=approvals_complete,
    )
    reasons = [*neff_result.reason_codes, *verdict.reason_codes]

    if not verdict.quantiles_allowed or distribution_summary is None:
        return GatedTermForecastOutput(
            disclosure_tier=verdict.disclosure_tier,
            registry_status=verdict.registry_status,
            n_eff=neff_result.n_eff,
            up_probability=None,
            flat_probability=None,
            down_probability=None,
            gross_up_probability=None,
            return_quantiles={},
            price_quantiles={},
            reason_codes=tuple(dict.fromkeys(reasons)),
        )

    if not verdict.probabilities_allowed:
        return GatedTermForecastOutput(
            disclosure_tier=verdict.disclosure_tier,
            registry_status=verdict.registry_status,
            n_eff=neff_result.n_eff,
            up_probability=None,
            flat_probability=None,
            down_probability=None,
            gross_up_probability=None,
            return_quantiles=dict(distribution_summary.return_quantiles),
            price_quantiles=dict(distribution_summary.price_quantiles),
            reason_codes=tuple(dict.fromkeys(reasons)),
        )

    return GatedTermForecastOutput(
        disclosure_tier=verdict.disclosure_tier,
        registry_status=verdict.registry_status,
        n_eff=neff_result.n_eff,
        up_probability=distribution_summary.up_probability,
        flat_probability=distribution_summary.flat_probability,
        down_probability=distribution_summary.down_probability,
        gross_up_probability=distribution_summary.gross_up_probability,
        return_quantiles=dict(distribution_summary.return_quantiles),
        price_quantiles=dict(distribution_summary.price_quantiles),
        reason_codes=tuple(dict.fromkeys(reasons)),
    )
