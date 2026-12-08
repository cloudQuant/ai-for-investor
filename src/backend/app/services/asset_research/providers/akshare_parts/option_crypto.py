"""AkShare option, crypto, and composite provider adapters."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from app.schemas.asset_research import InstrumentIdentity, RawAssetSnapshot
from app.services.asset_research.providers.akshare_parts.bond import AkShareBondProvider
from app.services.asset_research.providers.akshare_parts.common import (
    _BOND_ALLOWED_HOSTS,
    _CRYPTO_ALLOWED_HOSTS,
    _FUND_ALLOWED_HOSTS,
    _FUTURES_ALLOWED_HOSTS,
    _FX_ALLOWED_HOSTS,
    _OPTION_ALLOWED_HOSTS,
    BOND_SOURCE_ID,
    CRYPTO_SOURCE_ID,
    FUND_SOURCE_ID,
    FUTURES_SOURCE_ID,
    FX_SOURCE_ID,
    OPTION_SOURCE_ID,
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
from app.services.asset_research.providers.akshare_parts.fund_fx import (
    AkShareFundProvider,
    AkShareFxProvider,
)
from app.services.asset_research.providers.akshare_parts.futures import AkShareFuturesProvider
from app.services.asset_research.providers.base import AssetDataProvider, NetworkPolicy

_USD_STABLECOINS = frozenset({"USDT", "USDC", "DAI", "FDUSD", "PYUSD", "TUSD", "USDP"})


class AkShareOptionProvider(AssetDataProvider):
    """SSE ETF option listings and spot quotes via Sina."""

    source_id = OPTION_SOURCE_ID
    declared_source_ids = (OPTION_SOURCE_ID,)
    network_policy = NetworkPolicy(allowed_hosts=_OPTION_ALLOWED_HOSTS)

    async def collect(
        self,
        identity: InstrumentIdentity,
        *,
        cutoff_at: datetime,
    ) -> RawAssetSnapshot:
        if identity.asset_type != "option":
            raise ValueError("AKSHARE_OPTION_PROVIDER_ASSET_MISMATCH")
        ak = _resolve_akshare_module()
        cutoff = _as_utc(cutoff_at)
        symbol = identity.display_symbol

        try:
            spot_price = await asyncio.to_thread(ak.option_sina_sse_spot_price, symbol=symbol)
            quote, quote_observed_at = self._option_quote(spot_price, symbol=symbol, cutoff=cutoff)
        except Exception:
            quote, quote_observed_at = {}, None

        contract_row: dict[str, Any] | None = None
        chain_rows: list[dict[str, Any]] = []
        try:
            listing = await asyncio.to_thread(ak.option_sina_sse_list, symbol=symbol[:6])
            contract_row = self._contract_row(listing, symbol)
            chain_rows = self._chain_rows(listing, cutoff=cutoff)
        except Exception:
            contract_row = None
            chain_rows = []

        history_rows: list[dict[str, Any]] = []
        if hasattr(ak, "option_sina_sse_daily"):
            try:
                hist = await asyncio.to_thread(ak.option_sina_sse_daily, symbol=symbol)
                history_rows = _history_rows(
                    hist,
                    cutoff_at=cutoff,
                    close_columns=("close", "收盘", "settlement", "结算价"),
                    volume_columns=("volume", "成交量"),
                    timezone_name="Asia/Shanghai",
                    close_hour=15,
                    close_minute=0,
                )
            except Exception:
                history_rows = []

        details = identity.details
        detail_strike = getattr(details, "strike", getattr(details, "strike_price", None))
        detail_expiry = getattr(details, "expiry_at", getattr(details, "expiry_date", None))
        detail_last_trade = getattr(details, "last_trade_at", None)
        detail_right = getattr(details, "option_right", None)
        detail_tick = getattr(details, "tick_size", None)
        resolved_mult = _number(
            _row_value(contract_row, "multiplier", "合约乘数", "合约单位")
            if contract_row is not None
            else getattr(details, "contract_multiplier", None)
        ) or _number(getattr(details, "contract_multiplier", None))

        option_fields: dict[str, Any] = {
            "contract_code": symbol,
            "contract_terms": f"{symbol}:{identity.venue or 'SSE'}",
            "underlying": (
                getattr(details, "underlying_instrument_id", None)
                or (symbol[:6] if len(symbol) >= 8 else None)
            ),
            "option_type": (
                str(detail_right).upper()
                if detail_right in {"CALL", "PUT"}
                else ("CALL" if "C" in symbol[-5:].upper() else "PUT")
            ),
            "strike": _number(
                _row_value(contract_row, "strike", "行权价")
                if contract_row is not None
                else detail_strike
            )
            or _number(detail_strike),
            "expiry_date": _parse_date(
                _row_value(contract_row, "expiry_date", "到期日")
                if contract_row is not None
                else detail_expiry
            )
            or _parse_date(detail_expiry),
            "last_trade_date": _parse_date(
                _row_value(contract_row, "last_trade_date", "最后交易日")
                if contract_row is not None
                else detail_last_trade
            )
            or _parse_date(detail_last_trade),
            "multiplier": resolved_mult,
            "tick_size": _number(
                _row_value(contract_row, "tick_size", "最小变动价位")
                if contract_row is not None
                else detail_tick
            )
            or _number(detail_tick),
            "implied_volatility": quote.get("implied_vol"),
            "chain": chain_rows if chain_rows else None,
            "cost_snapshot": {
                "cost_model_version": "akshare-option-assumption-v1",
                "cost_source": "RESEARCH_ASSUMPTION",
                "commission_rate": 0.002,
                "exchange_fee_rate": 0.001,
                "entry_slippage_rate": 0.002,
                "exit_slippage_rate": 0.002,
                "funding_cost_rate": 0.0,
                "exercise_settlement_cost_rate": 0.001,
                "other_cost_rate": 0.0,
                **(
                    {"reference_premium": float(quote["ask"])}
                    if _number(quote.get("ask")) is not None and float(quote["ask"]) > 0
                    else {}
                ),
                **(
                    {"contract_multiplier": float(resolved_mult)}
                    if resolved_mult is not None and resolved_mult > 0
                    else {}
                ),
            },
        }
        option_cal_frame: Any = None
        if hasattr(ak, "tool_trade_date_hist_sina"):
            try:
                option_cal_frame = await asyncio.to_thread(ak.tool_trade_date_hist_sina)
            except Exception:
                option_cal_frame = None
        option_cal_id = getattr(details, "trading_calendar_id", None) or "SSE"
        raw_fields: dict[str, Any] = {
            "snapshot": quote,
            "option": {key: value for key, value in option_fields.items() if value is not None},
            "calendar": _calendar_sessions(
                option_cal_frame,
                cutoff_at=cutoff,
                calendar_id=str(option_cal_id),
            ),
        }
        return _build_snapshot(
            identity=identity,
            cutoff_at=cutoff,
            retrieved_at=datetime.now(UTC),
            raw_schema_version="akshare-sina-option-v1",
            raw_fields=raw_fields,
            history_rows=history_rows,
            source_id=self.source_id,
            capabilities=["price", "option_chain", "contract_terms", "spot", "contract_list"],
            observed_at=quote_observed_at,
            documentation_url="https://akshare.akfamily.xyz/data/option/option.html",
            timezone_name="Asia/Shanghai",
            close_hour=15,
            close_minute=0,
        )

    @classmethod
    def _option_quote(
        cls,
        frame: Any,
        *,
        symbol: str,
        cutoff: datetime,
    ) -> tuple[dict[str, Any], datetime | None]:
        if frame is None or frame.empty:
            return {}, None
        matched = cls._match_option_quote_row(frame, symbol=symbol)
        if matched is None:
            return {}, None

        explicit_ts = _parse_datetime(
            _row_value(matched, "quote_at", "timestamp", "时间", "更新时间", "date")
        )
        now_utc = _as_utc(_resolve_now_utc())
        if explicit_ts is not None:
            observed_at = _as_utc(explicit_ts)
        elif cutoff.date() == now_utc.date() and now_utc <= cutoff:
            observed_at = now_utc
        else:
            return {}, None
        if observed_at > cutoff:
            return {}, None

        quote = {
            "price": _number(_row_value(matched, "price", "最新价", "current_price")),
            "bid": _number(_row_value(matched, "bidprice", "bid", "买价")),
            "ask": _number(_row_value(matched, "askprice", "ask", "卖价")),
            "bid_volume": _number(_row_value(matched, "bidvolume", "bid_vol", "买量")),
            "ask_volume": _number(_row_value(matched, "askvolume", "ask_vol", "卖量")),
            "volume": _number(_row_value(matched, "volume", "成交量")),
            "open_interest": _number(_row_value(matched, "open_interest", "position", "持仓量")),
            "implied_vol": _number(_row_value(matched, "implied_volatility", "iv", "隐含波动率")),
            "delta": _number(_row_value(matched, "delta")),
            "gamma": _number(_row_value(matched, "gamma")),
            "theta": _number(_row_value(matched, "theta")),
            "vega": _number(_row_value(matched, "vega")),
            "theo_price": _number(_row_value(matched, "theo_price", "理论价")),
            "quote_at": observed_at.isoformat(),
        }
        return {key: value for key, value in quote.items() if value is not None}, observed_at

    @staticmethod
    def _match_option_quote_row(frame: Any, *, symbol: str) -> dict[str, Any] | None:
        normalized = symbol.strip().upper()
        rows = [dict(row) for _, row in frame.iterrows()]
        if not rows:
            return None
        code_keys = ("code", "合约代码", "symbol", "option_code", "合约编码")
        has_code_column = any(any(key in row for key in code_keys) for row in rows)
        if has_code_column:
            for row in rows:
                code = _text(_row_value(row, *code_keys)).upper()
                if code == normalized or code.endswith(normalized):
                    return row
            return None
        # Only accept a codeless payload when the endpoint returned an exact single-contract row.
        return rows[0] if len(rows) == 1 else None

    @staticmethod
    def _contract_row(listing: Any, symbol: str) -> dict[str, Any] | None:
        if listing is None or listing.empty:
            return None
        normalized = symbol.upper()
        for _, row in listing.iterrows():
            raw = dict(row)
            code = str(_row_value(raw, "code", "合约代码", "symbol") or "").upper()
            if code == normalized:
                return raw
        return None

    @staticmethod
    def _chain_rows(listing: Any, *, cutoff: datetime) -> list[dict[str, Any]]:
        if listing is None or getattr(listing, "empty", False):
            return []
        chain: list[dict[str, Any]] = []
        for _, row in listing.iterrows():
            raw = dict(row)
            strike = _number(_row_value(raw, "strike", "行权价"))
            bid = _number(_row_value(raw, "bid", "买价", "bidprice"))
            ask = _number(_row_value(raw, "ask", "卖价", "askprice"))
            exp_dt = _parse_datetime(_row_value(raw, "expiry_at", "到期时间"))
            right = str(_row_value(raw, "option_right", "期权类型") or "").upper()
            if (
                strike is None
                or bid is None
                or ask is None
                or exp_dt is None
                or right not in {"CALL", "PUT"}
            ):
                continue
            quote_dt = _parse_datetime(_row_value(raw, "quote_at", "更新时间")) or cutoff
            if _as_utc(quote_dt) > cutoff:
                continue
            chain.append(
                {
                    "expiry_at": _as_utc(exp_dt).isoformat(),
                    "strike": float(strike),
                    "option_right": right,
                    "bid": float(bid),
                    "ask": float(ask),
                    "bid_size": float(_number(_row_value(raw, "bid_size", "买量")) or 1.0),
                    "ask_size": float(_number(_row_value(raw, "ask_size", "卖量")) or 1.0),
                    "volume": float(_number(_row_value(raw, "volume", "成交量")) or 0.0),
                    "open_interest": float(
                        _number(_row_value(raw, "open_interest", "持仓量")) or 0.0
                    ),
                    "quote_at": _as_utc(quote_dt).isoformat(),
                }
            )
        return chain


class AkShareCryptoProvider(AssetDataProvider):
    """Spot crypto quotes via OKX public API."""

    source_id = CRYPTO_SOURCE_ID
    declared_source_ids = (CRYPTO_SOURCE_ID,)
    network_policy = NetworkPolicy(
        allowed_hosts=_CRYPTO_ALLOWED_HOSTS,
        connect_timeout_seconds=10.0,
        read_timeout_seconds=20.0,
        total_timeout_seconds=45.0,
    )

    async def collect(
        self,
        identity: InstrumentIdentity,
        *,
        cutoff_at: datetime,
    ) -> RawAssetSnapshot:
        if identity.asset_type != "crypto":
            raise ValueError("AKSHARE_CRYPTO_PROVIDER_ASSET_MISMATCH")
        ak = _resolve_akshare_module()
        cutoff = _as_utc(cutoff_at)
        symbol = identity.display_symbol

        inst_id = self._okx_inst_id(symbol)
        base_asset, quote_asset = self._split_pair(inst_id)
        try:
            ticker = await asyncio.to_thread(ak.okx_market_price, symbol=inst_id)
            quote, quote_observed_at = self._okx_quote(ticker, cutoff=cutoff)
        except Exception:
            quote, quote_observed_at = {}, None

        history_rows: list[dict[str, Any]] = []
        if hasattr(ak, "crypto_hist_okx"):
            try:
                hist = await asyncio.to_thread(ak.crypto_hist_okx, symbol=inst_id)
                history_rows = _history_rows(
                    hist,
                    cutoff_at=cutoff,
                    close_columns=("close", "收盘"),
                    volume_columns=("volume", "vol"),
                    timezone_name="UTC",
                    close_hour=24,
                    close_minute=0,
                )
            except Exception:
                history_rows = []

        bid = _number(quote.get("bid"))
        ask = _number(quote.get("ask"))
        bid_vol = _number(quote.get("bid_volume"))
        ask_vol = _number(quote.get("ask_volume"))
        top_depth_notional = (
            (bid * bid_vol + ask * ask_vol)
            if (bid is not None and ask is not None and bid_vol is not None and ask_vol is not None)
            else None
        )

        crypto_fields: dict[str, Any] = {
            "symbol": symbol,
            "base_asset": base_asset,
            "quote_asset": quote_asset,
            "okx_inst_id": inst_id,
            "venue": "OKX",
            "venue_verified": True,
            "depth_1pct": top_depth_notional,
            "stablecoin_peg": self._detect_stablecoin_peg(symbol),
            "cost_snapshot": _research_cost_snapshot("crypto", 0.0010),
        }
        raw_fields: dict[str, Any] = {
            "snapshot": quote,
            "crypto": {key: value for key, value in crypto_fields.items() if value is not None},
            "calendar": {
                "calendar_id": "UTC_24X7",
                "timezone": "UTC",
                "continuous_24x7": True,
                "sessions": [],
            },
        }
        latest_hist_avail = (
            _parse_datetime(history_rows[-1].get("available_at")) if history_rows else None
        )
        observed_at = quote_observed_at or latest_hist_avail
        return _build_snapshot(
            identity=identity,
            cutoff_at=cutoff,
            retrieved_at=datetime.now(UTC),
            raw_schema_version="akshare-okx-crypto-v1",
            raw_fields=raw_fields,
            history_rows=history_rows,
            source_id=self.source_id,
            capabilities=["price", "venue", "spot", "venue_orderbook"],
            observed_at=observed_at,
            documentation_url="https://akshare.akfamily.xyz/data/currency/currency.html",
            timezone_name="UTC",
            close_hour=24,
            close_minute=0,
        )

    @staticmethod
    def _okx_inst_id(symbol: str) -> str:
        upper = symbol.upper().replace("/", "-").replace("_", "-")
        return upper if "-" in upper else f"{upper}-USDT"

    @classmethod
    def _split_pair(cls, symbol: str) -> tuple[str, str]:
        inst_id = cls._okx_inst_id(symbol)
        parts = inst_id.split("-", maxsplit=1)
        base = parts[0].strip()
        quote = parts[1].strip() if len(parts) > 1 and parts[1].strip() else "USDT"
        return base, quote

    @staticmethod
    def _okx_quote(frame: Any, *, cutoff: datetime) -> tuple[dict[str, Any], datetime | None]:
        if frame is None:
            return {}, None
        if hasattr(frame, "empty") and frame.empty:
            return {}, None
        raw = dict(frame.iloc[0]) if hasattr(frame, "iloc") else dict(frame)
        price = _number(_row_value(raw, "last", "price", "最新价"))
        if price is None:
            return {}, None

        ts_ms = _number(_row_value(raw, "ts", "timestamp_ms"))
        explicit_dt = _parse_datetime(_row_value(raw, "quote_at", "timestamp", "time"))
        now_utc = _as_utc(_resolve_now_utc())
        if ts_ms is not None and ts_ms > 1_000_000_000:
            seconds = ts_ms / 1000.0 if ts_ms > 10_000_000_000 else ts_ms
            observed_at = datetime.fromtimestamp(seconds, tz=UTC)
        elif explicit_dt is not None:
            observed_at = _as_utc(explicit_dt)
        elif now_utc <= cutoff:
            observed_at = now_utc
        else:
            return {}, None

        if observed_at > cutoff:
            return {}, None

        quote = {
            "price": price,
            "bid": _number(_row_value(raw, "bidPx", "bid", "买一价")),
            "ask": _number(_row_value(raw, "askPx", "ask", "卖一价")),
            "bid_volume": _number(_row_value(raw, "bidSz", "bid_vol")),
            "ask_volume": _number(_row_value(raw, "askSz", "ask_vol")),
            "high_24h": _number(_row_value(raw, "high24h", "high")),
            "low_24h": _number(_row_value(raw, "low24h", "low")),
            "volume_24h": _number(_row_value(raw, "vol24h", "volume")),
            "quote_at": observed_at.isoformat(),
        }
        return {key: value for key, value in quote.items() if value is not None}, observed_at

    @classmethod
    def _detect_stablecoin_peg(cls, symbol: str) -> str | None:
        """Identify USD peg ONLY when the base asset itself is a USD stablecoin.

        ``BTC-USDT`` has base ``BTC`` and quote ``USDT`` -> ``None`` (not a stablecoin!).
        ``USDC-USDT`` or ``USDT-USD`` has base ``USDC``/``USDT`` -> ``"USD"``.
        """
        raw = symbol.strip().upper().replace("/", "-").replace("_", "-")
        base = raw.split("-", maxsplit=1)[0].strip()
        if base in _USD_STABLECOINS:
            return "USD"
        return None


class AkShareCompositeProvider(AssetDataProvider):
    """Dispatch one approved AkShare provider per pilot asset type."""

    source_id = "akshare_approved_cn_pilot"
    declared_source_ids = (
        FUTURES_SOURCE_ID,
        BOND_SOURCE_ID,
        FUND_SOURCE_ID,
        FX_SOURCE_ID,
        OPTION_SOURCE_ID,
        CRYPTO_SOURCE_ID,
    )
    network_policy = NetworkPolicy(
        allowed_hosts=(
            *_FUTURES_ALLOWED_HOSTS,
            *_BOND_ALLOWED_HOSTS,
            *_FUND_ALLOWED_HOSTS,
            *_FX_ALLOWED_HOSTS,
            *_OPTION_ALLOWED_HOSTS,
            *_CRYPTO_ALLOWED_HOSTS,
        )
    )

    def __init__(self) -> None:
        self._futures = AkShareFuturesProvider()
        self._bond = AkShareBondProvider()
        self._fund = AkShareFundProvider()
        self._fx = AkShareFxProvider()
        self._option = AkShareOptionProvider()
        self._crypto = AkShareCryptoProvider()

    async def collect(
        self,
        identity: InstrumentIdentity,
        *,
        cutoff_at: datetime,
    ) -> RawAssetSnapshot:
        if identity.asset_type == "futures":
            return await self._futures.collect(identity, cutoff_at=cutoff_at)
        if identity.asset_type == "bond":
            return await self._bond.collect(identity, cutoff_at=cutoff_at)
        if identity.asset_type == "fund":
            return await self._fund.collect(identity, cutoff_at=cutoff_at)
        if identity.asset_type == "fx":
            return await self._fx.collect(identity, cutoff_at=cutoff_at)
        if identity.asset_type == "option":
            return await self._option.collect(identity, cutoff_at=cutoff_at)
        if identity.asset_type == "crypto":
            return await self._crypto.collect(identity, cutoff_at=cutoff_at)
        raise ValueError("AKSHARE_PROVIDER_ASSET_UNSUPPORTED")
