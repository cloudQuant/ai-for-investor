"""Concrete FX 6-horizon plugin (Cells 13-18: locked price_convention spot mid return + carry aux)."""

from __future__ import annotations

from collections.abc import Mapping

from app.schemas.asset_research import (
    FeatureSet,
    FxIdentityDetails,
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


class FxAssetResearchPlugin(ConfiguredAssetResearchPlugin):
    """FX plugin strictly locking identity price_convention (e.g. CNY_PER_USD) across 6 horizons."""

    def __init__(
        self,
        reason_codes: tuple[str, ...] = (
            "FX.PRICE_CONVENTION_UNKNOWN",
            "FX.REFERENCE_ONLY",
            "FX.MACRO_MISSING",
        ),
    ) -> None:
        super().__init__(asset_type="fx", reason_codes=reason_codes)

    def _convention_context(self, snapshot: RawAssetSnapshot) -> tuple[str | None, bool, bool]:
        """Return ``(locked_convention, should_invert_raw, convention_valid)``."""
        details = snapshot.identity.details
        fx_raw = self._mapping(snapshot.raw_fields.get("fx"))
        if not isinstance(details, FxIdentityDetails):
            raw_conv = str(fx_raw.get("price_convention") or "").strip().upper()
            return (raw_conv or None, False, bool(raw_conv))

        locked = details.price_convention.strip().upper()
        base = details.base_currency.strip().upper()
        quote = details.quote_currency.strip().upper()
        quote_per_base = f"{quote}_PER_{base}"
        base_per_quote = f"{base}_PER_{quote}"
        if locked not in {quote_per_base, base_per_quote}:
            return (locked, False, False)

        source_conv = str(fx_raw.get("price_convention") or locked).strip().upper()
        if source_conv == locked:
            return (locked, False, True)
        if source_conv in {quote_per_base, base_per_quote}:
            return (locked, True, True)
        return (locked, False, False)

    def extract_reference_series(
        self,
        snapshot: RawAssetSnapshot,
        *,
        cutoff_at=None,
    ) -> tuple[str, str, str | None, list[ReferenceSeriesPoint]]:
        locked_conv, invert_raw, valid_conv = self._convention_context(snapshot)
        conv_label = (locked_conv or "spot_mid").lower()
        points = (
            extract_pit_reference_points(
                history_rows=snapshot.history_rows,
                cutoff_at=cutoff_at or snapshot.cutoff_at,
                price_keys=("mid", "spot_mid", "close", "price"),
                invert_reciprocal=invert_raw,
            )
            if valid_conv
            else []
        )
        return (
            "fx.spot_mid_return_ratio",
            f"spot_mid_{conv_label}",
            locked_conv,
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
        locked_conv, invert_raw, valid_conv = self._convention_context(snapshot)
        _, price_basis, _, pit_points = self.extract_reference_series(snapshot)
        quote = self._mapping(snapshot.raw_fields.get("snapshot"))
        fx_raw = self._mapping(snapshot.raw_fields.get("fx"))

        raw_mid = self._first_number(quote.get("mid"), fx_raw.get("mid"), fx_raw.get("spot_mid"))
        if raw_mid is None:
            bid = self._number(quote.get("bid"))
            ask = self._number(quote.get("ask"))
            if bid is not None and ask is not None and bid > 0 and ask >= bid:
                raw_mid = (bid + ask) / 2.0
        if raw_mid is None:
            raw_mid = self._number(quote.get("price"))

        base_mid: float | None = None
        if valid_conv:
            if raw_mid is not None and raw_mid > 0:
                base_mid = (1.0 / raw_mid) if invert_raw else raw_mid
            elif pit_points:
                base_mid = pit_points[-1].value

        details = snapshot.identity.details
        quote_ccy = (
            details.quote_currency
            if isinstance(details, FxIdentityDetails)
            else (snapshot.identity.currency or "USD")
        )
        raw_cal = self._mapping(snapshot.raw_fields.get("calendar"))
        calendar_code = str(
            raw_cal.get("calendar_id") or getattr(details, "calendar_id", None) or "FX_NY17"
        )
        annual_carry = self._first_number(
            features.values.get("carry_estimate") if features else None,
            features.values.get("rate_differential") if features else None,
            fx_raw.get("carry_estimate"),
            fx_raw.get("rate_differential"),
        )
        if annual_carry is not None and invert_raw:
            annual_carry = -annual_carry

        def build_aux(
            _horizon: HorizonCode,
            eff_days: float,
            summary: TerminalDistributionSummary | None,
            gated: GatedTermForecastOutput | None,
        ) -> list[TermMetricProjectionRecord]:
            if (
                summary is None
                or gated is None
                or not gated.return_quantiles
                or annual_carry is None
            ):
                reasons = (
                    ["FX.CARRY_RATE_UNAVAILABLE"]
                    if annual_carry is None
                    else ["COMMON.INSUFFICIENT_HISTORY_BARS"]
                )
                return [
                    TermMetricProjectionRecord(
                        metric_code="fx.carry_inclusive_return_ratio",
                        unit="ratio",
                        base_value=self._decimal_number(base_mid),
                        point_estimate=None,
                        quantiles={},
                        outcome_kind="fx.direction_pnl",
                        reason_codes=reasons,
                    )
                ]
            carry_shift = float(annual_carry) * (eff_days / 365.0)
            carry_q = {
                k: float(max(-1.0, val + carry_shift)) for k, val in gated.return_quantiles.items()
            }
            return [
                TermMetricProjectionRecord(
                    metric_code="fx.carry_inclusive_return_ratio",
                    unit="ratio",
                    base_value=self._decimal_number(base_mid),
                    point_estimate=carry_q.get("p50"),
                    quantiles=carry_q,
                    outcome_kind="fx.direction_pnl",
                    reason_codes=[],
                )
            ]

        return_basis = f"spot_mid:{locked_conv}" if locked_conv else "spot_mid:UNKNOWN"
        extra_reasons = () if valid_conv else ("FX.PRICE_CONVENTION_UNKNOWN",)
        spec = AssetTermForecastSpec(
            asset_type="fx",
            primary_metric_code="fx.spot_mid_return_ratio",
            return_basis=return_basis,
            price_basis=price_basis,
            currency=quote_ccy,
            calendar_code=calendar_code,
            base_reference_value=base_mid,
            calendar_days_per_session_day=365.0 / 260.0,
            neutral_band_kappa=0.12,
            fat_tail_df=6.0,
            lower_bound=-1.0,
            extra_reason_codes=extra_reasons,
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
