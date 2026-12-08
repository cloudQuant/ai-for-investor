"""UTC shadow-schedule business-cutoff freezing, delayed-close guard, and lease CAS fencing.

Implements Iteration 209 (IT209-25 / WP11 + FR-10) guarantees:
1. Frozen idempotent business key ``(canonical_id, schedule_version, business_date_utc,
   nominal_cutoff_at)`` where daily UTC ``00:10`` fires permanently lock
   ``nominal_cutoff_at = YYYY-MM-DDT00:00:00Z``.
2. Delayed yesterday-close fail-closed detection
   (``SCHEDULE.NOMINAL_CLOSE_OBSERVATION_DELAYED``) so retries across hours or across
   midnight still query ``cutoff_at = nominal_cutoff_at`` in historical PIT mode.
3. Single-transaction optimistic database lease fencing before any write/savepoint and
   right before commit: if a worker's lease expired or was reclaimed by another worker,
   the compare-and-set update affects ``0`` rows and the entire transaction (parent
   prediction, 6 term forecasts, auxiliary projections, outcomes, snapshot, and run)
   rolls back atomically with ``0`` orphan rows across SQLite, MySQL, and PostgreSQL.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset_research import (
    AssetSignalPrediction,
    AssetSignalRun,
    AssetSignalSchedule,
)
from app.schemas.asset_research import RawAssetSnapshot
from app.services.asset_research.schedule_policy import (
    next_schedule_fire,
    resolve_schedule_cutoff,
)

UTC_DAILY_SHADOW_POLICY_ID = "crypto-utc-daily-v1"
DELAYED_CLOSE_ERROR_CODE = "SCHEDULE.NOMINAL_CLOSE_OBSERVATION_DELAYED"
LEASE_FENCED_ERROR_CODE = "SCHEDULE_LEASE_FENCED"


def as_utc(value: datetime) -> datetime:
    """Normalize any datetime to timezone-aware UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _parse_iso_utc(raw_value: object) -> datetime | None:
    if isinstance(raw_value, datetime):
        return as_utc(raw_value)
    if not isinstance(raw_value, str) or not raw_value.strip():
        return None
    text = raw_value.strip()
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return as_utc(parsed)


class DelayedCloseObservationError(ValueError):
    """Raised when the nominal cutoff closing bar has not yet closed or arrived."""

    def __init__(self, code: str = DELAYED_CLOSE_ERROR_CODE) -> None:
        self.code = code
        super().__init__(code)


class ScheduleLeaseFencedError(RuntimeError):
    """Raised when a worker's schedule lease expired or was reclaimed before DB writes."""

    def __init__(self, code: str = LEASE_FENCED_ERROR_CODE) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class ActiveScheduleLeaseContext:
    """Task-local lease fence context bound during ``AssetResearchScheduleRunner._run_claim``."""

    schedule_id: str
    lease_token: str
    now_supplier: Callable[[], datetime]


_ACTIVE_LEASE_CTX: ContextVar[ActiveScheduleLeaseContext | None] = ContextVar(
    "asset_research_active_schedule_lease_ctx",
    default=None,
)


def push_active_schedule_lease_context(
    ctx: ActiveScheduleLeaseContext,
) -> Token[ActiveScheduleLeaseContext | None]:
    return _ACTIVE_LEASE_CTX.set(ctx)


def pop_active_schedule_lease_context(
    token: Token[ActiveScheduleLeaseContext | None],
) -> None:
    _ACTIVE_LEASE_CTX.reset(token)


async def begin_fenced_schedule_write_phase(
    db: AsyncSession,
    *,
    schedule_id: str,
) -> None:
    """Open an outer DML write transaction while proving the worker lease is still valid.

    Executing a real ``UPDATE`` before any ``begin_nested()`` savepoint guarantees that
    SQLite/aiosqlite as well as MySQL/PostgreSQL place all subsequent savepoints inside
    the uncommitted outer transaction so a later ``db.rollback()`` wipes 100% of rows.
    """
    ctx = _ACTIVE_LEASE_CTX.get()
    if ctx is None or ctx.schedule_id != schedule_id:
        return
    fence_ts = as_utc(ctx.now_supplier())
    touch_stmt = (
        update(AssetSignalSchedule)
        .where(
            AssetSignalSchedule.id == schedule_id,
            AssetSignalSchedule.lease_token == ctx.lease_token,
            AssetSignalSchedule.lease_expires_at.is_not(None),
            AssetSignalSchedule.lease_expires_at > fence_ts,
        )
        .values(last_attempt_at=AssetSignalSchedule.last_attempt_at)
        .execution_options(synchronize_session=False)
    )
    res = await db.execute(touch_stmt)
    if int(getattr(res, "rowcount", 0) or 0) != 1:
        await db.rollback()
        raise ScheduleLeaseFencedError(LEASE_FENCED_ERROR_CODE)


