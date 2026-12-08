"""Concrete bond 6-horizon plugin (Cells 7-12: dirty total return ratio + YTM change bps aux)."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from app.schemas.asset_research import (
    FeatureSet,
    HorizonCode,
    QualityAssessment,
    RawAssetSnapshot,
    ReferenceSeriesPoint,
    TermForecastRecord,
    TermMetricProjectionRecord,
)
from app.services.asset_research.calendar import HorizonMaturity
from app.services.asset_research.forecasting import (
    GatedTermForecastOutput,
    TerminalDistributionSummary,
)
from app.services.asset_research.plugins.base import ConfiguredAssetResearchPlugin
from app.services.asset_research.term_forecast_builder import (
    AssetTermForecastSpec,
    HorizonOofOverrides,
    build_six_horizon_term_forecasts,
    extract_pit_reference_points,
)


def _normalize_ytm_to_decimal_and_bps(raw_ytm: float | None) -> tuple[float, float] | None:
    """Normalize YTM (either decimal like 0.0235 or percentage like 2.35) to (decimal, bps)."""
    if raw_ytm is None:
        return None
    if abs(raw_ytm) < 0.5:
        return float(raw_ytm), float(raw_ytm * 10000.0)
    return float(raw_ytm / 100.0), float(raw_ytm * 100.0)


class BondAssetResearchPlugin(ConfiguredAssetResearchPlugin):
    """Bond plugin keeping dirty total return in ratio and YTM change in auxiliary bps."""

    def __init__(
        self,
        reason_codes: tuple[str, ...] = (
            "BOND.PRICE_IDENTITY_MISMATCH",
            "BOND.CURVE_MISSING",
            "BOND.PERPETUAL_MODEL_REQUIRED",
            "BOND.SPECIALIZED_MODEL_REQUIRED",
            "BOND.VALUATION_NOT_EXECUTABLE",
        ),
    ) -> None:
        super().__init__(asset_type="bond", reason_codes=reason_codes)

    def extract_reference_series(
        self,
        snapshot: RawAssetSnapshot,
        *,
        cutoff_at=None,
    ) -> tuple[str, str, str | None, list[ReferenceSeriesPoint]]:
        def _extract_ytm_bps(row: Mapping[str, Any]) -> float | None:
            raw_y = self._first_number(row.get("yield_to_maturity"), row.get("ytm"))
            norm = _normalize_ytm_to_decimal_and_bps(raw_y)
            return norm[1] if norm is not None else None

        points = extract_pit_reference_points(
            history_rows=snapshot.history_rows,
            cutoff_at=cutoff_at or snapshot.cutoff_at,
            price_keys=("dirty_price", "full_price", "official_valuation", "close", "price"),
            aux_extractors={"bond.ytm_bps": _extract_ytm_bps},
        )
        return (
            "bond.dirty_total_return_ratio",
            "dirty_total_return_equiv_cny",
            None,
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
        _, _, _, pit_points = self.extract_reference_series(snapshot)
        quote = self._mapping(snapshot.raw_fields.get("snapshot"))
        bond_raw = self._mapping(snapshot.raw_fields.get("bond"))
        feat_vals = features.values if features is not None else {}

        clean_p = self._first_number(feat_vals.get("clean_price"), bond_raw.get("clean_price"))
        accrued_p = self._first_number(
            feat_vals.get("accrued_interest"), bond_raw.get("accrued_interest")
        )
        summed_dirty = (
            (clean_p + accrued_p)
            if clean_p is not None and accrued_p is not None and (clean_p + accrued_p) > 0
            else None
        )
        base_dirty = self._first_number(
            feat_vals.get("dirty_price"),
            bond_raw.get("dirty_price"),
            bond_raw.get("full_price"),
            summed_dirty,
            quote.get("official_valuation"),
            bond_raw.get("official_valuation"),
            quote.get("price"),
            pit_points[-1].value if pit_points else None,
        )
        raw_ytm = self._first_number(
            feat_vals.get("yield_to_maturity"),
            bond_raw.get("yield_to_maturity"),
            bond_raw.get("ytm"),
        )
        ytm_pair = _normalize_ytm_to_decimal_and_bps(raw_ytm)
        mod_duration = self._first_number(
            feat_vals.get("modified_duration"),
            bond_raw.get("modified_duration"),
            bond_raw.get("duration"),
        )

        details = snapshot.identity.details
        raw_cal = self._mapping(snapshot.raw_fields.get("calendar"))
        calendar_code = str(
            raw_cal.get("calendar_id")
            or getattr(details, "settlement_calendar_id", None)
            or "IB_CN_BOND"
        )

        drift_override: float | None = None
        if ytm_pair is not None:
            ytm_dec, _ = ytm_pair
            yield_chg_bps = self._first_number(
                feat_vals.get("yield_change_bps"),
                bond_raw.get("yield_change_bps"),
                bond_raw.get("ytm_change_bps"),
            )
            carry_per_day = ytm_dec / 365.0
            if yield_chg_bps is not None and mod_duration is not None and mod_duration > 0:
                # Rising yield momentum exerts negative price drift on dirty total return
                shock_per_day = -(yield_chg_bps / 10000.0) * min(mod_duration, 15.0) / 20.0
                drift_override = carry_per_day + max(-0.0025, min(0.0025, shock_per_day))

        def build_aux(
            _horizon: HorizonCode,
            eff_days: float,
            summary: TerminalDistributionSummary | None,
            gated: GatedTermForecastOutput | None,
        ) -> list[TermMetricProjectionRecord]:
            base_ytm_dec = Decimal(f"{ytm_pair[1]:.6f}") if ytm_pair is not None else None
            if (
                summary is None
                or gated is None
                or not gated.return_quantiles
                or ytm_pair is None
                or mod_duration is None
                or mod_duration <= 0
            ):
                reasons = (
                    ["BOND.DURATION_OR_YTM_UNAVAILABLE"]
                    if (ytm_pair is None or mod_duration is None or mod_duration <= 0)
                    else ["COMMON.INSUFFICIENT_HISTORY_BARS"]
                )
                return [
                    TermMetricProjectionRecord(
                        metric_code="bond.ytm_change_bps",
                        unit="bps",
                        base_value=base_ytm_dec,
                        point_estimate=None,
                        quantiles={},
                        outcome_kind="bond.ytm_change_bps",
                        reason_codes=reasons,
                    )
                ]
            ytm_decimal, _ = ytm_pair
            carry_ratio = ytm_decimal * (eff_days / 365.0)
            dur = max(float(mod_duration), 0.05)

            # Inverse sign mapping: higher total return r -> lower YTM change (- (r - carry)/D_mod * 1e4).
            # Flip quantile endpoints so p10 <= p25 <= p50 <= p75 <= p90 holds strictly in bps!
            ret_q = gated.return_quantiles
            ytm_q = {
                "p10": float(-((ret_q["p90"] - carry_ratio) / dur) * 10000.0),
                "p25": float(-((ret_q["p75"] - carry_ratio) / dur) * 10000.0),
                "p50": float(-((ret_q["p50"] - carry_ratio) / dur) * 10000.0),
                "p75": float(-((ret_q["p25"] - carry_ratio) / dur) * 10000.0),
                "p90": float(-((ret_q["p10"] - carry_ratio) / dur) * 10000.0),
            }
            return [
                TermMetricProjectionRecord(
                    metric_code="bond.ytm_change_bps",
                    unit="bps",
                    base_value=base_ytm_dec,
                    point_estimate=ytm_q["p50"],
                    quantiles=ytm_q,
                    outcome_kind="bond.ytm_change_bps",
                    reason_codes=[],
                )
            ]

        spec = AssetTermForecastSpec(
            asset_type="bond",
            primary_metric_code="bond.dirty_total_return_ratio",
            return_basis="dirty_total_return_equiv",
            price_basis="dirty_total_return_equiv_cny",
            currency=snapshot.identity.currency or "CNY",
            calendar_code=calendar_code,
            base_reference_value=base_dirty,
            calendar_days_per_session_day=365.0 / 250.0,
            neutral_band_kappa=0.10,
            fat_tail_df=8.0,
            lower_bound=-1.0,
            drift_per_day_override=drift_override,
            oof_by_horizon=oof_by_horizon,
        )
        return build_six_horizon_term_forecasts(
            snapshot=snapshot,
            features=features,
            quality=quality,
            spec=spec,
            pit_points=pit_points,
            pre_resolved_maturities=pre_resolved_maturities,
            auxiliary_builder=build_aux,
        )
