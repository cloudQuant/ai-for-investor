"""Concrete option 6-horizon plugin (Cells 37-42: bounded contract return >= -1.0 + underlying/IV aux)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from statistics import NormalDist
from typing import Any

from app.schemas.asset_research import (
    FeatureSet,
    HorizonCode,
    OptionIdentityDetails,
    QualityAssessment,
    RawAssetSnapshot,
    ReferenceSeriesPoint,
    TermForecastRecord,
    TermMetricProjectionRecord,
)
from app.services.asset_research.calendar import (
    HorizonMaturity,
    resolve_six_horizon_maturities,
)
from app.services.asset_research.forecasting import (
    CANONICAL_PROBABILITY_GRID,
    GatedTermForecastOutput,
    TerminalDistributionSummary,
    build_canonical_terminal_distribution,
    compute_active_bucket_neff,
    gate_terminal_forecast_by_state_machine,
)
from app.services.asset_research.plugins.base import ConfiguredAssetResearchPlugin
from app.services.asset_research.plugins.option.pricing import (
    OptionPricingInput,
    calculate_option_analytics,
)
from app.services.asset_research.promotion import MIN_HISTORY_BARS
from app.services.asset_research.term_forecast_builder import (
    AssetTermForecastSpec,
    HorizonOofOverrides,
    build_six_horizon_term_forecasts,
    extract_pit_reference_points,
)
from app.services.asset_research.term_forecast_pit import (
    build_historical_horizon_samples,
    extract_round_trip_cost_rate,
)

_NORM = NormalDist()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _project_option_payoff_raw_quantiles(
    *,
    pricing_input: OptionPricingInput,
    implied_vol: float,
    entry_ask: float,
    horizon_years: float,
    underlying_annual_drift: float,
) -> list[float]:
    """Project bounded option contract return quantiles ``Y_p >= -1.0`` on ``CANONICAL_PROBABILITY_GRID``."""
    s0 = float(pricing_input.underlying_price)
    strike = float(pricing_input.strike)
    rem_years = max(0.0, float(pricing_input.time_to_expiry_years) - max(0.0, horizon_years))
    vol = max(0.01, float(implied_vol))
    eff_t = max(1e-6, min(float(pricing_input.time_to_expiry_years), max(0.0, horizon_years)))
    is_call = pricing_input.option_right == "CALL"

    raw_returns: list[float] = []
    for p in CANONICAL_PROBABILITY_GRID:
        u = float(p) if is_call else float(1.0 - p)
        z = _NORM.inv_cdf(min(max(u, 1e-6), 1.0 - 1e-6))
        s_term = s0 * math.exp(
            (underlying_annual_drift - 0.5 * vol * vol) * eff_t + vol * math.sqrt(eff_t) * z
        )

        if rem_years <= 1e-6:
            terminal_val = max(0.0, s_term - strike) if is_call else max(0.0, strike - s_term)
        else:
            future_in = replace(
                pricing_input,
                underlying_price=s_term,
                time_to_expiry_years=rem_years,
                volatility=vol,
            )
            theo = calculate_option_analytics(future_in).theoretical_value
            intrinsic = max(0.0, s_term - strike) if is_call else max(0.0, strike - s_term)
            terminal_val = max(0.0, float(theo) if theo is not None else intrinsic)

        ret_p = max(-1.0, terminal_val / entry_ask - 1.0)
        raw_returns.append(float(ret_p))
    return raw_returns


class OptionAssetResearchPlugin(ConfiguredAssetResearchPlugin):
    """Option 6-horizon plugin strictly enforcing Y >= -1.0 bounded payoff and expiry IV capping."""

    def __init__(
        self,
        reason_codes: tuple[str, ...] = (
            "OPTION.NAKED_SHORT_BLOCKED",
            "OPTION.CHAIN_INCOMPLETE",
            "OPTION.SURFACE_COVERAGE_INSUFFICIENT",
            "OPTION.IV_NOT_APPLICABLE_AT_EXPIRY",
        ),
    ) -> None:
        super().__init__(asset_type="option", reason_codes=reason_codes)

    def extract_reference_series(
        self,
        snapshot: RawAssetSnapshot,
        *,
        cutoff_at: datetime | None = None,
    ) -> tuple[str, str, str | None, list[ReferenceSeriesPoint]]:
        def _extract_iv_pct(row: Mapping[str, Any]) -> float | None:
            iv = self._first_number(row.get("implied_volatility"), row.get("iv"))
            return float(iv * 100.0) if iv is not None and iv > 0 else None

        def _extract_u_price(row: Mapping[str, Any]) -> float | None:
            return self._first_number(row.get("underlying_price"), row.get("underlying_close"))

        points = extract_pit_reference_points(
            history_rows=snapshot.history_rows,
            cutoff_at=cutoff_at or snapshot.cutoff_at,
            price_keys=("ask", "close", "settlement", "price", "mid"),
            aux_extractors={
                "option.implied_vol_pct": _extract_iv_pct,
                "option.underlying_price": _extract_u_price,
            },
        )
        details = snapshot.identity.details
        underlying_id = (
            details.underlying_instrument_id if isinstance(details, OptionIdentityDetails) else None
        )
        return (
            "option.contract_bounded_return_ratio",
            "option_contract_premium",
            underlying_id,
            points,
        )

    def build_term_forecasts(
        self,
        *,
        snapshot: RawAssetSnapshot,
        features: FeatureSet | None,
        quality: QualityAssessment,
        pre_resolved_maturities: Mapping[str, HorizonMaturity] | None = None,
        oof_by_horizon: Mapping[str, HorizonOofOverrides] | None = None,
    ) -> list[TermForecastRecord]:
        _, _, underlying_id, pit_points = self.extract_reference_series(snapshot)
        quote = self._mapping(snapshot.raw_fields.get("snapshot"))
        option_raw = self._mapping(snapshot.raw_fields.get("option"))
        feat_vals = features.values if features is not None else {}

        entry_ask = self._first_number(
            feat_vals.get("executable_entry_ask"),
            quote.get("ask"),
            quote.get("price"),
            pit_points[-1].value if pit_points else None,
        )
        underlying_price = self._first_number(
            option_raw.get("underlying_price"),
            option_raw.get("underlying_close"),
        )
        implied_vol = self._first_number(
            feat_vals.get("implied_volatility"),
            option_raw.get("implied_volatility"),
            option_raw.get("iv"),
            quote.get("implied_vol"),
        )
        u_mom_20 = self._first_number(
            feat_vals.get("underlying_return_20"),
            option_raw.get("underlying_return_20"),
            option_raw.get("underlying_momentum_20"),
        )
        u_annual_drift = (
            max(-0.40, min(0.40, float(u_mom_20) * 3.0)) if u_mom_20 is not None else 0.0
        )

        details = snapshot.identity.details
        raw_cal = self._mapping(snapshot.raw_fields.get("calendar"))
        calendar_code = str(
            raw_cal.get("calendar_id")
            or getattr(details, "trading_calendar_id", None)
            or snapshot.identity.venue
            or "SSE"
        )
        cutoff_utc = _as_utc(snapshot.cutoff_at)
        maturities = (
            dict(pre_resolved_maturities)
            if pre_resolved_maturities is not None
            else resolve_six_horizon_maturities(
                snapshot=snapshot,
                as_of=cutoff_utc,
                calendar_code=calendar_code,
            )
        )
        last_trade_utc = (
            _as_utc(details.last_trade_at) if isinstance(details, OptionIdentityDetails) else None
        )
        expiry_utc = (
            _as_utc(details.expiry_at) if isinstance(details, OptionIdentityDetails) else None
        )
        pricing_input, _ = self._option_pricing_input(snapshot, option_raw)

        def build_aux(
            horizon: HorizonCode,
            eff_days: float,
            summary: TerminalDistributionSummary | None,
            gated: GatedTermForecastOutput | None,
        ) -> list[TermMetricProjectionRecord]:
            projections: list[TermMetricProjectionRecord] = []
            mat = maturities.get(horizon)
            has_cone = summary is not None and gated is not None and bool(gated.return_quantiles)
            eff_years = max(1.0, eff_days) / 365.0

            if has_cone and underlying_price is not None and underlying_price > 0 and implied_vol:
                vol = max(0.01, float(implied_vol))
                u_q: dict[str, float] = {}
                for q_name, q_prob in (
                    ("p10", 0.10),
                    ("p25", 0.25),
                    ("p50", 0.50),
                    ("p75", 0.75),
                    ("p90", 0.90),
                ):
                    z = _NORM.inv_cdf(q_prob)
                    u_ret = (
                        math.exp(
                            (u_annual_drift - 0.5 * vol * vol) * eff_years
                            + vol * math.sqrt(eff_years) * z
                        )
                        - 1.0
                    )
                    u_q[q_name] = float(max(-1.0, u_ret))
                projections.append(
                    TermMetricProjectionRecord(
                        metric_code="option.underlying_return_ratio",
                        unit="ratio",
                        base_value=Decimal(f"{underlying_price:.6f}"),
                        point_estimate=u_q["p50"],
                        quantiles=u_q,
                        outcome_kind="option.underlying_direction",
                        reason_codes=[],
                    )
                )
            else:
                projections.append(
                    TermMetricProjectionRecord(
                        metric_code="option.underlying_return_ratio",
                        unit="ratio",
                        base_value=(
                            Decimal(f"{underlying_price:.6f}")
                            if underlying_price is not None
                            else None
                        ),
                        point_estimate=None,
                        quantiles={},
                        outcome_kind="option.underlying_direction",
                        reason_codes=(
                            ["OPTION.PRICING_INPUTS_MISSING"]
                            if (underlying_price is None or not implied_vol)
                            else ["COMMON.INSUFFICIENT_HISTORY_BARS"]
                        ),
                    )
                )

            at_or_past_expiry = bool(
                mat is not None
                and (
                    mat.maturity_reason == "EXPIRY_CAPPED"
                    or (
                        mat.maturity_at is not None
                        and last_trade_utc is not None
                        and _as_utc(mat.maturity_at) >= last_trade_utc
                    )
                    or (
                        mat.maturity_at is not None
                        and expiry_utc is not None
                        and _as_utc(mat.maturity_at) >= expiry_utc
                    )
                )
            )
            base_iv_pts = (
                Decimal(f"{float(implied_vol) * 100.0:.6f}") if implied_vol is not None else None
            )
            if at_or_past_expiry:
                projections.append(
                    TermMetricProjectionRecord(
                        metric_code="option.iv_change_vol_pts",
                        unit="vol_pts",
                        base_value=base_iv_pts,
                        point_estimate=None,
                        quantiles={},
                        outcome_kind="option.iv_direction",
                        reason_codes=["OPTION.IV_NOT_APPLICABLE_AT_EXPIRY"],
                    )
                )
            elif has_cone and implied_vol is not None and implied_vol > 0:
                iv_pts = float(implied_vol) * 100.0
                # Mean reversion toward 20 vol_pts anchor with vol-of-vol cone
                mean_rev_pts = (20.0 - iv_pts) * (1.0 - math.exp(-eff_days / 45.0))
                vol_of_vol_pts = max(0.8, 0.35 * iv_pts * math.sqrt(eff_years))
                iv_q = {
                    "p10": float(max(-iv_pts + 0.5, mean_rev_pts - 1.28 * vol_of_vol_pts)),
                    "p25": float(max(-iv_pts + 0.5, mean_rev_pts - 0.67 * vol_of_vol_pts)),
                    "p50": float(max(-iv_pts + 0.5, mean_rev_pts)),
                    "p75": float(mean_rev_pts + 0.67 * vol_of_vol_pts),
                    "p90": float(mean_rev_pts + 1.28 * vol_of_vol_pts),
                }
                projections.append(
                    TermMetricProjectionRecord(
                        metric_code="option.iv_change_vol_pts",
                        unit="vol_pts",
                        base_value=base_iv_pts,
                        point_estimate=iv_q["p50"],
                        quantiles=iv_q,
                        outcome_kind="option.iv_direction",
                        reason_codes=[],
                    )
                )
            else:
                projections.append(
                    TermMetricProjectionRecord(
                        metric_code="option.iv_change_vol_pts",
                        unit="vol_pts",
                        base_value=base_iv_pts,
                        point_estimate=None,
                        quantiles={},
                        outcome_kind="option.iv_direction",
                        reason_codes=(
                            ["OPTION.IMPLIED_VOLATILITY_MISSING"]
                            if implied_vol is None
                            else ["COMMON.INSUFFICIENT_HISTORY_BARS"]
                        ),
                    )
                )
            return projections

        spec = AssetTermForecastSpec(
            asset_type="option",
            primary_metric_code="option.contract_bounded_return_ratio",
            return_basis="long_contract_ask_to_bid_or_settlement",
            price_basis="option_contract_premium",
            currency=snapshot.identity.currency or "CNY",
            calendar_code=calendar_code,
            base_reference_value=entry_ask,
            calendar_days_per_session_day=365.0 / 244.0,
            neutral_band_kappa=0.15,
            fat_tail_df=5.0,
            lower_bound=-1.0,
            price_benchmark_id=underlying_id,
            model_version="option-payoff-canonical-v2",
            oof_by_horizon=oof_by_horizon,
        )
        base_records = build_six_horizon_term_forecasts(
            snapshot=snapshot,
            features=features,
            quality=quality,
            spec=spec,
            pit_points=pit_points,
            pre_resolved_maturities=maturities,
            auxiliary_builder=build_aux,
        )

        # Refine primary contract quantiles via exact BSM / intrinsic terminal payoff mapping
        # whenever complete frozen option pricing inputs and sufficient history exist.
        if (
            pricing_input is None
            or implied_vol is None
            or implied_vol <= 0
            or entry_ask is None
            or entry_ask <= 0
            or len(pit_points) < MIN_HISTORY_BARS
            or quality.status == "REJECTED"
        ):
            return base_records

        cost_rate, _ = extract_round_trip_cost_rate(snapshot)
        refined: list[TermForecastRecord] = []
        for rec in base_records:
            if rec.disclosure_tier == "INSUFFICIENT_DATA":
                refined.append(rec)
                continue
            mat = maturities[rec.horizon_code]
            raw_eff = mat.metrics.get("effective_calendar_days")
            if raw_eff is not None:
                eff_days = max(0.0, float(raw_eff))
            elif mat.maturity_at is not None:
                eff_days = max(
                    0.0, (_as_utc(mat.maturity_at) - cutoff_utc).total_seconds() / 86400.0
                )
            else:
                eff_days = float(
                    {"1d": 1, "7d": 7, "30d": 30, "90d": 90, "180d": 180, "365d": 365}[
                        rec.horizon_code
                    ]
                )

            horizon_years = (
                float(pricing_input.time_to_expiry_years)
                if mat.maturity_reason == "EXPIRY_CAPPED"
                else eff_days / 365.0
            )
            payoff_raw_q = _project_option_payoff_raw_quantiles(
                pricing_input=pricing_input,
                implied_vol=float(implied_vol),
                entry_ask=float(entry_ask),
                horizon_years=horizon_years,
                underlying_annual_drift=u_annual_drift,
            )
            dist = build_canonical_terminal_distribution(
                raw_quantiles=payoff_raw_q,
                probability_grid=CANONICAL_PROBABILITY_GRID,
                lower_bound=-1.0,
            )
            tau_f = float(rec.neutral_band_tau)
            summary = dist.export_summary(
                neutral_band_tau=tau_f,
                cost_rate_assumed=cost_rate,
                base_reference_value=float(entry_ask),
            )
            if rec.disclosure_tier == "SCENARIO_CONE_ONLY" or mat.maturity_at is None:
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
                    reason_codes=tuple(rec.reason_codes),
                )
                refined.append(
                    rec.model_copy(
                        update={
                            "return_quantiles": cone_gated.return_quantiles,
                            "price_quantiles": cone_gated.price_quantiles,
                            "auxiliary_projections": build_aux(
                                rec.horizon_code, max(1.0, eff_days), summary, cone_gated
                            ),
                        }
                    )
                )
                continue

            hist_samples = build_historical_horizon_samples(
                canonical_id=snapshot.identity.canonical_id,
                points=pit_points,
                effective_calendar_days=max(1.0, eff_days),
                calendar_days_per_session_day=spec.calendar_days_per_session_day,
            )
            neff_res = compute_active_bucket_neff(hist_samples)
            oof = (oof_by_horizon or {}).get(rec.horizon_code)
            if oof is not None and oof.n_eff is not None:
                neff_res = replace(
                    neff_res,
                    n_eff=oof.n_eff,
                    total_samples=max(neff_res.total_samples, oof.sample_count),
                )
            gated = gate_terminal_forecast_by_state_machine(
                distribution_summary=summary,
                neff_result=neff_res,
                asset_type="option",
                has_required_pit_fields=True,
                history_bar_count=len(pit_points),
                oof_evaluated=oof.oof_evaluated if oof else False,
                oof_interval_80_coverage=oof.oof_interval_80_coverage if oof else None,
                baseline_brier_score=oof.baseline_brier_score if oof else 0.20,
                bss_ci95_lower=oof.bss_ci95_lower if oof else None,
                multiple_comparisons_controlled=(
                    oof.multiple_comparisons_controlled if oof else False
                ),
                forward_shadow_days=oof.forward_shadow_days if oof else 0,
                matured_forward_outcomes=oof.matured_forward_outcomes if oof else 0,
                sample_count=oof.sample_count if oof else 0,
                unique_evaluation_days=oof.unique_evaluation_days if oof else 0,
                mean_net_utility=oof.mean_net_utility if oof else None,
                delta_net_utility_ci_lower=oof.delta_net_utility_ci_lower if oof else None,
                approvals_complete=oof.approvals_complete if oof else False,
                is_pooled=oof.is_pooled if oof else False,
            )
            refined.append(
                rec.model_copy(
                    update={
                        "up_probability": gated.up_probability,
                        "flat_probability": gated.flat_probability,
                        "down_probability": gated.down_probability,
                        "gross_up_probability": gated.gross_up_probability,
                        "return_quantiles": gated.return_quantiles,
                        "price_quantiles": gated.price_quantiles,
                        "n_eff": gated.n_eff,
                        "disclosure_tier": gated.disclosure_tier,
                        "reason_codes": list(
                            dict.fromkeys([*rec.reason_codes, *gated.reason_codes])
                        ),
                        "auxiliary_projections": build_aux(
                            rec.horizon_code, max(1.0, eff_days), summary, gated
                        ),
                    }
                )
            )
        return refined
