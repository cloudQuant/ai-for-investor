"""Tier-B `FORWARD_ONLY` crypto feature store with strict historical-backtest rejection (`IT209-20`).

Any attempt to read `FORWARD_ONLY` features in `HISTORICAL_BACKTEST` or
`WALK_FORWARD_OOF` mode — or for any `cutoff_at` earlier than the real
`archive_started_at` capture boundary — raises `ForwardOnlyFeatureAccessError`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Literal

from app.services.asset_research.plugins.crypto.adapters import (
    OnchainMetricsAdapter,
    OrderBookDepthAdapter,
)

TierBExecutionMode = Literal[
    "HISTORICAL_BACKTEST",
    "WALK_FORWARD_OOF",
    "FORWARD_SHADOW",
    "LIVE_RESEARCH",
]

_FORBIDDEN_BACKTEST_MODES: Final[frozenset[str]] = frozenset(
    {"HISTORICAL_BACKTEST", "WALK_FORWARD_OOF", "HISTORICAL", "BACKTEST"}
)


def _as_utc(value: datetime | str) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    raw = str(value).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class ForwardOnlyFeatureAccessError(RuntimeError):
    """Raised when historical backtest or pre-archive evaluation reads Tier-B `FORWARD_ONLY`."""

    def __init__(self, reason_code: str, detail: str) -> None:
        self.reason_code = reason_code
        super().__init__(f"{reason_code}: {detail}")


@dataclass(frozen=True, slots=True)
class CryptoTierBFeatureVector:
    """Point-in-time forward-archived Tier-B microstructure & on-chain feature bundle."""

    feature_tier: str
    visibility_scope: str
    archive_started_at_utc: str
    cutoff_utc: str
    values: dict[str, float | None]
    reason_codes: tuple[str, ...]


class CryptoTierBFeatureStore:
    """Enforces `FORWARD_ONLY` access discipline over order-book depth & on-chain adapters."""

    def __init__(
        self,
        *,
        depth_adapter: OrderBookDepthAdapter | None = None,
        onchain_adapter: OnchainMetricsAdapter | None = None,
        max_depth_staleness: timedelta = timedelta(minutes=15),
    ) -> None:
        self._depth_adapter = depth_adapter
        self._onchain_adapter = onchain_adapter
        self._max_depth_staleness = max_depth_staleness

    @property
    def archive_started_at(self) -> datetime | None:
        starts = [
            a.archive_started_at
            for a in (self._depth_adapter, self._onchain_adapter)
            if a is not None
        ]
        return min(starts) if starts else None

    def read_features(
        self,
        *,
        asset_code: str,
        symbol: str,
        cutoff_at: datetime | str,
        execution_mode: TierBExecutionMode | str,
    ) -> CryptoTierBFeatureVector:
        """Read `FORWARD_ONLY` Tier-B features or fail closed on backtest / pre-archive calls."""
        mode_u = str(execution_mode or "").strip().upper()
        if mode_u in _FORBIDDEN_BACKTEST_MODES:
            raise ForwardOnlyFeatureAccessError(
                "CRYPTO.FORWARD_ONLY_BACKTEST_FORBIDDEN",
                f"Tier-B FORWARD_ONLY features cannot be read in execution_mode={mode_u!r}",
            )

        cutoff = _as_utc(cutoff_at)
        earliest_start = self.archive_started_at
        if earliest_start is None:
            return CryptoTierBFeatureVector(
                feature_tier="TIER_B_FORWARD_ONLY",
                visibility_scope="FORWARD_ONLY",
                archive_started_at_utc=cutoff.isoformat().replace("+00:00", "Z"),
                cutoff_utc=cutoff.isoformat().replace("+00:00", "Z"),
                values={
                    "orderbook_imbalance_1pct": None,
                    "top_spread_bps": None,
                    "total_depth_usd_1pct": None,
                    "onchain_exchange_netflow_usd_24h": None,
                    "onchain_active_addresses_24h": None,
                },
                reason_codes=("CRYPTO.TIER_B_ADAPTERS_NOT_CONFIGURED",),
            )

        if cutoff < earliest_start:
            raise ForwardOnlyFeatureAccessError(
                "CRYPTO.FORWARD_ONLY_PRE_ARCHIVE_CUTOFF",
                f"cutoff_at={cutoff.isoformat()} precedes archive_started_at={earliest_start.isoformat()}",
            )

        reasons: list[str] = []
        obi_1pct: float | None = None
        spread_bps: float | None = None
        total_depth_usd: float | None = None

        if self._depth_adapter is not None:
            if cutoff < self._depth_adapter.archive_started_at:
                reasons.append("CRYPTO.ORDERBOOK_PRE_ARCHIVE_START")
            else:
                books = [
                    b
                    for b in self._depth_adapter.latest_before(symbol=symbol, cutoff_at=cutoff)
                    if (cutoff - _as_utc(b.captured_at)) <= self._max_depth_staleness
                    and b.best_ask >= b.best_bid > 0.0
                ]
                if not books:
                    reasons.append("CRYPTO.ORDERBOOK_DEPTH_STALE_OR_MISSING")
                else:
                    bid_sum = sum(max(0.0, b.bid_depth_usd_1pct) for b in books)
                    ask_sum = sum(max(0.0, b.ask_depth_usd_1pct) for b in books)
                    total_depth_usd = bid_sum + ask_sum
                    if total_depth_usd > 0.0:
                        obi_1pct = (bid_sum - ask_sum) / total_depth_usd
                    spreads = [
                        ((b.best_ask - b.best_bid) / (0.5 * (b.best_ask + b.best_bid))) * 10_000.0
                        for b in books
                    ]
                    spread_bps = sum(spreads) / float(len(spreads))
        else:
            reasons.append("CRYPTO.ORDERBOOK_ADAPTER_UNCONFIGURED")

        netflow_usd: float | None = None
        active_addrs: float | None = None
        if self._onchain_adapter is not None:
            if cutoff < self._onchain_adapter.archive_started_at:
                reasons.append("CRYPTO.ONCHAIN_PRE_ARCHIVE_START")
            else:
                flow = self._onchain_adapter.latest_before(asset_code=asset_code, cutoff_at=cutoff)
                if flow is None:
                    reasons.append("CRYPTO.ONCHAIN_UNSUPPORTED")
                else:
                    netflow_usd = float(flow.exchange_netflow_usd_24h)
                    active_addrs = (
                        float(flow.active_addresses_24h)
                        if flow.active_addresses_24h is not None
                        else None
                    )
        else:
            reasons.append("CRYPTO.ONCHAIN_UNSUPPORTED")

        return CryptoTierBFeatureVector(
            feature_tier="TIER_B_FORWARD_ONLY",
            visibility_scope="FORWARD_ONLY",
            archive_started_at_utc=earliest_start.isoformat().replace("+00:00", "Z"),
            cutoff_utc=cutoff.isoformat().replace("+00:00", "Z"),
            values={
                "orderbook_imbalance_1pct": obi_1pct,
                "top_spread_bps": spread_bps,
                "total_depth_usd_1pct": total_depth_usd,
                "onchain_exchange_netflow_usd_24h": netflow_usd,
                "onchain_active_addresses_24h": active_addrs,
            },
            reason_codes=tuple(dict.fromkeys(reasons)),
        )
