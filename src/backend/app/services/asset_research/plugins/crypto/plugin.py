"""Concrete crypto 6-horizon plugin (Cells 19-24: single-venue Binance USDT baseline + depeg/funding aux)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from decimal import Decimal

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

CRYPTO_SINGLE_VENUE_BENCHMARK_ID = "CRYPTO_SINGLE_VENUE_BINANCE_USDT"


class CryptoAssetResearchPlugin(ConfiguredAssetResearchPlugin):
    """209B single-venue USDT baseline crypto plugin physically isolated from 209D composite USD."""

    def __init__(
        self,
        reason_codes: tuple[str, ...] = (
            "CRYPTO.REGION_RESTRICTED",
            "CRYPTO.VENUE_UNVERIFIED",
            "CRYPTO.ONCHAIN_UNSUPPORTED",
        ),
    ) -> None:
        super().__init__(asset_type="crypto", reason_codes=reason_codes)

    def extract_reference_series(
        self,
        snapshot: RawAssetSnapshot,
        *,
        cutoff_at=None,
    ) -> tuple[str, str, str | None, list[ReferenceSeriesPoint]]:
        points = extract_pit_reference_points(
            history_rows=snapshot.history_rows,
            cutoff_at=cutoff_at or snapshot.cutoff_at,
            price_keys=("close", "price", "mid"),
        )
        return (
            "crypto.binance_usdt_spot_return_ratio",
            "binance_spot_usdt",
            CRYPTO_SINGLE_VENUE_BENCHMARK_ID,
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
        crypto_raw = self._mapping(snapshot.raw_fields.get("crypto"))
        feat_vals = features.values if features is not None else {}

        base_price = self._first_number(
            quote.get("price"),
            crypto_raw.get("price"),
            quote.get("mid"),
            pit_points[-1].value if pit_points else None,
        )
        depeg_bps = self._first_number(
            feat_vals.get("stablecoin_depeg_bps"),
            crypto_raw.get("stablecoin_depeg_bps"),
            crypto_raw.get("depeg_bps"),
        )
        if depeg_bps is None:
            stable_rate = self._number(crypto_raw.get("stablecoin_usd_rate"))
            if stable_rate is not None and stable_rate > 0:
                depeg_bps = abs(stable_rate - 1.0) * 10000.0

        funding_rate_8h = self._first_number(
            feat_vals.get("funding_rate"),
            crypto_raw.get("funding_rate"),
        )

        def build_aux(
            _horizon: HorizonCode,
            eff_days: float,
            summary: TerminalDistributionSummary | None,
            gated: GatedTermForecastOutput | None,
        ) -> list[TermMetricProjectionRecord]:
            projections: list[TermMetricProjectionRecord] = []
            has_cone = summary is not None and gated is not None and bool(gated.return_quantiles)

            if has_cone and depeg_bps is not None:
                spread = max(2.0, 4.0 * math.sqrt(max(eff_days, 1.0)))
                center = max(0.0, float(depeg_bps) * math.exp(-eff_days / 30.0))
                depeg_q = {
                    "p10": max(0.0, center - 1.28 * spread),
                    "p25": max(0.0, center - 0.67 * spread),
                    "p50": center,
                    "p75": center + 0.67 * spread,
                    "p90": center + 1.28 * spread,
                }
                projections.append(
                    TermMetricProjectionRecord(
                        metric_code="crypto.stablecoin_depeg_bps",
                        unit="bps",
                        base_value=Decimal(f"{depeg_bps:.6f}"),
                        point_estimate=depeg_q["p50"],
                        quantiles=depeg_q,
                        outcome_kind="crypto.stablecoin_depeg_bps",
                        reason_codes=[],
                    )
                )
            else:
                projections.append(
                    TermMetricProjectionRecord(
                        metric_code="crypto.stablecoin_depeg_bps",
                        unit="bps",
                        base_value=Decimal(f"{depeg_bps:.6f}") if depeg_bps is not None else None,
                        point_estimate=None,
                        quantiles={},
                        outcome_kind="crypto.stablecoin_depeg_bps",
                        reason_codes=(
                            ["CRYPTO.STABLECOIN_REFERENCE_MISSING"]
                            if depeg_bps is None
                            else ["COMMON.INSUFFICIENT_HISTORY_BARS"]
                        ),
                    )
                )

            if has_cone and funding_rate_8h is not None:
                # 3 funding settlements per day with exponential decay toward neutral 0.01%/8h baseline
                neutral_8h = 0.0001
                intervals = 3.0 * eff_days
                decay = (1.0 - math.exp(-eff_days / 14.0)) / max(eff_days / 14.0, 1e-6)
                eff_rate = decay * float(funding_rate_8h) + (1.0 - decay) * neutral_8h
                cum_mid = eff_rate * intervals
                band = 0.00025 * math.sqrt(max(intervals, 1.0))
                fund_q = {
                    "p10": float(cum_mid - 1.28 * band),
                    "p25": float(cum_mid - 0.67 * band),
                    "p50": float(cum_mid),
                    "p75": float(cum_mid + 0.67 * band),
                    "p90": float(cum_mid + 1.28 * band),
                }
                projections.append(
                    TermMetricProjectionRecord(
                        metric_code="crypto.perp_funding_cum_ratio",
                        unit="ratio",
                        base_value=Decimal(f"{funding_rate_8h:.8f}"),
                        point_estimate=fund_q["p50"],
                        quantiles=fund_q,
                        outcome_kind="crypto.perp_funding_cum_ratio",
                        reason_codes=[],
                    )
                )
            else:
                projections.append(
                    TermMetricProjectionRecord(
                        metric_code="crypto.perp_funding_cum_ratio",
                        unit="ratio",
                        base_value=(
                            Decimal(f"{funding_rate_8h:.8f}")
                            if funding_rate_8h is not None
                            else None
                        ),
                        point_estimate=None,
                        quantiles={},
                        outcome_kind="crypto.perp_funding_cum_ratio",
                        reason_codes=(
                            ["CRYPTO.FUNDING_RATE_UNAVAILABLE"]
                            if funding_rate_8h is None
                            else ["COMMON.INSUFFICIENT_HISTORY_BARS"]
                        ),
                    )
                )
            return projections

        spec = AssetTermForecastSpec(
            asset_type="crypto",
            primary_metric_code="crypto.binance_usdt_spot_return_ratio",
            return_basis="spot_close_usdt",
            price_basis="binance_spot_usdt",
            currency=snapshot.identity.currency or "USDT",
            calendar_code="UTC_24X7",
            base_reference_value=base_price,
            calendar_days_per_session_day=1.0,
            neutral_band_kappa=0.15,
            fat_tail_df=5.0,
            lower_bound=-1.0,
            price_benchmark_id=CRYPTO_SINGLE_VENUE_BENCHMARK_ID,
            extra_reason_codes=("CRYPTO.SINGLE_VENUE_USDT_BASELINE",),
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
