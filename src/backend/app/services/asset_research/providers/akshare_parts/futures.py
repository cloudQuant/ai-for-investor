"""AkShare CFFEX futures provider adapter."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from typing import Any

from app.schemas.asset_research import InstrumentIdentity, RawAssetSnapshot
from app.services.asset_research.providers.akshare_parts.common import (
    _FUTURES_ALLOWED_HOSTS,
    _MIDNIGHT,
    FUTURES_SOURCE_ID,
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
    _row_value,
    _text,
)
from app.services.asset_research.providers.base import AssetDataProvider, NetworkPolicy


class AkShareFuturesProvider(AssetDataProvider):
    """CFFEX futures price, executable quote, rules and source calendar."""

    source_id = FUTURES_SOURCE_ID
    declared_source_ids = (FUTURES_SOURCE_ID,)
    network_policy = NetworkPolicy(allowed_hosts=_FUTURES_ALLOWED_HOSTS)

    _PRODUCT_NAMES = {
        "IF": "沪深300指数期货",
        "IH": "上证50指数期货",
        "IC": "中证500指数期货",
        "IM": "中证1000指数期货",
        "TS": "2年期国债期货",
        "TF": "5年期国债期货",
        "T": "10年期国债期货",
        "TL": "30年期国债期货",
    }

    @classmethod
    def _product_name(cls, identity: InstrumentIdentity) -> str:
        product_code = str(getattr(identity.details, "product_code", "") or "").upper()
        return cls._PRODUCT_NAMES.get(product_code) or str(identity.name).replace(
            str(getattr(identity.details, "contract_month", "") or ""), ""
        )

    async def collect(
        self,
        identity: InstrumentIdentity,
        *,
        cutoff_at: datetime,
    ) -> RawAssetSnapshot:
        if identity.asset_type != "futures":
            raise ValueError("AKSHARE_FUTURES_PROVIDER_ASSET_MISMATCH")
        ak = _resolve_akshare_module()
        cutoff = _as_utc(cutoff_at)
        symbol = identity.display_symbol
        calendar = await asyncio.to_thread(ak.tool_trade_date_hist_sina)
        latest_trade_date = self._latest_trade_date(calendar, cutoff)
        if latest_trade_date is None:
            raise ValueError("COMMON.CALENDAR_UNAVAILABLE")
        query_date = latest_trade_date.strftime("%Y%m%d")
        daily, realtime, rules, contracts = await asyncio.gather(
            asyncio.to_thread(ak.futures_zh_daily_sina, symbol=symbol),
            asyncio.to_thread(ak.futures_zh_realtime, symbol=self._product_name(identity)),
            asyncio.to_thread(ak.futures_rule, date=query_date),
            asyncio.to_thread(ak.futures_contract_info_cffex, date=query_date),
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
        quote_row = self._quote_row(realtime, symbol)
        quote, quote_observed_at = self._quote(quote_row, cutoff=cutoff)
        latest_hist_avail = (
            _parse_datetime(history_rows[-1].get("available_at")) if history_rows else None
        )
        observed_at = quote_observed_at or latest_hist_avail
        contract_row = self._contract_row(contracts, symbol)
        rule_row = self._rule_row(rules, identity)
        raw_fields: dict[str, Any] = {
            "snapshot": quote,
            "futures": self._futures_facts(identity, contract_row, rule_row),
            "calendar": _calendar_sessions(calendar, cutoff_at=cutoff, calendar_id="CFFEX"),
        }
        return _build_snapshot(
            identity=identity,
            cutoff_at=cutoff,
            retrieved_at=datetime.now(UTC),
            raw_schema_version="akshare-cffex-futures-v1",
            raw_fields=raw_fields,
            history_rows=history_rows,
            source_id=self.source_id,
            capabilities=["price", "contract_calendar"],
            observed_at=observed_at,
            documentation_url="https://akshare.akfamily.xyz/data/futures/futures.html",
            timezone_name="Asia/Shanghai",
            close_hour=15,
            close_minute=0,
        )

    @staticmethod
    def _latest_trade_date(frame: Any, cutoff: datetime) -> date | None:
        candidates: list[date] = []
        if frame is None:
            return None
        for _, row in frame.iterrows():
            raw = dict(row)
            parsed = _parse_date(_row_value(raw, "trade_date", "日期"))
            if parsed is not None and parsed <= cutoff.date():
                candidates.append(parsed)
        return max(candidates) if candidates else None

    @staticmethod
    def _quote_row(realtime: Any, symbol: str) -> dict[str, Any] | None:
        if realtime is None or realtime.empty:
            return None
        for _, row in realtime.iterrows():
            raw = dict(row)
            if str(_row_value(raw, "symbol", "合约代码") or "").upper() == symbol.upper():
                return raw
        return None

    @staticmethod
    def _quote(row: Row | None, *, cutoff: datetime) -> QuoteResult:
        if row is None:
            return {}, None
        trade_date = _parse_date(_row_value(row, "tradedate", "日期"))
        if trade_date is None or trade_date > cutoff.date():
            return {}, None
        tick_time = _text(_row_value(row, "ticktime", "时间"))
        quote_at: datetime | None = None
        if tick_time:
            try:
                quote_at = datetime.fromisoformat(
                    f"{trade_date.isoformat()}T{tick_time}+08:00"
                ).astimezone(UTC)
            except ValueError:
                quote_at = datetime.combine(trade_date, _MIDNIGHT, tzinfo=UTC)
        else:
            quote_at = datetime.combine(trade_date, datetime.min.time(), tzinfo=UTC)
        if quote_at > cutoff:
            return {}, None
        quote = {
            "price": _number(_row_value(row, "trade", "current_price")),
            "bid": _number(_row_value(row, "bidprice1", "bid")),
            "ask": _number(_row_value(row, "askprice1", "ask")),
            "bid_volume": _number(_row_value(row, "bidvol1", "bid_volume")),
            "ask_volume": _number(_row_value(row, "askvol1", "ask_volume")),
            "open": _number(_row_value(row, "open")),
            "high": _number(_row_value(row, "high")),
            "low": _number(_row_value(row, "low")),
            "settlement": _number(_row_value(row, "settlement", "presettlement")),
            "quote_date": trade_date.isoformat(),
            "quote_at": quote_at.isoformat(),
            "volume": _number(_row_value(row, "volume")),
            "position": _number(_row_value(row, "position", "hold")),
        }
        return {key: value for key, value in quote.items() if value is not None}, quote_at

    @staticmethod
    def _contract_row(contracts: Any, symbol: str) -> dict[str, Any] | None:
        if contracts is None or contracts.empty:
            return None
        for _, row in contracts.iterrows():
            raw = dict(row)
            if str(_row_value(raw, "合约代码", "symbol") or "").upper() == symbol.upper():
                return raw
        return None

    @staticmethod
    def _rule_row(rules: Any, identity: InstrumentIdentity) -> dict[str, Any] | None:
        details = identity.details
        product_code = str(getattr(details, "product_code", "") or "").upper()
        if rules is None or rules.empty:
            return None
        for _, row in rules.iterrows():
            raw = dict(row)
            if str(_row_value(raw, "代码", "品种代码") or "").upper() == product_code:
                return raw
        return None

    @staticmethod
    def _futures_facts(
        identity: InstrumentIdentity,
        contract_row: dict[str, Any] | None,
        rule_row: dict[str, Any] | None,
    ) -> dict[str, Any]:
        details = identity.details
        product_code = str(getattr(details, "product_code", "") or "").upper()
        facts: dict[str, Any] = {
            "contract_code": identity.display_symbol,
            "contract_calendar": getattr(details, "trading_calendar_id", None) or "CFFEX",
            "contract_terms": f"{identity.display_symbol}:CFFEX",
            "product_code": product_code,
            "contract_month": getattr(details, "contract_month", None),
            "expiry_date": _parse_date(
                _row_value(contract_row or {}, "最后交易日", "last_trade_date")
            ),
            "listing_date": _parse_date(_row_value(contract_row or {}, "上市日", "listing_date")),
            "position_limit": _number(_row_value(contract_row or {}, "持仓限额", "position_limit")),
            "contract_multiplier": _number(
                _row_value(rule_row or {}, "合约乘数", "contract_multiplier")
            ),
            "tick_size": _number(_row_value(rule_row or {}, "最小变动价位", "tick_size")),
            "margin_ratio": _number(_row_value(rule_row or {}, "交易保证金比例", "margin_ratio")),
            "price_limit": _number(_row_value(rule_row or {}, "涨跌停板幅度", "price_limit")),
            "market_context_current": True,
            "broker_margin_available": bool(rule_row),
            "cost_snapshot": _research_cost_snapshot("futures", 0.0005),
            "term_structure_complete": None,
            "basis_alignment_complete": None,
            "fundamental_coverage_complete": None,
        }
        return {key: value for key, value in facts.items() if value is not None}