@dataclass(frozen=True, slots=True)
class FrozenScheduleBusinessKey:
    """Immutable business-day identity for one shadow schedule fire and all retries."""

    owner_scope: str
    user_id: str | None
    schedule_id: str
    canonical_id: str
    schedule_version: int
    cutoff_policy: str
    business_date_utc: str
    nominal_cutoff_at: datetime
    idempotency_hash: str


def freeze_schedule_business_key(
    *,
    owner_scope: str,
    user_id: str | None,
    schedule_id: str,
    canonical_id: str,
    schedule_version: int,
    asset_type: str,
    cutoff_policy: str,
    scheduled_fire_at: datetime,
    explicit_nominal_cutoff_at: datetime | None = None,
) -> FrozenScheduleBusinessKey:
    """Resolve and freeze ``(canonical_id, schedule_version, business_date_utc, nominal_cutoff_at)``."""
    nominal_cutoff = (
        as_utc(explicit_nominal_cutoff_at)
        if explicit_nominal_cutoff_at is not None
        else as_utc(resolve_schedule_cutoff(asset_type, cutoff_policy, as_utc(scheduled_fire_at)))
    )
    business_date_utc = nominal_cutoff.date().isoformat()
    material = (
        f"{owner_scope}:{user_id or 'SYSTEM'}|schedule:{schedule_id}|"
        f"canonical:{canonical_id}|ver:{schedule_version}|"
        f"bdate:{business_date_utc}|cutoff:{nominal_cutoff.isoformat()}"
    )
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return FrozenScheduleBusinessKey(
        owner_scope=owner_scope,
        user_id=user_id,
        schedule_id=schedule_id,
        canonical_id=canonical_id,
        schedule_version=int(schedule_version),
        cutoff_policy=cutoff_policy,
        business_date_utc=business_date_utc,
        nominal_cutoff_at=nominal_cutoff,
        idempotency_hash=digest,
    )


def verify_nominal_close_observation_ready(
    snapshot: RawAssetSnapshot,
    *,
    nominal_cutoff_at: datetime,
    cutoff_policy: str,
) -> None:
    """Fail closed when the closing bar for ``nominal_cutoff_at`` is delayed or absent."""
    expected_cutoff = as_utc(nominal_cutoff_at)
    raw_fields = snapshot.raw_fields if isinstance(snapshot.raw_fields, Mapping) else {}
    snap_meta = raw_fields.get("snapshot")
    snap_mapping = snap_meta if isinstance(snap_meta, Mapping) else {}
    manifest = snapshot.source_manifest if isinstance(snapshot.source_manifest, Mapping) else {}

    if (
        snap_mapping.get("closing_bar_ready") is False
        or manifest.get("closing_bar_ready") is False
        or snap_mapping.get("bar_delayed") is True
    ):
        raise DelayedCloseObservationError(DELAYED_CLOSE_ERROR_CODE)

    price_candidate = snap_mapping.get("price")
    if price_candidate is None and not snapshot.history_rows:
        raise DelayedCloseObservationError("COMMON.SNAPSHOT_EMPTY")

    explicit_close_ts = _parse_iso_utc(
        snap_mapping.get("latest_bar_close_at") or snap_mapping.get("session_close_at")
    )
    history_close_candidates: list[datetime] = []
    for row in snapshot.history_rows:
        if not isinstance(row, Mapping):
            continue
        vintage_ts = _parse_iso_utc(row.get("vintage_available_at"))
        close_ts = _parse_iso_utc(row.get("close_at"))
        if close_ts is not None and close_ts <= expected_cutoff:
            if vintage_ts is not None and vintage_ts > as_utc(snapshot.retrieved_at):
                continue
            history_close_candidates.append(close_ts)

    observed_close_at = explicit_close_ts
    if history_close_candidates:
        max_hist_close = max(history_close_candidates)
        observed_close_at = (
            max(observed_close_at, max_hist_close)
            if observed_close_at is not None
            else max_hist_close
        )

    enforce_exact_cutoff_close = (
        cutoff_policy == UTC_DAILY_SHADOW_POLICY_ID
        or snap_mapping.get("require_nominal_close_bar") is True
        or manifest.get("require_nominal_close_bar") is True
    )
    if not enforce_exact_cutoff_close:
        return

    if observed_close_at is not None:
        if observed_close_at < expected_cutoff:
            raise DelayedCloseObservationError(DELAYED_CLOSE_ERROR_CODE)
        return

    min_acceptable_date = (expected_cutoff - timedelta(days=1)).date().isoformat()
    dated_rows = [
        str(row.get("date")).strip()
        for row in snapshot.history_rows
        if isinstance(row, Mapping)
        and isinstance(row.get("date"), str)
        and str(row.get("date")).strip()
    ]
    if not dated_rows or max(dated_rows) < min_acceptable_date:
        raise DelayedCloseObservationError(DELAYED_CLOSE_ERROR_CODE)


