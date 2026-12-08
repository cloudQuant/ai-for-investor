"""Shared deterministic 6-horizon canonical terminal distribution builder (IT209-11)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.schemas.asset_research import (
    AssetType,
    FeatureSet,
    HorizonCode,
    QualityAssessment,
    RawAssetSnapshot,
    ReferenceSeriesPoint,
    TermForecastRecord,
    TermMetricProjectionRecord,
)
from app.services.asset_research.calendar import (
    STANDARD_HORIZON_CODES,
    STANDARD_HORIZON_DAYS,
    HorizonMaturity,
    get_venue_calendar_spec,
    resolve_six_horizon_maturities,
)
from app.services.asset_research.forecasting import (
    CANONICAL_PROBABILITY_GRID,
    GatedTermForecastOutput,
    TerminalDistributionSummary,
    build_canonical_terminal_distribution,
    compute_active_bucket_neff,
    compute_neutral_band_tau,
    compute_shrunk_horizon_sigma,
    estimate_ewma_and_parkinson_daily_vol,
    gate_terminal_forecast_by_state_machine,
    project_volatility_cone_quantiles,
)
from app.services.asset_research.model_artifacts import compute_term_forecast_head_spec_hash
from app.services.asset_research.promotion import MIN_HISTORY_BARS
from app.services.asset_research.term_forecast_pit import (
    _as_utc,
    _dec_str,
    _float_num,
    build_historical_horizon_samples,
)
from app.services.asset_research.term_forecast_pit import (
    extract_pit_reference_points as extract_pit_reference_points,
)
from app.services.asset_research.term_forecast_pit import (
    extract_round_trip_cost_rate as extract_round_trip_cost_rate,
)
from app.services.asset_research.term_forecast_pit import (
    parse_row_timestamps as parse_row_timestamps,
)

DEFAULT_TERM_MODEL_VERSION = "term-cone-canonical-v2"
DEFAULT_TERM_CALIBRATION_VERSION = "identity-prior-v2"


@dataclass(frozen=True, slots=True)
class HorizonOofOverrides:
    """Optional governed OOF evaluation evidence for one horizon head."""

    n_eff: float | None = None
    oof_evaluated: bool = False
    oof_interval_80_coverage: float | None = None
    baseline_brier_score: float | None = None
    bss_ci95_lower: float | None = None
    multiple_comparisons_controlled: bool = False
    forward_shadow_days: int = 0
    matured_forward_outcomes: int = 0
    sample_count: int = 0
    unique_evaluation_days: int = 0
    mean_net_utility: float | None = None
    delta_net_utility_ci_lower: float | None = None
    approvals_complete: bool = False
    is_pooled: bool = False


AuxiliaryProjectionBuilder = Callable[
    [
        HorizonCode,
        float,
        TerminalDistributionSummary | None,
        GatedTermForecastOutput | None,
    ],
    list[TermMetricProjectionRecord],
]


@dataclass(frozen=True, slots=True)
class AssetTermForecastSpec:
    """Domain contract for generating 6-horizon primary & auxiliary forecasts for one asset."""

    asset_type: AssetType
    primary_metric_code: str
    return_basis: str
    price_basis: str
    currency: str | None
    calendar_code: str
    base_reference_value: float | None
    price_display_reference_value: float | None = None
    calendar_days_per_session_day: float = 1.0
    neutral_band_kappa: float = 0.15
    fat_tail_df: float | None = 6.0
    lower_bound: float | None = -1.0
    upper_bound: float | None = None
    price_benchmark_id: str | None = None
    drift_per_day_override: float | None = None
    model_version: str = DEFAULT_TERM_MODEL_VERSION
    calibration_version: str = DEFAULT_TERM_CALIBRATION_VERSION
    extra_reason_codes: tuple[str, ...] = ()
    oof_by_horizon: Mapping[str, HorizonOofOverrides] | None = None


def _estimate_vols_and_drift(
    *,
    pit_points: Sequence[ReferenceSeriesPoint],
    features: FeatureSet | None,
    spec: AssetTermForecastSpec,
) -> tuple[list[float], float, float, float]:
    closes = [pt.value for pt in pit_points if pt.value > 0]
    daily_returns = [
        closes[idx] / closes[idx - 1] - 1.0 for idx in range(1, len(closes)) if closes[idx - 1] > 0
    ]
    highs_all = [pt.high for pt in pit_points]
    lows_all = [pt.low for pt in pit_points]
    has_hl = all(
        h is not None and low is not None for h, low in zip(highs_all, lows_all, strict=False)
    )
    highs_seq = [float(h) for h in highs_all if h is not None] if has_hl else None
    lows_seq = [float(low) for low in lows_all if low is not None] if has_hl else None

    short_sigma = estimate_ewma_and_parkinson_daily_vol(
        daily_returns[-60:] if len(daily_returns) > 60 else daily_returns,
        highs=highs_seq[-60:] if highs_seq and len(highs_seq) > 60 else highs_seq,
        lows=lows_seq[-60:] if lows_seq and len(lows_seq) > 60 else lows_seq,
        ewma_span=30,
    )
    long_sigma = estimate_ewma_and_parkinson_daily_vol(
        daily_returns,
        highs=highs_seq,
        lows=lows_seq,
        ewma_span=90,
    )
    if spec.drift_per_day_override is not None:
        drift_per_day = float(spec.drift_per_day_override)
    else:
        raw_signal = (
            _float_num(features.values.get("domain_signal_score")) if features is not None else None
        ) or 0.0
        capped_signal = max(-1.0, min(1.0, raw_signal / 0.05))
        drift_per_day = 0.08 * short_sigma * capped_signal
    return closes, short_sigma, long_sigma, drift_per_day


def _build_insufficient_record(
    *,
    h_code: HorizonCode,
    maturity: HorizonMaturity,
    spec: AssetTermForecastSpec,
    canonical_cal_code: str,
    head_hash: str,
    base_ref_dec: Decimal | None,
    cost_dec: Decimal,
    base_reasons: Sequence[str],
    bar_count: int,
    base_ref_valid: bool,
) -> TermForecastRecord:
    reasons = list(
        dict.fromkeys(
            [
                *base_reasons,
                *(["COMMON.INSUFFICIENT_HISTORY_BARS"] if bar_count < MIN_HISTORY_BARS else []),
                *(["COMMON.BASE_PRICE_MISSING"] if not base_ref_valid else []),
            ]
        )
    )
    return TermForecastRecord(
        horizon_code=h_code,
        requested_horizon_code=h_code,
        effective_horizon_code=maturity.effective_horizon_code or h_code,
        primary_metric_code=spec.primary_metric_code,
        unit="ratio",
        return_basis=spec.return_basis,
        price_basis=spec.price_basis,
        currency=spec.currency,
        base_reference_value=base_ref_dec,
        neutral_band_tau=cost_dec,
        cost_rate_assumed=cost_dec,
        up_probability=None,
        flat_probability=None,
        down_probability=None,
        gross_up_probability=None,
        return_quantiles={},
        price_quantiles={},
        n_eff=0.0,
        disclosure_tier="INSUFFICIENT_DATA",
        maturity_at=maturity.maturity_at,
        maturity_reason=maturity.maturity_reason,
        calendar_code=canonical_cal_code,
        calendar_version=maturity.calendar_version,
        head_spec_hash=head_hash,
        head_lineage="v2_stable",
        model_version=spec.model_version,
        calibration_version=spec.calibration_version,
        reason_codes=reasons,
        auxiliary_projections=[],
    )


def _build_uncovered_cone_record(
    *,
    h_code: HorizonCode,
    eff_days: float,
    tau: float,
    maturity: HorizonMaturity,
    spec: AssetTermForecastSpec,
    canonical_cal_code: str,
    head_hash: str,
    base_ref_dec: Decimal | None,
    cost_dec: Decimal,
    base_reasons: Sequence[str],
    summary: TerminalDistributionSummary,
    auxiliary_builder: AuxiliaryProjectionBuilder | None,
) -> TermForecastRecord:
    cone_gated = GatedTermForecastOutput(
        disclosure_tier="SCENARIO_CONE_ONLY",
        registry_status="INELIGIBLE",
        n_eff=0.0,
        up_probability=None,
        flat_probability=None,
        down_probability=None,
        gross_up_probability=None,
        return_quantiles=dict(summary.return_quantiles),
        price_quantiles=dict(summary.price_quantiles),
        reason_codes=tuple(base_reasons),
    )
    aux_items = (
        auxiliary_builder(h_code, eff_days, summary, cone_gated)
        if auxiliary_builder is not None
        else []
    )
    return TermForecastRecord(
        horizon_code=h_code,
        requested_horizon_code=h_code,
        effective_horizon_code=f"UNCOVERED_{h_code}",
        primary_metric_code=spec.primary_metric_code,
        unit="ratio",
        return_basis=spec.return_basis,
        price_basis=spec.price_basis,
        currency=spec.currency,
        base_reference_value=base_ref_dec,
        neutral_band_tau=_dec_str(tau) or Decimal("0"),
        cost_rate_assumed=cost_dec,
        up_probability=None,
        flat_probability=None,
        down_probability=None,
        gross_up_probability=None,
        return_quantiles=cone_gated.return_quantiles,
        price_quantiles=cone_gated.price_quantiles,
        n_eff=0.0,
        disclosure_tier="SCENARIO_CONE_ONLY",
        maturity_at=None,
        maturity_reason=None,
        calendar_code=canonical_cal_code,
        calendar_version=maturity.calendar_version,
        head_spec_hash=head_hash,
        head_lineage="v2_stable",
        model_version=spec.model_version,
        calibration_version=spec.calibration_version,
        reason_codes=list(dict.fromkeys(base_reasons)),
        auxiliary_projections=aux_items,
    )


def _evaluate_horizon_gate(
    *,
    h_code: HorizonCode,
    eff_days: float,
    canonical_id: str,
    pit_points: Sequence[ReferenceSeriesPoint],
    bar_count: int,
    spec: AssetTermForecastSpec,
    summary: TerminalDistributionSummary,
) -> GatedTermForecastOutput:
    hist_samples = build_historical_horizon_samples(
        canonical_id=canonical_id,
        points=pit_points,
        effective_calendar_days=eff_days,
        calendar_days_per_session_day=spec.calendar_days_per_session_day,
    )
    neff_res = compute_active_bucket_neff(hist_samples)
    oof = (spec.oof_by_horizon or {}).get(h_code)
    if oof is not None and oof.n_eff is not None:
        neff_res = type(neff_res)(
            n_eff=oof.n_eff,
            total_samples=max(neff_res.total_samples, oof.sample_count),
            active_bucket_count=neff_res.active_bucket_count,
            distinct_instrument_count=max(1, neff_res.distinct_instrument_count),
            bucket_width_days=neff_res.bucket_width_days or int(eff_days),
            max_eval_sample_share=neff_res.max_eval_sample_share or 1.0,
            max_training_weight=neff_res.max_training_weight or 1.0,
            degraded_to_single_instrument=neff_res.degraded_to_single_instrument,
            fallback_correlation_pairs=neff_res.fallback_correlation_pairs,
            reason_codes=neff_res.reason_codes,
        )
    return gate_terminal_forecast_by_state_machine(
        distribution_summary=summary,
        neff_result=neff_res,
        asset_type=spec.asset_type,
        has_required_pit_fields=True,
        history_bar_count=bar_count,
        oof_evaluated=oof.oof_evaluated if oof else False,
        oof_interval_80_coverage=oof.oof_interval_80_coverage if oof else None,
        baseline_brier_score=oof.baseline_brier_score if oof else 0.20,
        bss_ci95_lower=oof.bss_ci95_lower if oof else None,
        multiple_comparisons_controlled=oof.multiple_comparisons_controlled if oof else False,
        forward_shadow_days=oof.forward_shadow_days if oof else 0,
        matured_forward_outcomes=oof.matured_forward_outcomes if oof else 0,
        sample_count=oof.sample_count if oof else 0,
        unique_evaluation_days=oof.unique_evaluation_days if oof else 0,
        mean_net_utility=oof.mean_net_utility if oof else None,
        delta_net_utility_ci_lower=oof.delta_net_utility_ci_lower if oof else None,
        approvals_complete=oof.approvals_complete if oof else False,
        is_pooled=oof.is_pooled if oof else False,
    )


def _resolve_effective_days(
    maturity: HorizonMaturity, cutoff_utc: datetime, h_code: HorizonCode
) -> float:
    raw = maturity.metrics.get("effective_calendar_days")
    if raw is not None:
        return max(1.0, float(raw))
    if maturity.maturity_at is not None:
        delta = (_as_utc(maturity.maturity_at) - cutoff_utc).total_seconds() / 86400.0
        return max(1.0, float(round(delta)))
    return float(STANDARD_HORIZON_DAYS[h_code])


def build_six_horizon_term_forecasts(
    *,
    snapshot: RawAssetSnapshot,
    features: FeatureSet | None,
    quality: QualityAssessment,
    spec: AssetTermForecastSpec,
    pit_points: Sequence[ReferenceSeriesPoint],
    pre_resolved_maturities: Mapping[str, HorizonMaturity] | None = None,
    auxiliary_builder: AuxiliaryProjectionBuilder | None = None,
) -> list[TermForecastRecord]:
    """Generate all 6 standard horizon forecasts (1d..365d) from a single canonical distribution engine."""
    cutoff_utc = _as_utc(snapshot.cutoff_at)
    cost_rate, has_cost = extract_round_trip_cost_rate(snapshot)
    maturities = (
        dict(pre_resolved_maturities)
        if pre_resolved_maturities is not None
        else resolve_six_horizon_maturities(
            snapshot=snapshot,
            as_of=cutoff_utc,
            calendar_code=spec.calendar_code,
        )
    )
    cal_spec = get_venue_calendar_spec(spec.calendar_code)
    canonical_cal_code = cal_spec.calendar_code if cal_spec is not None else spec.calendar_code

    closes, short_sigma, long_sigma, drift_per_day = _estimate_vols_and_drift(
        pit_points=pit_points,
        features=features,
        spec=spec,
    )
    base_ref = spec.base_reference_value
    base_ref_valid = bool(base_ref is not None and base_ref > 0)
    base_ref_dec = _dec_str(base_ref) if base_ref_valid else None
    price_anchor = (
        spec.price_display_reference_value
        if (
            spec.price_display_reference_value is not None
            and spec.price_display_reference_value > 0
        )
        else base_ref
    )
    cost_dec = _dec_str(cost_rate) or Decimal("0")

    records: list[TermForecastRecord] = []
    for raw_h in STANDARD_HORIZON_CODES:
        h_code: HorizonCode = raw_h  # type: ignore[assignment]
        maturity = maturities[h_code]
        head_hash = compute_term_forecast_head_spec_hash(
            asset_type=spec.asset_type,
            horizon_code=h_code,
            primary_metric_code=spec.primary_metric_code,
            return_basis=spec.return_basis,
            price_benchmark_id=spec.price_benchmark_id,
        )
        base_reasons = list(
            dict.fromkeys(
                [
                    *spec.extra_reason_codes,
                    *quality.reason_codes,
                    *maturity.reason_codes,
                    *([] if has_cost else ["COMMON.COST_SNAPSHOT_MISSING"]),
                ]
            )
        )
        already_expired = "COMMON.INSTRUMENT_ALREADY_EXPIRED" in maturity.reason_codes
        if (
            quality.status == "REJECTED"
            or not base_ref_valid
            or already_expired
            or len(closes) < MIN_HISTORY_BARS
        ):
            records.append(
                _build_insufficient_record(
                    h_code=h_code,
                    maturity=maturity,
                    spec=spec,
                    canonical_cal_code=canonical_cal_code,
                    head_hash=head_hash,
                    base_ref_dec=base_ref_dec,
                    cost_dec=cost_dec,
                    base_reasons=base_reasons,
                    bar_count=len(closes),
                    base_ref_valid=base_ref_valid,
                )
            )
            continue

        assert price_anchor is not None
        eff_days = _resolve_effective_days(maturity, cutoff_utc, h_code)
        sigma_h = compute_shrunk_horizon_sigma(
            short_term_daily_sigma=short_sigma,
            effective_calendar_days=eff_days,
            calendar_days_per_session_day=spec.calendar_days_per_session_day,
            long_run_daily_sigma=long_sigma,
        )
        tau = compute_neutral_band_tau(
            cost_rate_assumed=cost_rate,
            prior_horizon_sigma=sigma_h,
            kappa=spec.neutral_band_kappa,
        )
        raw_q = project_volatility_cone_quantiles(
            daily_sigma=short_sigma,
            effective_calendar_days=eff_days,
            probability_grid=CANONICAL_PROBABILITY_GRID,
            calendar_days_per_session_day=spec.calendar_days_per_session_day,
            drift_per_day=drift_per_day,
            long_run_daily_sigma=long_sigma,
            fat_tail_df=spec.fat_tail_df,
            lower_bound=spec.lower_bound,
            upper_bound=spec.upper_bound,
        )
        dist = build_canonical_terminal_distribution(
            raw_quantiles=raw_q,
            probability_grid=CANONICAL_PROBABILITY_GRID,
            lower_bound=spec.lower_bound,
            upper_bound=spec.upper_bound,
        )
        summary = dist.export_summary(
            neutral_band_tau=tau,
            cost_rate_assumed=cost_rate,
            base_reference_value=price_anchor,
        )

        if maturity.maturity_at is None:
            records.append(
                _build_uncovered_cone_record(
                    h_code=h_code,
                    eff_days=eff_days,
                    tau=tau,
                    maturity=maturity,
                    spec=spec,
                    canonical_cal_code=canonical_cal_code,
                    head_hash=head_hash,
                    base_ref_dec=base_ref_dec,
                    cost_dec=cost_dec,
                    base_reasons=base_reasons,
                    summary=summary,
                    auxiliary_builder=auxiliary_builder,
                )
            )
            continue

        gated = _evaluate_horizon_gate(
            h_code=h_code,
            eff_days=eff_days,
            canonical_id=snapshot.identity.canonical_id,
            pit_points=pit_points,
            bar_count=len(closes),
            spec=spec,
            summary=summary,
        )
        aux_items = (
            auxiliary_builder(h_code, eff_days, summary, gated)
            if (auxiliary_builder is not None and gated.disclosure_tier != "INSUFFICIENT_DATA")
            else []
        )
        records.append(
            TermForecastRecord(
                horizon_code=h_code,
                requested_horizon_code=h_code,
                effective_horizon_code=maturity.effective_horizon_code or h_code,
                primary_metric_code=spec.primary_metric_code,
                unit="ratio",
                return_basis=spec.return_basis,
                price_basis=spec.price_basis,
                currency=spec.currency,
                base_reference_value=base_ref_dec,
                neutral_band_tau=_dec_str(tau) or Decimal("0"),
                cost_rate_assumed=cost_dec,
                up_probability=gated.up_probability,
                flat_probability=gated.flat_probability,
                down_probability=gated.down_probability,
                gross_up_probability=gated.gross_up_probability,
                return_quantiles=gated.return_quantiles,
                price_quantiles=gated.price_quantiles,
                n_eff=gated.n_eff,
                disclosure_tier=gated.disclosure_tier,
                maturity_at=maturity.maturity_at,
                maturity_reason=maturity.maturity_reason,
                calendar_code=canonical_cal_code,
                calendar_version=maturity.calendar_version,
                head_spec_hash=head_hash,
                head_lineage="v2_stable",
                model_version=spec.model_version,
                calibration_version=spec.calibration_version,
                reason_codes=list(dict.fromkeys([*base_reasons, *gated.reason_codes])),
                auxiliary_projections=aux_items,
            )
        )
    return records
