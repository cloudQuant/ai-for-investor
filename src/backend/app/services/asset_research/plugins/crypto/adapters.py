"""Pluggable real-time order-book depth & on-chain data adapters (`FORWARD_ONLY`, `IT209-20`).

Real-time L2 order-book depth and on-chain flow metrics cannot be reconstructed
retroactively without look-ahead or survivorship fabrication, so every adapter
declares its verifiable `archive_started_at` UTC instant and only serves
archived observations captured at or after `archive_started_at`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol


def _as_utc(value: datetime | str) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    raw = str(value).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class OrderBookDepthObservation:
    """Archived point-in-time L2 depth & top-of-book snapshot captured forward in real time."""

    venue: str
    symbol: str
    captured_at: datetime
    best_bid: float
    best_ask: float
    bid_depth_usd_1pct: float
    ask_depth_usd_1pct: float


@dataclass(frozen=True, slots=True)
class OnchainFlowObservation:
    """Archived point-in-time on-chain exchange netflow & activity metric with publication lag."""

    asset_code: str
    provider_id: str
    block_window_end_at: datetime
    vintage_available_at: datetime
    exchange_netflow_usd_24h: float
    active_addresses_24h: int | None = None


class OrderBookDepthAdapter(Protocol):
    """Pluggable forward-archived L2 depth provider."""

    @property
    def adapter_id(self) -> str: ...

    @property
    def archive_started_at(self) -> datetime: ...

    def latest_before(
        self, *, symbol: str, cutoff_at: datetime
    ) -> Sequence[OrderBookDepthObservation]: ...


class OnchainMetricsAdapter(Protocol):
    """Pluggable forward-archived on-chain flow provider."""

    @property
    def adapter_id(self) -> str: ...

    @property
    def archive_started_at(self) -> datetime: ...

    def latest_before(
        self, *, asset_code: str, cutoff_at: datetime
    ) -> OnchainFlowObservation | None: ...


class InMemoryOrderBookDepthAdapter:
    """Deterministic forward-archived L2 depth adapter bounded by `archive_started_at`."""

    def __init__(
        self,
        *,
        archive_started_at: datetime | str,
        observations: Sequence[OrderBookDepthObservation] = (),
        adapter_id: str = "forward_l2_depth_archive_v1",
    ) -> None:
        self._adapter_id = adapter_id
        self._archive_started_at = _as_utc(archive_started_at)
        self._observations = sorted(observations, key=lambda o: _as_utc(o.captured_at))

    @property
    def adapter_id(self) -> str:
        return self._adapter_id

    @property
    def archive_started_at(self) -> datetime:
        return self._archive_started_at

    def latest_before(
        self, *, symbol: str, cutoff_at: datetime
    ) -> Sequence[OrderBookDepthObservation]:
        cutoff = _as_utc(cutoff_at)
        if cutoff < self._archive_started_at:
            return ()
        sym_u = symbol.strip().upper()
        latest_by_venue: dict[str, OrderBookDepthObservation] = {}
        for obs in self._observations:
            captured = _as_utc(obs.captured_at)
            if obs.symbol.strip().upper() != sym_u:
                continue
            if captured < self._archive_started_at or captured > cutoff:
                continue
            latest_by_venue[obs.venue.strip().upper()] = obs
        return tuple(latest_by_venue[v] for v in sorted(latest_by_venue.keys()))


class InMemoryOnchainMetricsAdapter:
    """Deterministic forward-archived on-chain adapter bounded by `archive_started_at`."""

    def __init__(
        self,
        *,
        archive_started_at: datetime | str,
        observations: Sequence[OnchainFlowObservation] = (),
        adapter_id: str = "forward_onchain_flow_v1",
    ) -> None:
        self._adapter_id = adapter_id
        self._archive_started_at = _as_utc(archive_started_at)
        self._observations = sorted(observations, key=lambda o: _as_utc(o.vintage_available_at))

    @property
    def adapter_id(self) -> str:
        return self._adapter_id

    @property
    def archive_started_at(self) -> datetime:
        return self._archive_started_at

    def latest_before(
        self, *, asset_code: str, cutoff_at: datetime
    ) -> OnchainFlowObservation | None:
        cutoff = _as_utc(cutoff_at)
        if cutoff < self._archive_started_at:
            return None
        code_u = asset_code.strip().upper()
        chosen: OnchainFlowObservation | None = None
        for obs in self._observations:
            avail = _as_utc(obs.vintage_available_at)
            if obs.asset_code.strip().upper() != code_u:
                continue
            if avail < self._archive_started_at or avail > cutoff:
                continue
            chosen = obs
        return chosen