async def find_existing_schedule_business_prediction(
    db: AsyncSession,
    *,
    schedule_id: str,
    canonical_id: str,
    owner_scope: str,
    user_id: str | None,
    schedule_version: int,
    nominal_cutoff_at: datetime,
) -> AssetSignalPrediction | None:
    """Return an already-emitted schedule prediction for the same frozen business cutoff."""
    cutoff_utc = as_utc(nominal_cutoff_at)
    stmt = (
        select(AssetSignalPrediction)
        .join(AssetSignalRun, AssetSignalRun.prediction_id == AssetSignalPrediction.id)
        .where(
            AssetSignalRun.schedule_id == schedule_id,
            AssetSignalRun.schedule_version == schedule_version,
            AssetSignalRun.cutoff_at == cutoff_utc,
            AssetSignalRun.status == "SUCCEEDED",
            AssetSignalPrediction.canonical_id == canonical_id,
            AssetSignalPrediction.owner_scope == owner_scope,
            (
                AssetSignalPrediction.user_id.is_(None)
                if user_id is None
                else AssetSignalPrediction.user_id == user_id
            ),
        )
        .order_by(AssetSignalRun.completed_at, AssetSignalPrediction.created_at)
    )
    return (await db.execute(stmt)).scalars().first()


@dataclass(frozen=True, slots=True)
class LeaseFenceOutcome:
    """Result of the atomic compare-and-set lease release inside the run transaction."""

    committed: bool
    fenced: bool
    reason_code: str | None = None


async def fence_and_finalize_schedule_lease(
    db: AsyncSession,
    *,
    schedule: AssetSignalSchedule,
    run: AssetSignalRun | None,
    lease_token: str,
    fence_now: datetime,
    completed_at: datetime,
    max_retries: int,
    retry_base_seconds: int,
    retry_max_seconds: int,
    next_run_at_override: datetime | None = None,
    terminal_error_override: str | None = None,
) -> LeaseFenceOutcome:
    """Atomically verify lease ownership + expiry and update schedule state in ONE SQL CAS."""
    fence_ts = as_utc(fence_now)
    done_ts = as_utc(completed_at)
    values: dict[str, Any] = {
        "lease_token": None,
        "lease_expires_at": None,
    }

    if terminal_error_override is not None and run is None:
        values["last_error_code"] = terminal_error_override
        if next_run_at_override is not None:
            values["next_run_at"] = as_utc(next_run_at_override)
    elif run is not None and run.status == "SUCCEEDED":
        values.update(
            {
                "last_error_code": None,
                "next_run_at": schedule.next_run_at,
                "retry_of_run_id": None,
                "retry_not_before_at": None,
                "retry_scheduled_fire_at": None,
                "retry_cutoff_at": None,
                "retry_schedule_version": None,
                "retry_cutoff_policy_version": None,
                "retry_schedule_config_json": None,
                "retry_attempt": 0,
            }
        )
    elif run is not None:
        error_code = str((run.counts_json or {}).get("error_code") or "SCHEDULE_RUN_FAILED")
        retry_attempt = int(schedule.retry_attempt or 0) + 1
        values["last_error_code"] = error_code
        if retry_attempt <= max_retries:
            backoff_seconds = min(
                retry_base_seconds * (2 ** (retry_attempt - 1)),
                retry_max_seconds,
            )
            values.update(
                {
                    "retry_of_run_id": run.id,
                    "retry_not_before_at": done_ts + timedelta(seconds=backoff_seconds),
                    "retry_scheduled_fire_at": as_utc(run.as_of_at),
                    "retry_cutoff_at": as_utc(run.cutoff_at),
                    "retry_schedule_version": run.schedule_version,
                    "retry_cutoff_policy_version": run.cutoff_policy_version,
                    "retry_schedule_config_json": run.schedule_config_json,
                    "retry_attempt": retry_attempt,
                }
            )
        else:
            cutoff_policy = str((run.schedule_config_json or {}).get("cutoff_policy") or "")
            try:
                advanced_next = next_schedule_fire(
                    cutoff_policy=cutoff_policy,
                    after=as_utc(run.as_of_at),
                )
            except Exception:
                advanced_next = None
                values["last_error_code"] = "SCHEDULE_NEXT_FIRE_UNAVAILABLE"
            values.update(
                {
                    "next_run_at": advanced_next,
                    "retry_of_run_id": None,
                    "retry_not_before_at": None,
                    "retry_scheduled_fire_at": None,
                    "retry_cutoff_at": None,
                    "retry_schedule_version": None,
                    "retry_cutoff_policy_version": None,
                    "retry_schedule_config_json": None,
                    "retry_attempt": 0,
                }
            )

    cas_stmt = (
        update(AssetSignalSchedule)
        .where(
            AssetSignalSchedule.id == schedule.id,
            AssetSignalSchedule.lease_token == lease_token,
            AssetSignalSchedule.lease_expires_at.is_not(None),
            AssetSignalSchedule.lease_expires_at > fence_ts,
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    cas_result = await db.execute(cas_stmt)
    if int(getattr(cas_result, "rowcount", 0) or 0) != 1:
        await db.rollback()
        return LeaseFenceOutcome(
            committed=False,
            fenced=True,
            reason_code=LEASE_FENCED_ERROR_CODE,
        )

    await db.commit()
    return LeaseFenceOutcome(committed=True, fenced=False, reason_code=None)
