"""Concrete stock 6-horizon plugin (Cells 25-30: HFQ total return ratio + excess vs index aux)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from app.schemas.asset_research import (
    FeatureSet,
    HorizonCode,
    HorizonSpec,
    QualityAssessment,
    RawAssetSnapshot,
    ReferenceSeriesPoint,
    StockIdentityDetails,
    StockResearchDetails,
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


def enrich_stock_total_return_rows(
    history_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Derive ``total_return_hfq`` from explicit HFQ, ``adj_factor``, or ``cash_dividend``."""
    enriched: list[dict[str, Any]] = []
    cum_div_multiplier = 1.0
    for row in history_rows:
        if not isinstance(row, Mapping):
            continue
        item = dict(row)
        raw_close = ConfiguredAssetResearchPlugin._first_number(
            item.get("raw_close"), item.get("close"), item.get("price")
        )
        cash_div = (
            ConfiguredAssetResearchPlugin._first_number(
                item.get("cash_dividend"), item.get("dividend"), item.get("dividend_per_share")
            )
            or 0.0
        )
        if raw_close is not None and raw_close > 0 and cash_div > 0:
            cum_div_multiplier *= (raw_close + cash_div) / raw_close

        explicit_hfq = ConfiguredAssetResearchPlugin._first_number(
            item.get("total_return_hfq"), item.get("hfq_close")
        )
        adj_factor = ConfiguredAssetResearchPlugin._number(item.get("adj_factor"))
        if explicit_hfq is not None and explicit_hfq > 0:
            tr_val = explicit_hfq
        elif raw_close is not None and raw_close > 0 and adj_factor is not None and adj_factor > 0:
            tr_val = raw_close * adj_factor
        elif raw_close is not None and raw_close > 0:
            tr_val = raw_close * cum_div_multiplier
        else:
            tr_val = None

        if tr_val is not None and math.isfinite(tr_val) and tr_val > 0:
            item["total_return_hfq"] = float(tr_val)
        if raw_close is not None and math.isfinite(raw_close) and raw_close > 0:
            item.setdefault("raw_close", float(raw_close))
        enriched.append(item)
    return enriched


