"""Uncapped PIT crypto warehouse reader preserving `TAKER_BUY_BASE_VOLUME` & `TRADE_COUNT`.

Bypasses the UI chart adapter (`market_instrument_asset_adapter.py:787`, which is
pinned to `MARKET = 'BINANCE'`, `LIMIT 1000`, and strips microstructure columns)
by streaming full history in keyset-ordered chunks (`OPEN_TIME_MS > :cursor`)
with strict point-in-time closure filtering (`CLOSE_TIME_MS <= :cutoff_ms`).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.asset_research.plugins.crypto.history_audit import (
    INTERVAL_MS,
    INTERVAL_TABLES,
    AuditedArchiveBar,
)

DEFAULT_CHUNK_SIZE: Final[int] = 5_000


def _to_utc_ms(value: datetime | str | int) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, datetime):
        dt = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return int(dt.timestamp() * 1000)
    raw = str(value).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return int(dt.timestamp() * 1000)


def _opt_float(row: Mapping[str, Any], *keys: str) -> float | None:
    for key in keys:
        for candidate in (key, key.lower(), key.upper()):
            if candidate in row and row[candidate] is not None:
                val = row[candidate]
                if isinstance(val, str) and not val.strip():
                    return None
                return float(val)
    return None


def _opt_int(row: Mapping[str, Any], *keys: str) -> int | None:
    for key in keys:
        for candidate in (key, key.lower(), key.upper()):
            if candidate in row and row[candidate] is not None:
                val = row[candidate]
                if isinstance(val, str) and not val.strip():
                    return None
                return int(val)
    return None


@dataclass(frozen=True, slots=True)
class CryptoWarehouseBar:
    """One point-in-time closed warehouse bar with full microstructure volume columns."""

    venue: str
    symbol: str
    interval: str
    open_time_ms: int
    close_time_ms: int
    open_price: float | None
    high_price: float | None
    low_price: float | None
    close_price: float | None
    volume: float | None
    quote_volume: float | None
    trade_count: int | None
    taker_buy_base_volume: float | None
    taker_buy_quote_volume: float | None
    vintage_available_ms: int | None = None

    @property
    def is_valid_bar(self) -> bool:
        if self.close_time_ms <= self.open_time_ms:
            return False
        for px in (self.open_price, self.high_price, self.low_price, self.close_price):
            if px is None or px <= 0.0:
                return False
        if self.high_price is not None and self.low_price is not None:
            if self.high_price < self.low_price:
                return False
        if self.volume is not None and self.volume < 0.0:
            return False
        if self.taker_buy_base_volume is not None:
            if self.taker_buy_base_volume < 0.0:
                return False
            if self.volume is not None and self.taker_buy_base_volume > self.volume * 1.000001:
                return False
        return True

    def to_audited_bar(self) -> AuditedArchiveBar:
        return AuditedArchiveBar(
            open_time_ms=self.open_time_ms,
            close_time_ms=self.close_time_ms,
            open_price=self.open_price,
            high_price=self.high_price,
            low_price=self.low_price,
            close_price=self.close_price,
            volume=self.volume,
        )


class WarehouseChunkSource(Protocol):
    """Protocol for keyset-paginated warehouse queries without a global row cap."""

    async def fetch_chunk(
        self,
        *,
        table: str,
        venue: str,
        symbol: str,
        after_open_ms: int,
        end_open_ms: int,
        cutoff_ms: int,
        chunk_size: int,
    ) -> Sequence[Mapping[str, Any]]: ...


class SqlAlchemyWarehouseChunkSource:
    """Async SQLAlchemy keyset-paginated reader against `CRYPTO_DAILY_MARKET` / `HOURLY`."""

    _ALLOWED_TABLES = frozenset({"CRYPTO_DAILY_MARKET", "CRYPTO_HOURLY_MARKET"})

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def fetch_chunk(
        self,
        *,
        table: str,
        venue: str,
        symbol: str,
        after_open_ms: int,
        end_open_ms: int,
        cutoff_ms: int,
        chunk_size: int,
    ) -> Sequence[Mapping[str, Any]]:
        if table not in self._ALLOWED_TABLES:
            raise ValueError(f"Disallowed crypto warehouse table: {table}")
        if table == "CRYPTO_HOURLY_MARKET":
            stmt = text(
                """
                SELECT
                    MARKET, SYMBOL, OPEN_TIME_MS, CLOSE_TIME_MS,
                    OPEN_PRICE, HIGH_PRICE, LOW_PRICE, CLOSE_PRICE,
                    VOLUME, TURNOVER, TRADE_COUNT, TAKER_BUY_VOLUME, TAKER_BUY_TURNOVER
                FROM CRYPTO_HOURLY_MARKET
                WHERE MARKET = :venue
                  AND SYMBOL = :symbol
                  AND OPEN_TIME_MS > :after_open_ms
                  AND OPEN_TIME_MS <= :end_open_ms
                  AND CLOSE_TIME_MS <= :cutoff_ms
                ORDER BY OPEN_TIME_MS ASC
                LIMIT :chunk_size
                """
            )
        else:
            stmt = text(
                """
                SELECT
                    MARKET, SYMBOL, OPEN_TIME_MS, CLOSE_TIME_MS,
                    OPEN_PRICE, HIGH_PRICE, LOW_PRICE, CLOSE_PRICE,
                    VOLUME, TURNOVER, TRADE_COUNT, TAKER_BUY_VOLUME, TAKER_BUY_TURNOVER
                FROM CRYPTO_DAILY_MARKET
                WHERE MARKET = :venue
                  AND SYMBOL = :symbol
                  AND OPEN_TIME_MS > :after_open_ms
                  AND OPEN_TIME_MS <= :end_open_ms
                  AND CLOSE_TIME_MS <= :cutoff_ms
                ORDER BY OPEN_TIME_MS ASC
                LIMIT :chunk_size
                """
            )
        result = await self._session.execute(
            stmt,
            {
                "venue": venue.upper(),
                "symbol": symbol.upper(),
                "after_open_ms": int(after_open_ms),
                "end_open_ms": int(end_open_ms),
                "cutoff_ms": int(cutoff_ms),
                "chunk_size": int(chunk_size),
            },
        )
        return [dict(row._mapping) for row in result]


class InMemoryWarehouseChunkSource:
    """Deterministic keyset-paginated warehouse source for tests & offline E4 verification."""

    def __init__(self, rows: Iterable[Mapping[str, Any]]) -> None:
        self._rows = [dict(r) for r in rows]

    async def fetch_chunk(
        self,
        *,
        table: str,
        venue: str,
        symbol: str,
        after_open_ms: int,
        end_open_ms: int,
        cutoff_ms: int,
        chunk_size: int,
    ) -> Sequence[Mapping[str, Any]]:
        venue_u = venue.upper()
        sym_u = symbol.upper()
        step_ms = 3_600_000 if table == "CRYPTO_HOURLY_MARKET" else 86_400_000
        matched: list[tuple[int, dict[str, Any]]] = []
        for row in self._rows:
            row_table = str(row.get("_table") or table).upper()
            if row_table != table.upper():
                continue
            row_venue = str(row.get("MARKET") or row.get("venue") or "BINANCE").upper()
            row_sym = str(row.get("SYMBOL") or row.get("symbol") or "").upper()
            if row_venue != venue_u or row_sym != sym_u:
                continue
            open_ms = _opt_int(row, "OPEN_TIME_MS", "open_time_ms")
            if open_ms is None or open_ms <= after_open_ms or open_ms > end_open_ms:
                continue
            close_ms = _opt_int(row, "CLOSE_TIME_MS", "close_time_ms")
            eff_close_ms = close_ms if close_ms is not None else (open_ms + step_ms - 1)
            # Only closed bars at or before cutoff_ms are visible (open_ms + step_ms <= cutoff_ms
            # or explicit Binance inclusive close_ms = open_ms + step_ms - 1 <= cutoff_ms).
            if eff_close_ms > cutoff_ms:
                continue
            vintage_raw = row.get("VINTAGE_AVAILABLE_AT") or row.get("vintage_available_at")
            if vintage_raw is not None and _to_utc_ms(vintage_raw) > cutoff_ms:
                continue
            matched.append((open_ms, row))
        matched.sort(key=lambda pair: pair[0])
        return [item[1] for item in matched[:chunk_size]]


def normalize_warehouse_bar(
    row: Mapping[str, Any],
    *,
    venue: str,
    symbol: str,
    interval: str,
) -> CryptoWarehouseBar:
    """Normalize a raw warehouse mapping while preserving NULLs and taker buy volume."""
    step_ms = INTERVAL_MS[interval]
    open_ms = _opt_int(row, "OPEN_TIME_MS", "open_time_ms")
    if open_ms is None:
        raise ValueError("Warehouse bar row missing OPEN_TIME_MS")
    raw_close_ms = _opt_int(row, "CLOSE_TIME_MS", "close_time_ms")
    close_ms = raw_close_ms if raw_close_ms is not None else (open_ms + step_ms - 1)

    vintage_raw = row.get("VINTAGE_AVAILABLE_AT") or row.get("vintage_available_at")
    vintage_ms = _to_utc_ms(vintage_raw) if vintage_raw is not None else None

    return CryptoWarehouseBar(
        venue=str(row.get("MARKET") or row.get("venue") or venue).strip().upper(),
        symbol=str(row.get("SYMBOL") or row.get("symbol") or symbol).strip().upper(),
        interval=interval,
        open_time_ms=open_ms,
        close_time_ms=close_ms,
        open_price=_opt_float(row, "OPEN_PRICE", "open_price", "open"),
        high_price=_opt_float(row, "HIGH_PRICE", "high_price", "high"),
        low_price=_opt_float(row, "LOW_PRICE", "low_price", "low"),
        close_price=_opt_float(row, "CLOSE_PRICE", "close_price", "close"),
        volume=_opt_float(row, "VOLUME", "volume"),
        quote_volume=_opt_float(row, "QUOTE_ASSET_VOLUME", "TURNOVER", "quote_volume", "turnover"),
        trade_count=_opt_int(row, "TRADE_COUNT", "trade_count"),
        taker_buy_base_volume=_opt_float(
            row,
            "TAKER_BUY_BASE_VOLUME",
            "TAKER_BUY_VOLUME",
            "taker_buy_base_volume",
            "taker_buy_volume",
        ),
        taker_buy_quote_volume=_opt_float(
            row,
            "TAKER_BUY_QUOTE_VOLUME",
            "TAKER_BUY_TURNOVER",
            "taker_buy_quote_volume",
            "taker_buy_turnover",
        ),
        vintage_available_ms=vintage_ms,
    )


class CryptoWarehousePitReader:
    """Uncapped keyset-paginated reader for 1d and 1h PIT crypto warehouse series."""

    def __init__(
        self,
        source: WarehouseChunkSource,
        *,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        self._source = source
        self._chunk_size = chunk_size

    async def stream_bars(
        self,
        *,
        venue: str,
        symbol: str,
        interval: str,
        cutoff_at: datetime | str | int,
        start_open_ms: int = 0,
        end_open_ms: int | None = None,
        valid_only: bool = False,
    ) -> AsyncIterator[CryptoWarehouseBar]:
        """Stream all PIT-closed bars in `[start_open_ms, min(end_open_ms, cutoff)]` without cap."""
        if interval not in INTERVAL_TABLES:
            raise ValueError(f"Unsupported crypto warehouse interval: {interval}")
        table = INTERVAL_TABLES[interval]
        step_ms = INTERVAL_MS[interval]
        cutoff_ms = _to_utc_ms(cutoff_at)
        # A bar opening at `open_ms` only finishes closing at `open_ms + step_ms`
        # (Binance stores inclusive `close_time_ms = open_ms + step_ms - 1`).
        max_closed_open_ms = cutoff_ms - step_ms
        effective_end = (
            min(end_open_ms, max_closed_open_ms) if end_open_ms is not None else max_closed_open_ms
        )
        if effective_end < start_open_ms:
            return

        cursor = start_open_ms - 1
        while True:
            raw_chunk = await self._source.fetch_chunk(
                table=table,
                venue=venue,
                symbol=symbol,
                after_open_ms=cursor,
                end_open_ms=effective_end,
                cutoff_ms=cutoff_ms,
                chunk_size=self._chunk_size,
            )
            if not raw_chunk:
                break
            max_seen = cursor
            for raw in raw_chunk:
                bar = normalize_warehouse_bar(
                    raw,
                    venue=venue,
                    symbol=symbol,
                    interval=interval,
                )
                if bar.open_time_ms > max_seen:
                    max_seen = bar.open_time_ms
                # Enforce full-bar completion at cutoff_ms (no mid-hour/mid-day bar leak)
                if bar.open_time_ms + step_ms > cutoff_ms:
                    continue
                if valid_only and not bar.is_valid_bar:
                    continue
                yield bar
            if max_seen <= cursor or len(raw_chunk) < self._chunk_size:
                break
            cursor = max_seen

    async def read_all_bars(
        self,
        *,
        venue: str,
        symbol: str,
        interval: str,
        cutoff_at: datetime | str | int,
        start_open_ms: int = 0,
        end_open_ms: int | None = None,
        valid_only: bool = False,
    ) -> list[CryptoWarehouseBar]:
        """Materialize all PIT-closed bars across arbitrary multi-year history (>1,000 rows)."""
        out: list[CryptoWarehouseBar] = []
        async for bar in self.stream_bars(
            venue=venue,
            symbol=symbol,
            interval=interval,
            cutoff_at=cutoff_at,
            start_open_ms=start_open_ms,
            end_open_ms=end_open_ms,
            valid_only=valid_only,
        ):
            out.append(bar)
        return out
