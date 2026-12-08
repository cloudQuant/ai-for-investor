"""Concrete fund 6-horizon plugin (Cells 31-36: official adjusted NAV return + ETF market/premium aux)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from app.schemas.asset_research import (
    FeatureSet,
    FundIdentityDetails,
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
from app.services.asset_research.providers.akshare_parts.pit_vintage import daily_bar_available_at
from app.services.asset_research.term_forecast_builder import (
    AssetTermForecastSpec,
    HorizonOofOverrides,
    build_six_horizon_term_forecasts,
    extract_pit_reference_points,
)


def enrich_fund_adj_nav_rows(
    history_rows: Sequence[Mapping[str, Any]],
    *,
    is_qdii: bool = False,
    enforce_default_nav_lag: bool = False,
) -> list[dict[str, Any]]:
    """Derive ``official_adj_nav`` and preserve T+1 / T+2 ``vintage_available_at`` provenance."""
    lag_hours = 30 if is_qdii else 6
    enriched: list[dict[str, Any]] = []
    cum_div_multiplier = 1.0
    for row in history_rows:
        if not isinstance(row, Mapping):
            continue
        item = dict(row)
        unit_nav = ConfiguredAssetResearchPlugin._first_number(
            item.get("official_nav"), item.get("nav"), item.get("close"), item.get("price")
        )
        div_cash = (
            ConfiguredAssetResearchPlugin._first_number(
                item.get("distribution"), item.get("cash_dividend"), item.get("dividend")
            )
            or 0.0
        )
        if unit_nav is not None and unit_nav > 0 and div_cash > 0:
            cum_div_multiplier *= (unit_nav + div_cash) / unit_nav

        explicit_adj = ConfiguredAssetResearchPlugin._first_number(
            item.get("official_adj_nav"), item.get("adj_nav")
        )
        if explicit_adj is not None and explicit_adj > 0:
            adj_val = explicit_adj
        elif unit_nav is not None and unit_nav > 0:
            adj_val = unit_nav * cum_div_multiplier
        else:
            adj_val = None

        if adj_val is not None and math.isfinite(adj_val) and adj_val > 0:
            item["official_adj_nav"] = float(adj_val)
        if unit_nav is not None and math.isfinite(unit_nav) and unit_nav > 0:
            item.setdefault("official_nav", float(unit_nav))

        if (
            enforce_default_nav_lag
            and item.get("vintage_available_at") is None
            and item.get("available_at") is None
        ):
            raw_d = item.get("date") or item.get("as_of")
            parsed_d: date | None = None
            if isinstance(raw_d, date) and not isinstance(raw_d, datetime):
                parsed_d = raw_d
            elif isinstance(raw_d, str) and len(raw_d.strip()) >= 10:
                try:
                    parsed_d = date.fromisoformat(raw_d.strip()[:10])
                except ValueError:
                    parsed_d = None
            if parsed_d is not None:
                avail_utc = daily_bar_available_at(
                    parsed_d,
                    timezone_name="Asia/Shanghai",
                    close_hour=15,
                    close_minute=0,
                    publication_lag=timedelta(hours=lag_hours),
                )
                item["vintage_available_at"] = avail_utc.isoformat()
        enriched.append(item)
    return enriched


class FundAssetResearchPlugin(ConfiguredAssetResearchPlugin):
    """Fund 6-horizon plugin anchored on PIT-verified official adjusted NAV return ratio."""

    def __init__(
        self,
        reason_codes: tuple[str, ...] = (
            "FUND.OFFICIAL_NAV_MISSING",
            "FUND.TRACK_RECORD_INSUFFICIENT",
            "FUND.BENCHMARK_MISSING",
            "FUND.MANAGEMENT_EVIDENCE_LOW",
            "FUND.SPECIALIZED_MODEL_REQUIRED",
        ),
    ) -> None:
        super().__init__(asset_type="fund", reason_codes=reason_codes)

    def _pit_nav_context(
        self,
        snapshot: RawAssetSnapshot,
        *,
        cutoff_at: datetime | None = None,
    ) -> tuple[list[ReferenceSeriesPoint], float | None, float | None, float | None, bool]:
        """Return ``(adj_nav_points, base_adj_nav, display_unit_nav, market_price, is_listed)``."""
        eff_cutoff = cutoff_at or snapshot.cutoff_at
        cutoff_utc = (
            eff_cutoff.replace(tzinfo=UTC)
            if eff_cutoff.tzinfo is None
            else eff_cutoff.astimezone(UTC)
        )
        fund_raw = self._mapping(snapshot.raw_fields.get("fund"))
        quote = self._mapping(snapshot.raw_fields.get("snapshot"))
        fund_type = str(fund_raw.get("fund_type") or "").upper()
        is_qdii = bool(fund_raw.get("is_qdii") is True or fund_type == "QDII")
        enforce_lag = bool(fund_raw.get("enforce_nav_publication_lag") is True)

        enriched_rows = enrich_fund_adj_nav_rows(
            snapshot.history_rows,
            is_qdii=is_qdii,
            enforce_default_nav_lag=enforce_lag,
        )

        def _row_mkt_price(row: Mapping[str, Any]) -> float | None:
            return self._first_number(row.get("etf_market_price_cny"), row.get("market_price"))

        def _row_prem_bps(row: Mapping[str, Any]) -> float | None:
            explicit = self._first_number(
                row.get("etf_premium_discount_bps"), row.get("premium_discount_bps")
            )
            if explicit is not None:
                return explicit
            mp = _row_mkt_price(row)
            nv = self._first_number(row.get("official_nav"), row.get("nav"))
            if mp is not None and nv is not None and nv > 0:
                return float((mp / nv - 1.0) * 10000.0)
            return None

        adj_points = extract_pit_reference_points(
            history_rows=enriched_rows,
            cutoff_at=cutoff_utc,
            price_keys=("official_adj_nav", "adj_nav", "official_nav", "nav", "close"),
            aux_extractors={
                "fund.etf_market_price_cny": _row_mkt_price,
                "fund.etf_premium_discount_bps": _row_prem_bps,
            },
        )
        unit_nav_points = extract_pit_reference_points(
            history_rows=enriched_rows,
            cutoff_at=cutoff_utc,
            price_keys=("official_nav", "nav", "official_adj_nav", "close"),
        )

        top_nav_avail_raw = fund_raw.get("nav_available_at") or fund_raw.get("vintage_available_at")
        top_nav_visible = True
        if isinstance(top_nav_avail_raw, datetime):
            avail_dt = (
                top_nav_avail_raw.replace(tzinfo=UTC)
                if top_nav_avail_raw.tzinfo is None
                else top_nav_avail_raw.astimezone(UTC)
            )
            top_nav_visible = avail_dt <= cutoff_utc
        elif isinstance(top_nav_avail_raw, str) and top_nav_avail_raw.strip():
            try:
                avail_dt = datetime.fromisoformat(
                    top_nav_avail_raw.strip().replace("Z", "+00:00")
                ).astimezone(UTC)
                top_nav_visible = avail_dt <= cutoff_utc
            except ValueError:
                top_nav_visible = False

        base_adj_nav = self._first_number(
            fund_raw.get("official_adj_nav") if top_nav_visible else None,
            adj_points[-1].value if adj_points else None,
            fund_raw.get("official_nav") if top_nav_visible else None,
            fund_raw.get("nav") if top_nav_visible else None,
        )
        display_unit_nav = self._first_number(
            fund_raw.get("official_nav") if top_nav_visible else None,
            fund_raw.get("nav") if top_nav_visible else None,
            unit_nav_points[-1].value if unit_nav_points else None,
            base_adj_nav,
        )
        details = snapshot.identity.details
        is_listed = bool(
            (isinstance(details, FundIdentityDetails) and details.fund_identity_kind == "LISTING")
            or fund_type in {"ETF", "LOF"}
            or fund_raw.get("listed") is True
        )
        market_price = (
            self._first_number(
                fund_raw.get("etf_market_price_cny"),
                fund_raw.get("market_mid"),
                fund_raw.get("market_price"),
                quote.get("price"),
            )
            if is_listed
            else None
        )
        return adj_points, base_adj_nav, display_unit_nav, market_price, is_listed

    def extract_reference_series(
        self,
        snapshot: RawAssetSnapshot,
        *,
        cutoff_at: datetime | None = None,
    ) -> tuple[str, str, str | None, list[ReferenceSeriesPoint]]:
        adj_points, base_adj, display_nav, _, _ = self._pit_nav_context(
            snapshot, cutoff_at=cutoff_at
        )
        fund_raw = self._mapping(snapshot.raw_fields.get("fund"))
        details = snapshot.identity.details
        bench_id = (
            str(fund_raw.get("benchmark") or "")
            or (
                details.official_benchmark_id
                if isinstance(details, FundIdentityDetails) and details.official_benchmark_id
                else ""
            )
            or None
        )
        if (
            adj_points
            and base_adj is not None
            and base_adj > 0
            and display_nav is not None
            and display_nav > 0
        ):
            scale = display_nav / base_adj
            pts = [pt.model_copy(update={"value": float(pt.value * scale)}) for pt in adj_points]
        else:
            pts = adj_points
        return (
            "fund.official_adj_nav_return_ratio",
            "adj_nav_equiv_cny",
            bench_id,
            pts,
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
        adj_points, base_adj, display_nav, market_price, is_listed = self._pit_nav_context(snapshot)
        fund_raw = self._mapping(snapshot.raw_fields.get("fund"))
        details = snapshot.identity.details
        raw_cal = self._mapping(snapshot.raw_fields.get("calendar"))
        calendar_code = str(
            raw_cal.get("calendar_id")
            or getattr(details, "nav_calendar_id", None)
            or "SSE_FUND_NAV"
        )
        bench_id = (
            str(fund_raw.get("benchmark") or "")
            or (
                details.official_benchmark_id
                if isinstance(details, FundIdentityDetails) and details.official_benchmark_id
                else ""
            )
            or None
        )

        prem_disc_bps = self._first_number(
            fund_raw.get("etf_premium_discount_bps"),
            (
                float((market_price / display_nav - 1.0) * 10000.0)
                if (
                    is_listed
                    and market_price is not None
                    and display_nav is not None
                    and display_nav > 0
                )
                else None
            ),
            (
                (nav_pd * 10000.0)
                if (
                    is_listed
                    and features is not None
                    and (nav_pd := self._number(features.values.get("nav_premium_discount")))
                    is not None
                )
                else None
            ),
        )

        def build_aux(
            _horizon: HorizonCode,
            eff_days: float,
            summary: TerminalDistributionSummary | None,
            gated: GatedTermForecastOutput | None,
        ) -> list[TermMetricProjectionRecord]:
            if not is_listed:
                return [
                    TermMetricProjectionRecord(
                        metric_code="fund.etf_market_price_cny",
                        unit="CNY",
                        base_value=None,
                        point_estimate=None,
                        quantiles={},
                        outcome_kind="fund.etf_market_return",
                        reason_codes=["FUND.NOT_APPLICABLE_OFF_EXCHANGE"],
                    ),
                    TermMetricProjectionRecord(
                        metric_code="fund.etf_premium_discount_bps",
                        unit="bps",
                        base_value=None,
                        point_estimate=None,
                        quantiles={},
                        outcome_kind="fund.etf_premium_discount_bps",
                        reason_codes=["FUND.NOT_APPLICABLE_OFF_EXCHANGE"],
                    ),
                ]

            has_cone = (
                summary is not None
                and gated is not None
                and bool(gated.return_quantiles)
                and display_nav is not None
                and display_nav > 0
            )
            projections: list[TermMetricProjectionRecord] = []
            if has_cone and market_price is not None and market_price > 0:
                assert gated is not None and display_nav is not None
                prem_ratio_0 = (prem_disc_bps / 10000.0) if prem_disc_bps is not None else 0.0
                decayed_prem = prem_ratio_0 * math.exp(-eff_days / 10.0)
                mkt_q = {
                    k: float(max(0.0, display_nav * (1.0 + val) * (1.0 + decayed_prem)))
                    for k, val in gated.return_quantiles.items()
                }
                projections.append(
                    TermMetricProjectionRecord(
                        metric_code="fund.etf_market_price_cny",
                        unit="CNY",
                        base_value=Decimal(f"{market_price:.6f}"),
                        point_estimate=mkt_q.get("p50"),
                        quantiles=mkt_q,
                        outcome_kind="fund.etf_market_return",
                        reason_codes=[],
                    )
                )
            else:
                projections.append(
                    TermMetricProjectionRecord(
                        metric_code="fund.etf_market_price_cny",
                        unit="CNY",
                        base_value=(
                            Decimal(f"{market_price:.6f}") if market_price is not None else None
                        ),
                        point_estimate=None,
                        quantiles={},
                        outcome_kind="fund.etf_market_return",
                        reason_codes=(
                            ["FUND.SECONDARY_MARKET_DATA_PARTIAL"]
                            if market_price is None
                            else ["COMMON.INSUFFICIENT_HISTORY_BARS"]
                        ),
                    )
                )

            if has_cone and prem_disc_bps is not None:
                center_bps = float(prem_disc_bps) * math.exp(-eff_days / 10.0)
                band_bps = max(5.0, 8.0 * math.sqrt(min(max(eff_days, 1.0), 20.0)))
                prem_q = {
                    "p10": float(center_bps - 1.28 * band_bps),
                    "p25": float(center_bps - 0.67 * band_bps),
                    "p50": float(center_bps),
                    "p75": float(center_bps + 0.67 * band_bps),
                    "p90": float(center_bps + 1.28 * band_bps),
                }
                projections.append(
                    TermMetricProjectionRecord(
                        metric_code="fund.etf_premium_discount_bps",
                        unit="bps",
                        base_value=Decimal(f"{prem_disc_bps:.6f}"),
                        point_estimate=prem_q["p50"],
                        quantiles=prem_q,
                        outcome_kind="fund.etf_premium_discount_bps",
                        reason_codes=[],
                    )
                )
            else:
                projections.append(
                    TermMetricProjectionRecord(
                        metric_code="fund.etf_premium_discount_bps",
                        unit="bps",
                        base_value=(
                            Decimal(f"{prem_disc_bps:.6f}") if prem_disc_bps is not None else None
                        ),
                        point_estimate=None,
                        quantiles={},
                        outcome_kind="fund.etf_premium_discount_bps",
                        reason_codes=(
                            ["FUND.SECONDARY_MARKET_DATA_PARTIAL"]
                            if prem_disc_bps is None
                            else ["COMMON.INSUFFICIENT_HISTORY_BARS"]
                        ),
                    )
                )
            return projections

        spec = AssetTermForecastSpec(
            asset_type="fund",
            primary_metric_code="fund.official_adj_nav_return_ratio",
            return_basis="official_adj_nav",
            price_basis="adj_nav_equiv_cny",
            currency=snapshot.identity.currency or "CNY",
            calendar_code=calendar_code,
            base_reference_value=base_adj,
            price_display_reference_value=display_nav,
            calendar_days_per_session_day=365.0 / 244.0,
            neutral_band_kappa=0.12,
            fat_tail_df=7.0,
            lower_bound=-1.0,
            price_benchmark_id=bench_id,
            oof_by_horizon=oof_by_horizon,
        )
        return build_six_horizon_term_forecasts(
            snapshot=snapshot,
            features=features,
            quality=quality,
            spec=spec,
            pit_points=adj_points,
            pre_resolved_maturities=pre_resolved_maturities,
            auxiliary_builder=build_aux,
        )
