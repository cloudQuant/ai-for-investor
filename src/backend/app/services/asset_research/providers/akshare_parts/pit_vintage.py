"""Multi-version Point-in-Time (PIT) Vintage facts and intraday bar isolation.

Implements Iteration 209 §3.1 (`IT209-03`):
1. Immutable multi-version ``ObservedFact`` provenance with explicit
   ``first_published_at``, ``vintage_id``, ``vintage_seq``,
   ``vintage_published_at``, ``first_ingested_at``, ``vintage_available_at``,
   and ``content_hash``.
2. Historical vs. Live PIT selection: historical replay never rewrites
   ``requested_cutoff_at``, excludes unarchived ``is_live`` ticks, and selects
   the highest ``(vintage_available_at, vintage_seq)`` strictly satisfying
   ``vintage_available_at <= requested_cutoff_at`` (preventing next-day NAV or
   restatement leakage).
3. Session-close daily bar isolation: daily bars become visible only at
   ``session_close_at + publication_lag`` in the venue timezone, preventing
   intraday queries from seeing unclosed same-day daily bars at ``00:00 UTC``.
4. Explicit fail-closed reason codes for empty snapshots
   (``COMMON.SNAPSHOT_EMPTY``) and stale observations exceeding
   ``freshness_sla`` (``COMMON.SNAPSHOT_STALE``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.schemas.asset_research import RawObservation
from app.services.asset_research.data import canonical_json_hash

PitCollectionMode = Literal["HISTORICAL", "LIVE"]


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class ObservedFact:
    """One versioned observation of a scalar/structured field at a market instant."""

    field_path: str
    value: Any
    source_id: str
    observed_at: datetime
    first_published_at: datetime
    vintage_id: str
    vintage_seq: int
    vintage_published_at: datetime
    first_ingested_at: datetime
    vintage_available_at: datetime
    content_hash: str
    is_live: bool = False
    license_tag: str = "RESEARCH_APPROVED"

    def to_raw_observation(self, *, retrieved_at: datetime) -> RawObservation:
        return RawObservation(
            value=self.value,
            source_id=self.source_id,
            observed_at=as_utc(self.observed_at),
            published_at=as_utc(self.vintage_published_at),
            available_at=as_utc(self.vintage_available_at),
            retrieved_at=as_utc(retrieved_at),
            license_tag=self.license_tag,
            missing_reason=None,
        )


def build_observed_fact(
    *,
    field_path: str,
    value: Any,
    source_id: str,
    observed_at: datetime,
    first_ingested_at: datetime,
    vintage_seq: int = 1,
    vintage_id: str | None = None,
    first_published_at: datetime | None = None,
    vintage_published_at: datetime | None = None,
    bar_close_at: datetime | None = None,
    publication_lag: timedelta = timedelta(0),
    has_upstream_revision_history: bool = True,
    is_live: bool = False,
    license_tag: str = "RESEARCH_APPROVED",
) -> ObservedFact:
    """Construct an ``ObservedFact`` with honest ``vintage_available_at`` semantics.

    When upstream lacks revision history (``has_upstream_revision_history=False``),
    ``vintage_available_at`` is anchored conservatively to ``first_ingested_at``
    (never backdated to ``observed_at``).
    """
    if vintage_seq < 1:
        raise ValueError("PIT_VINTAGE_SEQ_INVALID")
    obs_utc = as_utc(observed_at)
    ingested_utc = as_utc(first_ingested_at)
    first_pub_utc = as_utc(first_published_at) if first_published_at is not None else obs_utc
    vintage_pub_utc = (
        as_utc(vintage_published_at) if vintage_published_at is not None else first_pub_utc
    )
    min_bar_avail = (
        as_utc(bar_close_at) + max(publication_lag, timedelta(0))
        if bar_close_at is not None
        else obs_utc + max(publication_lag, timedelta(0))
    )
    if not has_upstream_revision_history:
        available_utc = max(ingested_utc, min_bar_avail)
    else:
        available_utc = max(vintage_pub_utc, min_bar_avail)

    resolved_vintage_id = (
        vintage_id or f"{source_id}:{field_path}:{obs_utc.isoformat()}:v{vintage_seq}"
    )
    content_hash = canonical_json_hash(
        {
            "field_path": field_path,
            "source_id": source_id,
            "observed_at": obs_utc.isoformat(),
            "vintage_id": resolved_vintage_id,
            "vintage_seq": vintage_seq,
            "vintage_available_at": available_utc.isoformat(),
            "value": value,
        }
    )
    return ObservedFact(
        field_path=field_path,
        value=value,
        source_id=source_id,
        observed_at=obs_utc,
        first_published_at=first_pub_utc,
        vintage_id=resolved_vintage_id,
        vintage_seq=vintage_seq,
        vintage_published_at=vintage_pub_utc,
        first_ingested_at=ingested_utc,
        vintage_available_at=available_utc,
        content_hash=content_hash,
        is_live=is_live,
        license_tag=license_tag,
    )


def select_pit_vintage_facts(
    facts: Sequence[ObservedFact],
    *,
    requested_cutoff_at: datetime,
    mode: PitCollectionMode = "HISTORICAL",
) -> dict[str, ObservedFact]:
    """Select the latest PIT-visible ``ObservedFact`` per ``field_path`` at ``requested_cutoff_at``.

    - Never mutates or advances ``requested_cutoff_at``.
    - In ``HISTORICAL`` mode, unarchived ``is_live=True`` ticks are rejected.
    - Across multiple vintages of the same ``field_path``, picks the legal fact
      with maximum ``(observed_at, vintage_available_at, vintage_seq)`` among
      rows satisfying ``observed_at <= cutoff`` and ``vintage_available_at <= cutoff``.
    """
    cutoff_utc = as_utc(requested_cutoff_at)
    selected: dict[str, ObservedFact] = {}
    for fact in facts:
        if mode == "HISTORICAL" and fact.is_live:
            continue
        obs_utc = as_utc(fact.observed_at)
        avail_utc = as_utc(fact.vintage_available_at)
        if obs_utc > cutoff_utc or avail_utc > cutoff_utc:
            continue
        current = selected.get(fact.field_path)
        candidate_rank = (obs_utc, avail_utc, fact.vintage_seq)
        if current is None:
            selected[fact.field_path] = fact
            continue
        current_rank = (
            as_utc(current.observed_at),
            as_utc(current.vintage_available_at),
            current.vintage_seq,
        )
        if candidate_rank > current_rank:
            selected[fact.field_path] = fact
    return selected


def daily_bar_available_at(
    trade_date: date,
    *,
    timezone_name: str = "Asia/Shanghai",
    close_hour: int = 15,
    close_minute: int = 0,
    publication_lag: timedelta = timedelta(0),
) -> datetime:
    """Return the exact UTC instant when a daily bar for ``trade_date`` is finalized."""
    try:
        venue_tz = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        venue_tz = ZoneInfo("UTC")

    if close_hour == 24 and close_minute == 0:
        local_close = datetime.combine(trade_date + timedelta(days=1), time(0, 0), tzinfo=venue_tz)
    else:
        local_close = datetime.combine(
            trade_date,
            time(max(0, min(23, close_hour)), max(0, min(59, close_minute))),
            tzinfo=venue_tz,
        )
    return local_close.astimezone(UTC) + max(publication_lag, timedelta(0))


def filter_closed_daily_bars(
    rows: Sequence[Mapping[str, Any]],
    *,
    cutoff_at: datetime,
    date_parser: Any,
    timezone_name: str = "Asia/Shanghai",
    close_hour: int = 15,
    close_minute: int = 0,
    publication_lag: timedelta = timedelta(0),
) -> list[dict[str, Any]]:
    """Keep only daily bars whose session close + publication lag has passed by ``cutoff_at``."""
    cutoff_utc = as_utc(cutoff_at)
    closed: list[dict[str, Any]] = []
    for raw_row in rows:
        trade_date = date_parser(raw_row.get("date"))
        if trade_date is None:
            continue
        available_at = daily_bar_available_at(
            trade_date,
            timezone_name=timezone_name,
            close_hour=close_hour,
            close_minute=close_minute,
            publication_lag=publication_lag,
        )
        if available_at > cutoff_utc:
            continue
        enriched = dict(raw_row)
        enriched.setdefault("available_at", available_at.isoformat())
        closed.append(enriched)
    return closed


def resolve_freshness_sla_seconds(
    freshness_sla: object,
    *,
    asset_type: str,
) -> float | None:
    """Read an asset-specific or global ``max_age_seconds`` threshold from ``freshness_sla``."""
    if isinstance(freshness_sla, (int, float)) and not isinstance(freshness_sla, bool):
        return float(freshness_sla) if float(freshness_sla) > 0 else None
    if not isinstance(freshness_sla, Mapping):
        return None
    for key in (
        f"{asset_type}_max_age_seconds",
        asset_type,
        "max_age_seconds",
        "default_max_age_seconds",
    ):
        candidate = freshness_sla.get(key)
        if isinstance(candidate, Mapping):
            candidate = candidate.get("max_age_seconds")
        if isinstance(candidate, (int, float)) and not isinstance(candidate, bool):
            val = float(candidate)
            if val > 0:
                return val
    return None


def assess_snapshot_pit_reasons(
    *,
    asset_type: str,
    raw_fields: Mapping[str, Any],
    history_rows: Sequence[Mapping[str, Any]],
    cutoff_at: datetime,
    observed_at: datetime | None,
    freshness_sla: object = None,
) -> list[str]:
    """Return ``COMMON.SNAPSHOT_EMPTY`` and/or ``COMMON.SNAPSHOT_STALE`` when triggered."""
    reasons: list[str] = []
    snapshot = raw_fields.get("snapshot")
    snapshot_map = snapshot if isinstance(snapshot, Mapping) else {}
    domain = raw_fields.get(asset_type)
    domain_map = domain if isinstance(domain, Mapping) else {}

    has_primary_quote = any(
        snapshot_map.get(key) is not None
        for key in ("price", "official_valuation", "official_nav", "nav", "bid", "ask")
    ) or any(
        domain_map.get(key) is not None for key in ("official_nav", "nav", "official_valuation")
    )
    has_history_close = any(
        row.get("close") is not None or row.get("price") is not None for row in history_rows
    )
    if not has_primary_quote and not has_history_close:
        reasons.append("COMMON.SNAPSHOT_EMPTY")

    max_age = resolve_freshness_sla_seconds(freshness_sla, asset_type=asset_type)
    if max_age is not None:
        cutoff_utc = as_utc(cutoff_at)
        if observed_at is None:
            reasons.append("COMMON.SNAPSHOT_STALE")
        else:
            age_seconds = (cutoff_utc - as_utc(observed_at)).total_seconds()
            if age_seconds < 0 or age_seconds > max_age:
                reasons.append("COMMON.SNAPSHOT_STALE")
    return reasons
