"""AkShare fund ETF and FX spot/reference-rate provider adapters."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from app.schemas.asset_research import InstrumentIdentity, RawAssetSnapshot
from app.services.asset_research.providers.akshare_parts.common import (
    _FUND_ALLOWED_HOSTS,
    _FX_ALLOWED_HOSTS,
    FUND_SOURCE_ID,
    FX_SOURCE_ID,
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
from app.services.asset_research.providers.akshare_parts.pit_vintage import daily_bar_available_at
from app.services.asset_research.providers.base import AssetDataProvider, NetworkPolicy


class AkShareFundProvider(AssetDataProvider):
    """Public fund ETF quote, official NAV, benchmark and info via EastMoney."""

    source_id = FUND_SOURCE_ID
    declared_source_ids = (FUND_SOURCE_ID,)
    network_policy = NetworkPolicy(allowed_hosts=_FUND_ALLOWED_HOSTS)

    async def collect(
        self,
        identity: InstrumentIdentity,
        *,
        cutoff_at: datetime,
    ) -> RawAssetSnapshot:
        if identity.asset_type != "fund":
            raise ValueError("AKSHARE_FUND_PROVIDER_ASSET_MISMATCH")
        ak = _resolve_akshare_module()
        cutoff = _as_utc(cutoff_at)
        symbol = identity.display_symbol

        info_values: dict[str, Any] = {}
        try:
            info_raw = await asyncio.to_thread(ak.fund_etf_fund_info_em, fund=symbol)
            info_values = self._parse_info(info_raw) if info_raw is not None else {}
        except Exception:
            info_values = {}

        quote_row: dict[str, Any] | None = None
        try:
            spot = await asyncio.to_thread(ak.fund_etf_spot_em)
            quote_row = self._quote_row(spot, symbol)
            quote, quote_observed_at = self._quote(quote_row, cutoff=cutoff)
        except Exception:
            quote, quote_observed_at = {}, None

        raw_fund_type = _text(info_values.get("基金类型")).upper()
        is_qdii = "QDII" in raw_fund_type
        nav_lag_hours = 30 if is_qdii else 6

        history_rows: list[dict[str, Any]] = []
        if hasattr(ak, "fund_open_fund_info_em"):
            try:
                nav_hist = await asyncio.to_thread(
                    ak.fund_open_fund_info_em,
                    symbol=symbol,
                    indicator="单位净值走势",
                )
                history_rows = self._nav_history_rows(
                    nav_hist,
                    cutoff_at=cutoff,
                    publication_lag_hours=nav_lag_hours,
                )
            except Exception:
                history_rows = []
        if not history_rows and hasattr(ak, "fund_etf_hist_em"):
            try:
                hist = await asyncio.to_thread(ak.fund_etf_hist_em, symbol=symbol)
                history_rows = _history_rows(
                    hist,
                    cutoff_at=cutoff,
                    close_columns=("复权单位净值", "单位净值", "收盘", "close"),
                    volume_columns=("成交量", "volume"),
                    timezone_name="Asia/Shanghai",
                    close_hour=15,
                    close_minute=0,
                )
            except Exception:
                history_rows = []

        nav_date = _parse_date(info_values.get("净值日期"))
        nav_avail = (
            daily_bar_available_at(
                nav_date,
                timezone_name="Asia/Shanghai",
                close_hour=15,
                close_minute=0,
                publication_lag=timedelta(hours=nav_lag_hours),
            )
            if nav_date is not None
            else None
        )
        if nav_avail is not None and nav_avail > cutoff:
            # Official NAV for nav_date was not yet published at cutoff!
            official_nav = (
                _number(history_rows[-1].get("nav")) if history_rows else quote.get("nav")
            )
            official_adj_nav = (
                _number(history_rows[-1].get("official_adj_nav")) if history_rows else official_nav
            )
            nav_date = None
            nav_avail = None
        else:
            official_nav = _number(info_values.get("单位净值")) or quote.get("nav")
            official_adj_nav = (
                _number(info_values.get("复权单位净值"))
                or (_number(history_rows[-1].get("official_adj_nav")) if history_rows else None)
                or official_nav
            )

        mgmt_fee = _number(info_values.get("管理费率"))
        cust_fee = _number(info_values.get("托管费率"))
        fee_schedule = _text(info_values.get("费率结构")) or (
            f"management={mgmt_fee},custodian={cust_fee}"
            if (mgmt_fee is not None or cust_fee is not None)
            else None
        )
        holdings_as_of_date = _parse_date(info_values.get("持仓截止日")) or nav_date
        normalized_fund_type = (
            "ETF"
            if ("ETF" in raw_fund_type or bool(quote))
            else ("LOF" if "LOF" in raw_fund_type else ("OPEN_END" if raw_fund_type else None))
        )
        mkt_price = _number(quote.get("price"))
        prem_disc_bps = (
            float((mkt_price / official_nav - 1.0) * 10000.0)
            if (mkt_price is not None and official_nav is not None and official_nav > 0)
            else (
                float(_number(info_values.get("折溢价率")) * 100.0)  # type: ignore[operator]
                if _number(info_values.get("折溢价率")) is not None
                else None
            )
        )

        fund_fields: dict[str, Any] = {
            "fund_code": symbol,
            "fund_name": info_values.get("基金简称") or identity.name,
            "fund_type": normalized_fund_type,
            "is_qdii": is_qdii,
            "official_nav": official_nav,
            "official_adj_nav": official_adj_nav,
            "nav": official_nav,
            "acc_nav": _number(info_values.get("累计净值")) or quote.get("acc_nav"),
            "nav_date": nav_date,
            "management_fee": mgmt_fee,
            "custodian_fee": cust_fee,
            "fee_schedule": fee_schedule,
            "holdings_as_of": (
                holdings_as_of_date.isoformat() if holdings_as_of_date is not None else None
            ),
            "benchmark": info_values.get("业绩比较基准")
            or getattr(identity.details, "official_benchmark_id", None),
            "tracking_error": _number(info_values.get("跟踪误差")),
            "discount_premium": (
                _number(info_values.get("折溢价率"))
                if info_values.get("折溢价率") is not None
                else None
            ),
            "etf_premium_discount_bps": prem_disc_bps,
            "aum": _number(info_values.get("基金规模")),
            "listed": bool(quote),
            "cost_snapshot": _research_cost_snapshot("fund", 0.0008),
        }
        nav_calendar_id = getattr(identity.details, "nav_calendar_id", None) or "FUND_DEFAULT"
        calendar = await asyncio.to_thread(ak.tool_trade_date_hist_sina)
        raw_fields: dict[str, Any] = {
            "snapshot": quote,
            "fund": {key: value for key, value in fund_fields.items() if value is not None},
            "calendar": _calendar_sessions(
                calendar,
                cutoff_at=cutoff,
                calendar_id=str(nav_calendar_id),
            ),
        }
        latest_hist_avail = (
            _parse_datetime(history_rows[-1].get("available_at")) if history_rows else None
        )
        observed_at = quote_observed_at or nav_avail or latest_hist_avail
        return _build_snapshot(
            identity=identity,
            cutoff_at=cutoff,
            retrieved_at=datetime.now(UTC),
            raw_schema_version="akshare-em-fund-v1",
            raw_fields=raw_fields,
            history_rows=history_rows,
            source_id=self.source_id,
            capabilities=["official_nav", "benchmark", "price", "etf_quote"],
            observed_at=observed_at,
            documentation_url="https://akshare.akfamily.xyz/data/fund/fund_public.html",
            timezone_name="Asia/Shanghai",
            close_hour=15,
            close_minute=0,
        )

    @staticmethod
    def _nav_history_rows(
        frame: Any,
        *,
        cutoff_at: datetime,
        publication_lag_hours: int,
    ) -> list[dict[str, Any]]:
        if frame is None or getattr(frame, "empty", False):
            return []
        rows: list[dict[str, Any]] = []
        cum_factor = 1.0
        prev_nav: float | None = None
        for _, raw_item in frame.iterrows():
            raw = dict(raw_item)
            nav_d = _parse_date(_row_value(raw, "净值日期", "date", "日期"))
            unit_nav = _number(_row_value(raw, "单位净值", "nav", "close"))
            if nav_d is None or unit_nav is None or unit_nav <= 0:
                continue
            avail_utc = daily_bar_available_at(
                nav_d,
                timezone_name="Asia/Shanghai",
                close_hour=15,
                close_minute=0,
                publication_lag=timedelta(hours=max(0, publication_lag_hours)),
            )
            if avail_utc > cutoff_at:
                continue
            close_utc = daily_bar_available_at(
                nav_d,
                timezone_name="Asia/Shanghai",
                close_hour=15,
                close_minute=0,
            )
            div_cash = _number(_row_value(raw, "每份分红", "distribution", "cash_dividend")) or 0.0
            daily_pct = _number(_row_value(raw, "日增长率", "daily_return_pct"))
            explicit_adj = _number(_row_value(raw, "复权单位净值", "official_adj_nav"))
            if explicit_adj is not None and explicit_adj > 0:
                adj_nav = explicit_adj
            else:
                if div_cash > 0:
                    cum_factor *= (unit_nav + div_cash) / unit_nav
                elif (
                    prev_nav is not None
                    and prev_nav > 0
                    and daily_pct is not None
                    and abs((unit_nav / prev_nav - 1.0) - (daily_pct / 100.0)) > 1e-3
                ):
                    expected_total = prev_nav * (1.0 + daily_pct / 100.0)
                    if expected_total > 0:
                        cum_factor *= expected_total / unit_nav
                adj_nav = unit_nav * cum_factor
            prev_nav = unit_nav
            rows.append(
                {
                    "date": nav_d.isoformat(),
                    "close_at": close_utc.isoformat(),
                    "available_at": avail_utc.isoformat(),
                    "vintage_available_at": avail_utc.isoformat(),
                    "nav": float(unit_nav),
                    "official_adj_nav": float(adj_nav),
                    "close": float(adj_nav),
                }
            )
        return rows

    @staticmethod
    def _parse_info(frame: Any) -> dict[str, Any]:
        values: dict[str, Any] = {}
        if frame is None:
            return values
        for _, row in frame.iterrows():
            raw = dict(row)
            key = _text(_row_value(raw, "item", "字段"))
            if key:
                values[key] = _row_value(raw, "value", "值")
        return values

    @staticmethod
    def _quote_row(spot: Any, symbol: str) -> dict[str, Any] | None:
        if spot is None or spot.empty:
            return None
        normalized = symbol.lower()
        for _, row in spot.iterrows():
            raw = dict(row)
            code = str(_row_value(raw, "代码", "symbol") or "").lower()
            if code == normalized:
                return raw
        return None

    @staticmethod
    def _quote(row: Row | None, *, cutoff: datetime) -> QuoteResult:
        if row is None:
            return {}, None
        trade_date = _parse_date(_row_value(row, "日期", "date"))
        if trade_date is None:
            return {}, None
        bar_avail = daily_bar_available_at(
            trade_date,
            timezone_name="Asia/Shanghai",
            close_hour=15,
            close_minute=0,
        )
        if bar_avail > cutoff:
            return {}, None
        quote = {
            "price": _number(_row_value(row, "最新价", "current_price")),
            "bid": _number(_row_value(row, "买一", "bid")),
            "ask": _number(_row_value(row, "卖一", "ask")),
            "nav": _number(_row_value(row, "单位净值", "nav")),
            "acc_nav": _number(_row_value(row, "累计净值", "acc_nav")),
            "volume": _number(_row_value(row, "成交量", "volume")),
            "amount": _number(_row_value(row, "成交额", "amount")),
            "change_pct": _number(_row_value(row, "涨跌幅", "change")),
            "quote_date": trade_date.isoformat(),
            "quote_at": bar_avail.isoformat(),
        }
        return {key: value for key, value in quote.items() if value is not None}, bar_avail


class AkShareFxProvider(AssetDataProvider):
    """FX spot rates and BOC reference rates via EastMoney / BOC."""

    source_id = FX_SOURCE_ID
    declared_source_ids = (FX_SOURCE_ID,)
    network_policy = NetworkPolicy(allowed_hosts=_FX_ALLOWED_HOSTS)

    async def collect(
        self,
        identity: InstrumentIdentity,
        *,
        cutoff_at: datetime,
    ) -> RawAssetSnapshot:
        if identity.asset_type != "fx":
            raise ValueError("AKSHARE_FX_PROVIDER_ASSET_MISMATCH")
        ak = _resolve_akshare_module()
        cutoff = _as_utc(cutoff_at)
        symbol = identity.display_symbol

        quote_row: dict[str, Any] | None = None
        quote: dict[str, Any] = {}
        quote_observed_at: datetime | None = None
        try:
            spot = await asyncio.to_thread(ak.forex_spot_em)
            quote_row = self._quote_row(spot, symbol)
            quote, quote_observed_at = self._quote(quote_row, cutoff=cutoff)
        except Exception:
            quote_row = None
            quote, quote_observed_at = {}, None

        boc_row: dict[str, Any] | None = None
        try:
            boc = await asyncio.to_thread(ak.currency_boc_sina)
            boc_row = self._boc_row(boc, symbol[-3:]) if boc is not None else None
        except Exception:
            boc_row = None

        try:
            hist = await asyncio.to_thread(ak.forex_hist_em, symbol=symbol)
            history_rows = _history_rows(
                hist,
                cutoff_at=cutoff,
                close_columns=("最新价", "close"),
                volume_columns=(),
                timezone_name="America/New_York",
                close_hour=17,
                close_minute=0,
            )
        except Exception:
            history_rows = []

        quote_kind = "EXECUTABLE"
        if not quote and history_rows:
            latest_bar = history_rows[-1]
            latest_close = _number(latest_bar.get("close"))
            bar_avail = _parse_datetime(latest_bar.get("available_at"))
            if latest_close is not None and bar_avail is not None:
                quote = {
                    "price": latest_close,
                    "open": _number(latest_bar.get("open")),
                    "high": _number(latest_bar.get("high")),
                    "low": _number(latest_bar.get("low")),
                    "quote_date": latest_bar.get("date"),
                    "quote_at": bar_avail.isoformat(),
                }
                quote = {key: value for key, value in quote.items() if value is not None}
                quote_observed_at = bar_avail
                quote_kind = "REFERENCE"

        boc_date = (
            _parse_date(_row_value(boc_row, "发布日期", "date")) if boc_row is not None else None
        )
        if boc_date is not None and boc_date > cutoff.date():
            boc_row = None
            boc_date = None

        price_convention = getattr(identity.details, "price_convention", None)
        if not price_convention and len(symbol) >= 6:
            clean = symbol.replace("/", "").replace("-", "").upper()
            if len(clean) == 6:
                price_convention = f"{clean[:3]}_PER_{clean[3:]}"

        fx_fields: dict[str, Any] = {
            "pair": symbol,
            "quote_direction": "DIRECT",
            "price_convention": price_convention,
            "completed_bar": bool(quote_observed_at is not None and quote_observed_at <= cutoff),
            "bid": quote.get("bid"),
            "ask": quote.get("ask"),
            "boc_reference_rate": (
                _number(_row_value(boc_row, "中行折算价", "rate")) if boc_row is not None else None
            ),
            "boc_rate_date": boc_date,
            "cost_snapshot": _research_cost_snapshot("fx", 0.0003),
        }
        fx_calendar_id = getattr(identity.details, "calendar_id", None) or "FX"
        raw_fields: dict[str, Any] = {
            "snapshot": quote,
            "fx": {key: value for key, value in fx_fields.items() if value is not None},
            "calendar": self._fx_weekday_sessions(
                cutoff_at=cutoff, calendar_id=str(fx_calendar_id)
            ),
        }
        return _build_snapshot(
            identity=identity,
            cutoff_at=cutoff,
            retrieved_at=datetime.now(UTC),
            raw_schema_version="akshare-em-boc-fx-v1",
            raw_fields=raw_fields,
            history_rows=history_rows,
            source_id=self.source_id,
            capabilities=[
                "price",
                "calendar",
                "price_convention",
                "spot",
                "reference_rate",
                "history",
            ],
            observed_at=quote_observed_at,
            documentation_url="https://akshare.akfamily.xyz/data/fx/fx.html",
            quote_kind=quote_kind,
            timezone_name="America/New_York",
            close_hour=17,
            close_minute=0,
        )

    @staticmethod
    def _fx_weekday_sessions(*, cutoff_at: datetime, calendar_id: str = "FX") -> dict[str, Any]:
        sessions: list[dict[str, str]] = []
        cursor = cutoff_at.date()
        last_close_utc: datetime | None = None
        while len(sessions) < 30:
            cursor += timedelta(days=1)
            if cursor.weekday() >= 5:
                continue
            open_utc = daily_bar_available_at(
                cursor - timedelta(days=1),
                timezone_name="America/New_York",
                close_hour=17,
                close_minute=0,
            )
            close_utc = daily_bar_available_at(
                cursor,
                timezone_name="America/New_York",
                close_hour=17,
                close_minute=0,
            )
            last_close_utc = close_utc
            sessions.append(
                {
                    "date": cursor.isoformat(),
                    "trading_date": cursor.isoformat(),
                    "event_start": open_utc.isoformat(),
                    "close_at": close_utc.isoformat(),
                }
            )
        return {
            "calendar_id": calendar_id,
            "timezone": "America/New_York",
            "sessions": sessions,
            **(
                {"official_coverage_end_at": last_close_utc.isoformat()}
                if last_close_utc is not None
                else {}
            ),
        }

    @staticmethod
    def _quote_row(spot: Any, symbol: str) -> dict[str, Any] | None:
        if spot is None or spot.empty:
            return None
        normalized = symbol.upper().replace("/", "")
        for _, row in spot.iterrows():
            raw = dict(row)
            code = str(_row_value(raw, "代码", "symbol") or "").upper().replace("/", "")
            if code == normalized:
                return raw
        return None

    @staticmethod
    def _quote(row: Row | None, *, cutoff: datetime) -> QuoteResult:
        if row is None:
            return {}, None
        price = _number(_row_value(row, "最新价", "price"))
        if price is None:
            return {}, None
        explicit_ts = _parse_datetime(
            _row_value(row, "quote_at", "更新时间", "时间", "update_time", "date")
        )
        now_utc = _as_utc(_resolve_now_utc())
        if explicit_ts is not None:
            observed_at = _as_utc(explicit_ts)
        elif cutoff.date() == now_utc.date() and now_utc <= cutoff:
            observed_at = now_utc
        else:
            # Never fabricate observed_at = cutoff on historical replay!
            return {}, None
        if observed_at > cutoff:
            return {}, None
        quote = {
            "price": price,
            "bid": _number(_row_value(row, "买入价", "bid")),
            "ask": _number(_row_value(row, "卖出价", "ask")),
            "open": _number(_row_value(row, "今开", "open")),
            "high": _number(_row_value(row, "最高", "high")),
            "low": _number(_row_value(row, "最低", "low")),
            "previous_close": _number(_row_value(row, "昨收", "previous_close")),
            "change_pct": _number(_row_value(row, "涨跌幅", "change_pct")),
            "quote_at": observed_at.isoformat(),
        }
        return {key: value for key, value in quote.items() if value is not None}, observed_at

    @staticmethod
    def _boc_row(boc: Any, currency: str) -> dict[str, Any] | None:
        if boc is None or boc.empty:
            return None
        normalized = currency.upper()
        for _, row in boc.iterrows():
            raw = dict(row)
            code = str(_row_value(raw, "货币名称", "currency") or "").upper()
            if normalized in code:
                return raw
        return None