class StockAssetResearchPlugin(ConfiguredAssetResearchPlugin):
    """Stock 6-horizon plugin anchored on dividend-reinvested HFQ total return ratio."""

    def __init__(
        self,
        reason_codes: tuple[str, ...] = (
            "STOCK.TRADING_HALTED",
            "STOCK.ADJUSTMENT_FACTOR_MISSING",
            "STOCK.QUOTE_INCONSISTENT",
            "STOCK.FUNDAMENTALS_STALE",
        ),
    ) -> None:
        super().__init__(asset_type="stock", reason_codes=reason_codes)

    def _required_capabilities(self, snapshot: RawAssetSnapshot) -> set[str]:
        del snapshot
        return {"price"}

    def _missing_capability_reason(self) -> str:
        return "STOCK.REQUIRED_SOURCE_CAPABILITY_MISSING"

    def _degradable_reason_codes(self, snapshot: RawAssetSnapshot) -> set[str]:
        del snapshot
        return {
            "COMMON.BENCHMARK_MISSING",
            "STOCK.FUNDAMENTALS_STALE",
            "STOCK.NEWS_COVERAGE_LOW",
        }

    def _outcome_kinds(self, snapshot: RawAssetSnapshot | None) -> tuple[str, ...]:
        del snapshot
        return ("stock.total_return_hfq_ratio", "stock.excess_vs_index_ratio")

    def _signal_threshold(self) -> float:
        return 0.015

    def _horizon_spec(self, snapshot: RawAssetSnapshot | None) -> HorizonSpec:
        venue = (snapshot.identity.venue if snapshot is not None else None) or "SSE"
        cal_id = "SZSE" if str(venue).upper() in {"SZSE", "XSHE", "SZ"} else "SSE"
        return HorizonSpec(count=20, unit="TRADING_DAY", calendar_id=cal_id)

    def _asset_feature_values(self, snapshot: RawAssetSnapshot) -> dict[str, float | str | None]:
        stock = self._mapping(snapshot.raw_fields.get("stock"))
        quote = self._mapping(snapshot.raw_fields.get("snapshot"))
        enriched_rows = enrich_stock_total_return_rows(snapshot.history_rows)
        tr_series = [
            float(r["total_return_hfq"])
            for r in enriched_rows
            if isinstance(r.get("total_return_hfq"), (int, float))
        ]
        tr_mom_20 = (
            (tr_series[-1] / tr_series[max(0, len(tr_series) - 20)] - 1.0)
            if len(tr_series) >= 2 and tr_series[max(0, len(tr_series) - 20)] > 0
            else None
        )
        bench_ret_20 = self._first_number(
            stock.get("benchmark_return_20"), stock.get("index_return_20")
        )
        explicit_excess_20 = self._number(stock.get("excess_return_20"))
        excess_20 = (
            explicit_excess_20
            if explicit_excess_20 is not None
            else (
                (tr_mom_20 - bench_ret_20)
                if tr_mom_20 is not None and bench_ret_20 is not None
                else None
            )
        )
        return {
            "raw_close_price": self._first_number(
                quote.get("raw_close"),
                quote.get("price"),
                quote.get("close"),
                enriched_rows[-1].get("raw_close") if enriched_rows else None,
            ),
            "total_return_hfq": self._first_number(
                stock.get("total_return_hfq"),
                stock.get("hfq_close"),
                quote.get("total_return_hfq"),
                tr_series[-1] if tr_series else None,
            ),
            "total_return_momentum_20": tr_mom_20,
            "benchmark_return_20": bench_ret_20,
            "excess_return_20": excess_20,
            "dividend_yield_ttm": self._number(stock.get("dividend_yield_ttm")),
            "roe_ttm": self._number(stock.get("roe_ttm")),
        }

    def _domain_signal(
        self, features: FeatureSet, snapshot: RawAssetSnapshot
    ) -> tuple[float | None, int]:
        del snapshot
        vals = features.values
        components: list[float] = []
        tr_mom = self._first_number(vals.get("total_return_momentum_20"), vals.get("momentum_20"))
        if tr_mom is not None:
            components.append(0.70 * tr_mom)
        if (excess := self._number(vals.get("excess_return_20"))) is not None:
            components.append(0.35 * excess)
        if (div_yield := self._number(vals.get("dividend_yield_ttm"))) is not None:
            components.append(0.20 * div_yield * (20.0 / 252.0))
        finite = [c for c in components if math.isfinite(c)]
        return (sum(finite) if finite else None, len(finite))

    def _asset_details(
        self, snapshot: RawAssetSnapshot, features: FeatureSet | None
    ) -> StockResearchDetails:
        vals = features.values if features is not None else {}
        stock = self._mapping(snapshot.raw_fields.get("stock"))
        quote = self._mapping(snapshot.raw_fields.get("snapshot"))
        details = snapshot.identity.details
        ex_symbol = (
            details.exchange_symbol
            if isinstance(details, StockIdentityDetails)
            else snapshot.identity.display_symbol
        )
        return StockResearchDetails(
            exchange_symbol=ex_symbol,
            market_type=str(stock.get("market_type") or "A_SHARE"),
            raw_close_price=self._decimal_number(vals.get("raw_close_price")),
            total_return_hfq=self._decimal_number(vals.get("total_return_hfq")),
            dividend_yield_ttm=self._decimal_number(vals.get("dividend_yield_ttm")),
            benchmark_code=str(stock.get("benchmark_code") or "000300.SH"),
            excess_return_20=self._decimal_number(vals.get("excess_return_20")),
            trading_halted=bool(
                stock.get("trading_halted") is True or quote.get("trading_halted") is True
            ),
            valuation_reason_code=(
                str(stock.get("valuation_reason_code"))
                if stock.get("valuation_reason_code") is not None
                else None
            ),
        )

    def _pit_tr_and_raw_anchor(
        self,
        snapshot: RawAssetSnapshot,
        *,
        cutoff_at: datetime | None = None,
    ) -> tuple[list[ReferenceSeriesPoint], float | None, float | None]:
        """Return ``(hfq_pit_points, latest_tr_hfq, latest_raw_close_cny)``."""
        eff_cutoff = cutoff_at or snapshot.cutoff_at
        enriched_rows = enrich_stock_total_return_rows(snapshot.history_rows)
        hfq_points = extract_pit_reference_points(
            history_rows=enriched_rows,
            cutoff_at=eff_cutoff,
            price_keys=("total_return_hfq", "hfq_close", "close", "price"),
        )
        raw_points = extract_pit_reference_points(
            history_rows=enriched_rows,
            cutoff_at=eff_cutoff,
            price_keys=("raw_close", "close", "price"),
        )
        quote = self._mapping(snapshot.raw_fields.get("snapshot"))
        stock_raw = self._mapping(snapshot.raw_fields.get("stock"))
        latest_tr = self._first_number(
            stock_raw.get("total_return_hfq"),
            stock_raw.get("hfq_close"),
            quote.get("total_return_hfq"),
            hfq_points[-1].value if hfq_points else None,
        )
        latest_raw = self._first_number(
            quote.get("raw_close"),
            stock_raw.get("raw_close"),
            quote.get("price"),
            quote.get("close"),
            raw_points[-1].value if raw_points else None,
            latest_tr,
        )
        return hfq_points, latest_tr, latest_raw

    def extract_reference_series(
        self,
        snapshot: RawAssetSnapshot,
        *,
        cutoff_at: datetime | None = None,
    ) -> tuple[str, str, str | None, list[ReferenceSeriesPoint]]:
        hfq_points, latest_tr, latest_raw = self._pit_tr_and_raw_anchor(
            snapshot, cutoff_at=cutoff_at
        )
        stock_raw = self._mapping(snapshot.raw_fields.get("stock"))
        benchmark_id = str(stock_raw.get("benchmark_code") or "000300.SH")
        if (
            hfq_points
            and latest_tr is not None
            and latest_tr > 0
            and latest_raw is not None
            and latest_raw > 0
        ):
            scale = latest_raw / latest_tr
            display_points = [
                pt.model_copy(update={"value": float(pt.value * scale)}) for pt in hfq_points
            ]
        else:
            display_points = hfq_points
        return (
            "stock.total_return_hfq_ratio",
            "total_return_equiv_cny",
            benchmark_id,
            display_points,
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
        hfq_points, base_tr, raw_close_cny = self._pit_tr_and_raw_anchor(snapshot)
        stock_raw = self._mapping(snapshot.raw_fields.get("stock"))
        raw_cal = self._mapping(snapshot.raw_fields.get("calendar"))
        venue = snapshot.identity.venue or "SSE"
        default_cal = "SZSE" if str(venue).upper() in {"SZSE", "XSHE", "SZ"} else "SSE"
        calendar_code = str(raw_cal.get("calendar_id") or default_cal)
        benchmark_id = str(stock_raw.get("benchmark_code") or "000300.SH")

        annual_index_drift = self._first_number(
            stock_raw.get("benchmark_expected_annual_return"),
            (
                float(stock_raw["benchmark_return_20"]) * (252.0 / 20.0)
                if self._number(stock_raw.get("benchmark_return_20")) is not None
                else None
            ),
            0.0,
        )

        def build_aux(
            _horizon: HorizonCode,
            eff_days: float,
            summary: TerminalDistributionSummary | None,
            gated: GatedTermForecastOutput | None,
        ) -> list[TermMetricProjectionRecord]:
            if summary is None or gated is None or not gated.return_quantiles:
                return [
                    TermMetricProjectionRecord(
                        metric_code="stock.excess_vs_index_ratio",
                        unit="ratio",
                        base_value=self._decimal_number(base_tr),
                        point_estimate=None,
                        quantiles={},
                        outcome_kind="stock.excess_vs_index_ratio",
                        reason_codes=["COMMON.INSUFFICIENT_HISTORY_BARS"],
                    )
                ]
            bench_shift = float(annual_index_drift or 0.0) * (eff_days / 365.0)
            excess_q = {
                k: float(max(-1.0, val - bench_shift)) for k, val in gated.return_quantiles.items()
            }
            return [
                TermMetricProjectionRecord(
                    metric_code="stock.excess_vs_index_ratio",
                    unit="ratio",
                    base_value=self._decimal_number(base_tr),
                    point_estimate=excess_q.get("p50"),
                    quantiles=excess_q,
                    outcome_kind="stock.excess_vs_index_ratio",
                    reason_codes=[],
                )
            ]

        spec = AssetTermForecastSpec(
            asset_type="stock",
            primary_metric_code="stock.total_return_hfq_ratio",
            return_basis="total_return_hfq",
            price_basis="total_return_equiv_cny",
            currency=snapshot.identity.currency or "CNY",
            calendar_code=calendar_code,
            base_reference_value=base_tr,
            price_display_reference_value=raw_close_cny,
            calendar_days_per_session_day=365.0 / 244.0,
            neutral_band_kappa=0.15,
            fat_tail_df=6.0,
            lower_bound=-1.0,
            price_benchmark_id=benchmark_id,
            oof_by_horizon=oof_by_horizon,
        )
        return build_six_horizon_term_forecasts(
            snapshot=snapshot,
            features=features,
            quality=quality,
            spec=spec,
            pit_points=hfq_points,
            pre_resolved_maturities=pre_resolved_maturities,
            auxiliary_builder=build_aux,
        )
