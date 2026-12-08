"""Concrete futures 6-horizon plugin (Cells 1-6: contract settlement return + roll-adjusted aux)."""

from __future__ import annotations

from collections.abc import Mapping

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


class FuturesAssetResearchPlugin(ConfiguredAssetResearchPlugin):
    """Futures plugin delivering contract settlement return ratio and roll-adjusted return projections."""

    def __init__(
        self,
        reason_codes: tuple[str, ...] = (
            "FUTURES.CONTINUOUS_PRICE_NOT_TRADABLE",
            "FUTURES.NEAR_EXPIRY",
            "FUTURES.TERM_STRUCTURE_INCOMPLETE",
        ),
    ) -> None:
        super().__init__(asset_type="futures", reason_codes=reason_codes)

    def extract_reference_series(
        self,
        snapshot: RawAssetSnapshot,
        *,
        cutoff_at=None,
    ) -> tuple[str, str, str | None, list[ReferenceSeriesPoint]]:
        points = extract_pit_reference_points(
            history_rows=snapshot.history_rows,
            cutoff_at=cutoff_at or snapshot.cutoff_at,
            price_keys=("settlement", "settlement_price", "close", "price"),
        )
        return (
            "futures.contract_settlement_return_ratio",
            "contract_settlement_price",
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
        futures_raw = self._mapping(snapshot.raw_fields.get("futures"))
        base_ref = self._first_number(
            futures_raw.get("settlement"),
            futures_raw.get("settlement_price"),
            quote.get("settlement"),
            quote.get("price"),
            pit_points[-1].value if pit_points else None,
        )
        details = snapshot.identity.details
        raw_cal = self._mapping(snapshot.raw_fields.get("calendar"))
        calendar_code = str(
            raw_cal.get("calendar_id")
            or getattr(details, "trading_calendar_id", None)
            or snapshot.identity.venue
            or "CFFEX"
        )
        annualized_carry = self._first_number(
            features.values.get("annualized_carry") if features else None,
            futures_raw.get("annualized_carry"),
            futures_raw.get("carry"),
        )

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
                or annualized_carry is None
            ):
                reasons = (
                    ["FUTURES.TERM_STRUCTURE_INCOMPLETE"]
                    if annualized_carry is None
                    else ["COMMON.INSUFFICIENT_HISTORY_BARS"]
                )
                return [
                    TermMetricProjectionRecord(
                        metric_code="futures.roll_adjusted_return_ratio",
                        unit="ratio",
                        base_value=self._decimal_number(base_ref),
                        point_estimate=None,
                        quantiles={},
                        outcome_kind="futures.roll_aware_pnl",
                        reason_codes=reasons,
                    )
                ]
            roll_shift = float(annualized_carry) * (eff_days / 365.0)
            shifted_q = {
                k: float(max(-1.0, val + roll_shift)) for k, val in gated.return_quantiles.items()
            }
            return [
                TermMetricProjectionRecord(
                    metric_code="futures.roll_adjusted_return_ratio",
                    unit="ratio",
                    base_value=self._decimal_number(base_ref),
                    point_estimate=shifted_q.get("p50"),
                    quantiles=shifted_q,
                    outcome_kind="futures.roll_aware_pnl",
                    reason_codes=[],
                )
            ]

        spec = AssetTermForecastSpec(
            asset_type="futures",
            primary_metric_code="futures.contract_settlement_return_ratio",
            return_basis="contract_settlement",
            price_basis="contract_settlement_price",
            currency=snapshot.identity.currency or "CNY",
            calendar_code=calendar_code,
            base_reference_value=base_ref,
            calendar_days_per_session_day=365.0 / 244.0,
            neutral_band_kappa=0.15,
            fat_tail_df=6.0,
            lower_bound=-1.0,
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
