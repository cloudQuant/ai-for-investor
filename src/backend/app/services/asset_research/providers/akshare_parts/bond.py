"""AkShare SSE/SZSE convertible bond provider adapter."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.schemas.asset_research import InstrumentIdentity, RawAssetSnapshot
from app.services.asset_research.providers.akshare_parts.common import (
    _BOND_ALLOWED_HOSTS,
    BOND_SOURCE_ID,
    CurveResult,
    QuoteResult,
    Row,
    _as_utc,
    _build_snapshot,
    _calendar_sessions,
    _history_rows,
    _number,
    _parse_date,
    _parse_datetime,
    _research_cost_snapshot,
    _resolve_akshare_module,
    _resolve_now_utc,
    _row_value,
    _text,
)
from app.services.asset_research.providers.base import AssetDataProvider, NetworkPolicy


class AkShareBondProvider(AssetDataProvider):
    """SSE/SZSE convertible bond executable quote, terms, curve and calendar."""

    source_id = BOND_SOURCE_ID
    declared_source_ids = (BOND_SOURCE_ID,)
    network_policy = NetworkPolicy(allowed_hosts=_BOND_ALLOWED_HOSTS)

    async def collect(
        self,
        identity: InstrumentIdentity,
        *,
        cutoff_at: datetime,
    ) -> RawAssetSnapshot:
        if identity.asset_type != "bond":
            raise ValueError("AKSHARE_BOND_PROVIDER_ASSET_MISMATCH")
        ak = _resolve_akshare_module()
        cutoff = _as_utc(cutoff_at)
        symbol = identity.display_symbol
        calendar = await asyncio.to_thread(ak.tool_trade_date_hist_sina)
        spot, profile, daily = await asyncio.gather(
            asyncio.to_thread(ak.bond_zh_hs_cov_spot),
            asyncio.to_thread(ak.bond_cb_profile_sina, symbol=symbol),
            asyncio.to_thread(ak.bond_zh_hs_daily, symbol=symbol),
        )
        quote_row = self._quote_row(spot, symbol)
        quote, quote_observed_at = self._quote(quote_row, cutoff=cutoff)
        profile_values = self._profile_values(profile)
        return await self._snapshot(
            identity=identity,
            cutoff=cutoff,
            quote=quote,
            quote_observed_at=quote_observed_at,
            profile_values=profile_values,
            calendar=calendar,
            daily=daily,
        )

    async def _snapshot(
        self,
        *,
        identity: InstrumentIdentity,
        cutoff: datetime,
        quote: dict[str, Any],
        quote_observed_at: datetime | None,
        profile_values: dict[str, Any],
        calendar: Any,
        daily: Any,
    ) -> RawAssetSnapshot:
        ak = _resolve_akshare_module()
        curve_start = cutoff.date() - timedelta(days=14)
        curve = await asyncio.to_thread(
            ak.bond_china_yield,
            start_date=curve_start.strftime("%Y%m%d"),
            end_date=cutoff.date().strftime("%Y%m%d"),
        )
        history_rows = _history_rows(
            daily,
            cutoff_at=cutoff,
            close_columns=("close", "收盘"),
            volume_columns=("volume", "成交量"),
            timezone_name="Asia/Shanghai",
            close_hour=15,
            close_minute=0,
        )
        effective_quote = dict(quote)
        effective_observed_at = quote_observed_at
        quote_kind = "EXECUTABLE"
        if not effective_quote and history_rows:
            # Historical replay cannot trust today's live spot feed; fall back to
            # the latest finalized historical daily close/valuation <= cutoff.
            latest_bar = history_rows[-1]
            latest_close = _number(latest_bar.get("close"))
            bar_avail = _parse_datetime(latest_bar.get("available_at"))
            if latest_close is not None and bar_avail is not None:
                effective_quote = {
                    "price": latest_close,
                    "official_valuation": latest_close,
                    "volume": _number(latest_bar.get("volume")),
                    "quote_at": bar_avail.isoformat(),
                    "quote_date": latest_bar.get("date"),
                }
                effective_quote = {
                    key: value for key, value in effective_quote.items() if value is not None
                }
                effective_observed_at = bar_avail
                quote_kind = "OFFICIAL_VALUATION"

        curve_rows, benchmark = self._curve(curve, cutoff=cutoff)
        cashflows, coupon_schedule = self._cashflows(profile_values, cutoff=cutoff)
        # Never use bond maturity_date (future) as observation date!
        curve_as_of = _parse_date(benchmark.get("as_of")) if isinstance(benchmark, dict) else None
        domain_observed_at = effective_observed_at
        if domain_observed_at is None and curve_as_of is not None:
            domain_observed_at = datetime.combine(
                curve_as_of, datetime.min.time(), tzinfo=UTC
            ) + timedelta(hours=9)

        official_valuation = effective_quote.get("official_valuation")
        if official_valuation is None and quote_observed_at is not None:
            official_valuation = _number(profile_values.get("全价（元）"))

        bond_fields: dict[str, Any] = {
            "maturity_date": profile_values.get("到期日"),
            "face_value": _number(profile_values.get("债券面值（元）")),
            "issue_date": profile_values.get("起息日期"),
            "coupon_frequency": _number(profile_values.get("年付息次数")),
            "coupon_schedule": coupon_schedule,
            "cashflows": cashflows,
            "curve": curve_rows,
            "benchmark": benchmark,
            "official_valuation": official_valuation,
            "credit_rating": profile_values.get("信用等级"),
            "credit_disclosure_current": True,
            "is_perpetual": False,
            "cost_snapshot": _research_cost_snapshot("bond", 0.0010),
            "evidence_coverage_low": None,
            "peer_data_complete": None,
        }
        bond_calendar_id = getattr(identity.details, "settlement_calendar_id", None) or "SSE_BOND"
        raw_fields: dict[str, Any] = {
            "snapshot": effective_quote,
            "bond": {key: value for key, value in bond_fields.items() if value is not None},
            "calendar": _calendar_sessions(
                calendar,
                cutoff_at=cutoff,
                calendar_id=str(bond_calendar_id),
                close_hour=17,
                close_minute=0,
            ),
        }
        return _build_snapshot(
            identity=identity,
            cutoff_at=cutoff,
            retrieved_at=datetime.now(UTC),
            raw_schema_version="akshare-sse-bond-v1",
            raw_fields=raw_fields,
            history_rows=history_rows,
            source_id=self.source_id,
            capabilities=["price", "official_valuation", "curve", "cashflows"],
            observed_at=domain_observed_at,
            documentation_url="https://akshare.akfamily.xyz/data/bond/bond.html",
            quote_kind=quote_kind,
            timezone_name="Asia/Shanghai",
            close_hour=15,
            close_minute=0,
        )

    @staticmethod
    def _quote_row(spot: Any, symbol: str) -> dict[str, Any] | None:
        if spot is None or spot.empty:
            return None
        normalized = symbol.lower()
        for _, row in spot.iterrows():
            raw = dict(row)
            code = str(_row_value(raw, "symbol", "代码") or "").lower()
            if code == normalized:
                return raw
        return None

    @staticmethod
    def _quote(row: Row | None, *, cutoff: datetime) -> QuoteResult:
        if row is None:
            return {}, None
        now_utc = _as_utc(_resolve_now_utc())
        # Live spot board carries no historical date column; reject it on historical replay.
        if cutoff.date() != now_utc.date():
            return {}, None
        tick_time = _text(_row_value(row, "ticktime", "时间"))
        quote_at = None
        if tick_time:
            try:
                quote_at = datetime.fromisoformat(
                    f"{cutoff.date().isoformat()}T{tick_time}+08:00"
                ).astimezone(UTC)
            except ValueError:
                quote_at = None
        if quote_at is None or quote_at > cutoff:
            return {}, None
        price = _number(_row_value(row, "trade", "最新价"))
        quote = {
            "price": price,
            "bid": _number(_row_value(row, "buy", "买入")),
            "ask": _number(_row_value(row, "sell", "卖出")),
            "volume": _number(_row_value(row, "volume", "成交量")),
            "amount": _number(_row_value(row, "amount", "成交额")),
            "official_valuation": price,
            "quote_at": quote_at.isoformat(),
        }
        return {key: value for key, value in quote.items() if value is not None}, quote_at

    @staticmethod
    def _profile_values(profile: Any) -> dict[str, Any]:
        values: dict[str, Any] = {}
        if profile is None:
            return values
        for _, row in profile.iterrows():
            raw = dict(row)
            values[_text(_row_value(raw, "item", "name"))] = _row_value(raw, "value")
        return values

    @staticmethod
    def _cashflows(
        profile_values: dict[str, Any],
        *,
        cutoff: datetime,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        issue_date = _parse_date(profile_values.get("起息日期"))
        maturity_date = _parse_date(profile_values.get("到期日"))
        face_value = _number(profile_values.get("债券面值（元）"))
        if issue_date is None or maturity_date is None or face_value is None or face_value <= 0:
            return [], []
        payment_dates = _parse_payment_dates(
            profile_values.get("付息日期"), issue_year=issue_date.year, end_year=maturity_date.year
        )
        rates = _parse_coupon_rates(
            profile_values.get("利率说明"), profile_values.get("票面利率（%）")
        )
        coupon_schedule = [
            {"year_index": index + 1, "annual_rate_percent": rate}
            for index, rate in enumerate(rates)
        ]
        cashflows: list[dict[str, Any]] = []
        for _payment_index, payment_date in enumerate(payment_dates, start=1):
            if payment_date <= cutoff.date():
                continue
            year_index = max(1, payment_date.year - issue_date.year)
            rate = (
                rates[year_index - 1] if year_index <= len(rates) else (rates[-1] if rates else 0.0)
            )
            coupon_amount = face_value * rate / 100.0
            is_maturity = payment_date == maturity_date
            cashflows.append(
                {
                    "payment_date": payment_date.isoformat(),
                    "amount": face_value + coupon_amount if is_maturity else coupon_amount,
                    "currency": "CNY",
                    "coupon_year_index": year_index,
                    "is_maturity_redemption": is_maturity,
                }
            )
        return cashflows, coupon_schedule

    @staticmethod
    def _curve(frame: Any, *, cutoff: datetime) -> CurveResult:
        if frame is None or frame.empty:
            return [], None
        rows: list[dict[str, Any]] = []
        latest_date: date | None = None
        latest_ten_years: float | None = None
        for _, row in frame.iterrows():
            raw = dict(row)
            curve_name = _text(_row_value(raw, "曲线名称", "name"))
            if "国债" not in curve_name:
                continue
            row_date = _parse_date(_row_value(raw, "日期", "date"))
            if row_date is None or row_date > cutoff.date():
                continue
            for tenor in ("3月", "6月", "1年", "3年", "5年", "7年", "10年", "30年"):
                value = _number(raw.get(tenor))
                if value is None:
                    continue
                rows.append(
                    {
                        "curve_name": curve_name,
                        "date": row_date.isoformat(),
                        "tenor": tenor,
                        "yield_rate_percent": value,
                    }
                )
            if latest_date is None or row_date > latest_date:
                latest_date = row_date
                latest_ten_years = _number(raw.get("10年"))
        benchmark = None
        if latest_date is not None and latest_ten_years is not None:
            benchmark = {
                "benchmark_id": "CN_TREASURY_10Y",
                "name": "中债国债收益率曲线",
                "tenor_years": 10,
                "yield_rate_percent": latest_ten_years,
                "as_of": latest_date.isoformat(),
            }
        return rows, benchmark


def _parse_payment_dates(value: object, *, issue_year: int, end_year: int) -> list[date]:
    if value is None:
        return []
    text = str(value).strip()
    if not text or text in {"--", "-"}:
        return []
    payment_dates: list[date] = []
    for part in text.replace("；", ",").replace(";", ",").split(","):
        month_day = part.strip()
        if not month_day:
            continue
        try:
            month, day = (int(item) for item in month_day.split("-"))
        except ValueError:
            continue
        for year in range(issue_year + 1, end_year + 1):
            try:
                payment_dates.append(date(year, month, day))
            except ValueError:
                continue
    return sorted(set(payment_dates))


def _parse_coupon_rates(rate_description: object, simple_rate: object) -> list[float]:
    if rate_description is None:
        return []
    text = str(rate_description).strip()
    if not text or text in {"--", "-"}:
        simple = _number(simple_rate)
        return [simple] if simple is not None else []

    rates: list[float] = []
    for match in re.finditer(r"第[0-9一二三四五六七八九十\d]+年\s*([0-9]+(?:\.[0-9]+)?)%", text):
        value = _number(match.group(1))
        if value is not None:
            rates.append(value)
    return rates
