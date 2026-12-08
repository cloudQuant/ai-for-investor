"""Database-backed worker for approved multi-asset shadow schedules.

APScheduler only wakes this worker.  The database lease is the source of
truth, so a second application process, a process restart, or a duplicate
trigger cannot turn one scheduled fire into duplicate predictions.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from time import perf_counter
from typing import Any
from uuid import uuid4

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.database import async_session_maker
from app.middleware.metrics import set_asset_research_queue_depth
from app.models.asset_research import AssetSignalSchedule
from app.services.asset_research.drift import (
    ShadowScheduleMonitoringSnapshot,
    collect_shadow_schedule_monitoring,
)
from app.services.asset_research.orchestrator import AssetResearchOrchestrator
from app.services.asset_research.schedule_policy import latest_schedule_fire, next_schedule_fire
from app.services.asset_research.schedule_runner import (
    LEASE_FENCED_ERROR_CODE,
    ActiveScheduleLeaseContext,
    ScheduleLeaseFencedError,
    fence_and_finalize_schedule_lease,
    pop_active_schedule_lease_context,
    push_active_schedule_lease_context,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class ClaimedSchedule:
    """A database lease that must be released by the matching worker token."""

    schedule_id: str
    lease_token: str


_POLL_TIMING_CTX: ContextVar[tuple[float, bool] | None] = ContextVar(
    "asset_research_schedule_poll_timing_ctx",
    default=None,
)

OrchestratorFactory = Callable[[AsyncSession], AssetResearchOrchestrator]
ClockCallable = Callable[[], datetime]


class AssetResearchScheduleRunner:
    """Poll due schedules, atomically lease & CAS-fence them, and retain retry evidence."""

    def __init__(
        self,
        *,
        session_maker: Any = async_session_maker,
        orchestrator_factory: OrchestratorFactory | None = None,
        clock: ClockCallable | None = None,
        lease_seconds: int | None = None,
        max_retries: int | None = None,
        misfire_grace_seconds: int | None = None,
        retry_base_seconds: int | None = None,
        retry_max_seconds: int | None = None,
        max_batch: int | None = None,
        max_concurrency: int | None = None,
    ) -> None:
        settings = get_settings()
        self._session_maker = session_maker
        self._orchestrator_factory = orchestrator_factory or AssetResearchOrchestrator
        self._clock = clock
        self._lease_seconds = (
            lease_seconds
            if lease_seconds is not None
            else settings.ASSET_RESEARCH_SCHEDULE_LEASE_SECONDS
        )
        self._max_retries = (
            max_retries if max_retries is not None else settings.ASSET_RESEARCH_SCHEDULE_MAX_RETRIES
        )
        self._misfire_grace_seconds = (
            misfire_grace_seconds
            if misfire_grace_seconds is not None
            else settings.ASSET_RESEARCH_SCHEDULE_MISFIRE_GRACE_SECONDS
        )
        self._retry_base_seconds = (
            retry_base_seconds
            if retry_base_seconds is not None
            else settings.ASSET_RESEARCH_SCHEDULE_RETRY_BASE_SECONDS
        )
        self._retry_max_seconds = (
            retry_max_seconds
            if retry_max_seconds is not None
            else settings.ASSET_RESEARCH_SCHEDULE_RETRY_MAX_SECONDS
        )
        self._max_batch = (
            max_batch if max_batch is not None else settings.ASSET_RESEARCH_SCHEDULE_MAX_BATCH
        )
        self._max_concurrency = (
            max_concurrency
            if max_concurrency is not None
            else settings.ASSET_RESEARCH_SCHEDULE_WORKER_CONCURRENCY
        )
        if self._max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")
        self._lease_fenced_count = 0
        self.scheduler: Any = None

    @property
    def lease_fenced_count(self) -> int:
        """Number of stale-lease worker transactions fenced and rolled back."""
        return self._lease_fenced_count

    def _current_utc(self) -> datetime:
        if self._clock is not None:
            return _as_utc(self._clock())
        return _now()

    def _effective_fence_now(
        self,
        *,
        claim_time: datetime,
        claim_started_monotonic: float,
        explicit_now_supplied: bool,
    ) -> datetime:
        if self._clock is not None:
            return _as_utc(self._clock())
        if explicit_now_supplied:
            elapsed = max(0.0, perf_counter() - claim_started_monotonic)
            return claim_time + timedelta(seconds=elapsed)
        return _now()

    @staticmethod
    def _lease_available_clause(now: datetime):
        return or_(
            AssetSignalSchedule.lease_expires_at.is_(None),
            AssetSignalSchedule.lease_expires_at <= now,
        )

    @staticmethod
    def _due_clause(now: datetime):
        return or_(
            and_(
                AssetSignalSchedule.retry_not_before_at.is_not(None),
                AssetSignalSchedule.retry_not_before_at <= now,
            ),
            and_(
                AssetSignalSchedule.retry_not_before_at.is_(None),
                AssetSignalSchedule.next_run_at.is_not(None),
                AssetSignalSchedule.next_run_at <= now,
            ),
        )

    async def claim_due(self, *, now: datetime | None = None) -> list[ClaimedSchedule]:
        """Atomically lease due user or approved system schedules by expiry."""
        claim_time = _as_utc(now) if now is not None else self._current_utc()
        lease_expires_at = claim_time + timedelta(seconds=self._lease_seconds)
        claims: list[ClaimedSchedule] = []
        async with self._session_maker() as db:
            queue_rows = (
                await db.execute(
                    select(AssetSignalSchedule.asset_type, func.count())
                    .where(
                        AssetSignalSchedule.enabled.is_(True),
                        self._lease_available_clause(claim_time),
                        self._due_clause(claim_time),
                    )
                    .group_by(AssetSignalSchedule.asset_type)
                )
            ).all()
            for asset_type, count in queue_rows:
                set_asset_research_queue_depth(asset_type=str(asset_type), count=int(count))
            candidates = list(
                (
                    await db.execute(
                        select(AssetSignalSchedule.id)
                        .where(
                            AssetSignalSchedule.enabled.is_(True),
                            or_(
                                and_(
                                    AssetSignalSchedule.owner_scope == "USER",
                                    AssetSignalSchedule.user_id.is_not(None),
                                ),
                                and_(
                                    AssetSignalSchedule.owner_scope.in_(
                                        ["PUBLIC_SHADOW", "ADMIN_EVAL"]
                                    ),
                                    AssetSignalSchedule.user_id.is_(None),
                                ),
                            ),
                            self._lease_available_clause(claim_time),
                            self._due_clause(claim_time),
                        )
                        .order_by(
                            AssetSignalSchedule.retry_not_before_at,
                            AssetSignalSchedule.next_run_at,
                            AssetSignalSchedule.id,
                        )
                        .limit(self._max_batch)
                    )
                ).scalars()
            )
            for schedule_id in candidates:
                lease_token = uuid4().hex
                result = await db.execute(
                    update(AssetSignalSchedule)
                    .where(
                        AssetSignalSchedule.id == schedule_id,
                        AssetSignalSchedule.enabled.is_(True),
                        self._lease_available_clause(claim_time),
                        self._due_clause(claim_time),
                    )
                    .values(
                        lease_token=lease_token,
                        lease_expires_at=lease_expires_at,
                        last_attempt_at=claim_time,
                    )
                )
                if int(getattr(result, "rowcount", 0) or 0) == 1:
                    claims.append(
                        ClaimedSchedule(schedule_id=str(schedule_id), lease_token=lease_token)
                    )
            await db.commit()
        return claims

    async def run_due(self, *, now: datetime | None = None) -> int:
        """Run one bounded claimed batch and return the number of leased rows."""
        explicit_now_supplied = now is not None
        claim_time = _as_utc(now) if now is not None else self._current_utc()
        claim_started_monotonic = perf_counter()
        claims = await self.claim_due(now=claim_time)
        semaphore = asyncio.Semaphore(self._max_concurrency)

        async def run_claim_with_permit(claim: ClaimedSchedule) -> None:
            async with semaphore:
                token = _POLL_TIMING_CTX.set((claim_started_monotonic, explicit_now_supplied))
                try:
                    await self._run_claim(claim, claim_time=claim_time)
                finally:
                    _POLL_TIMING_CTX.reset(token)

        await asyncio.gather(*(run_claim_with_permit(claim) for claim in claims))
        return len(claims)

    async def execute_claimed_lease(
        self,
        claim: ClaimedSchedule,
        *,
        claim_time: datetime,
        explicit_now_supplied: bool = False,
    ) -> None:
        """Execute one already-claimed lease with full single-transaction CAS fencing."""
        token = _POLL_TIMING_CTX.set((perf_counter(), explicit_now_supplied))
        try:
            await self._run_claim(claim, claim_time=_as_utc(claim_time))
        finally:
            _POLL_TIMING_CTX.reset(token)

    async def get_monitoring_snapshot(
        self,
        db: AsyncSession,
        *,
        schedule_id: str | None = None,
        canonical_id: str | None = None,
        asset_type: str | None = None,
        owner_scope: str | None = None,
    ) -> ShadowScheduleMonitoringSnapshot:
        """Return separated trigger / predictions_emitted / outcomes_matured counts."""
        return await collect_shadow_schedule_monitoring(
            db,
            schedule_id=schedule_id,
            canonical_id=canonical_id,
            asset_type=asset_type,
            owner_scope=owner_scope,
            lease_fenced_rejections_count=self._lease_fenced_count,
        )

    async def _run_claim(self, claim: ClaimedSchedule, *, claim_time: datetime) -> None:
        """Consume one lease and atomically fence + commit (or roll back) in one DB tx."""
        timing = _POLL_TIMING_CTX.get()
        mono_start = timing[0] if timing is not None else perf_counter()
        explicit_now_supplied = timing[1] if timing is not None else False

        def _now_for_fence() -> datetime:
            return self._effective_fence_now(
                claim_time=claim_time,
                claim_started_monotonic=mono_start,
                explicit_now_supplied=explicit_now_supplied,
            )

        lease_ctx_token = push_active_schedule_lease_context(
            ActiveScheduleLeaseContext(
                schedule_id=claim.schedule_id,
                lease_token=claim.lease_token,
                now_supplier=_now_for_fence,
            )
        )
        try:
            async with self._session_maker() as db:
                schedule = await db.get(AssetSignalSchedule, claim.schedule_id)
                entry_now = _now_for_fence()
                if (
                    schedule is None
                    or schedule.lease_token != claim.lease_token
                    or schedule.lease_expires_at is None
                    or _as_utc(schedule.lease_expires_at) <= entry_now
                ):
                    self._lease_fenced_count += 1
                    return

                service = self._orchestrator_factory(db)
                try:
                    if schedule.retry_of_run_id is not None:
                        run = await service.retry_claimed_schedule(
                            schedule_id=schedule.id,
                            failed_run_id=schedule.retry_of_run_id,
                        )
                    elif schedule.next_run_at is not None:
                        scheduled_fire_at = _as_utc(schedule.next_run_at)
                        if self._is_misfire(schedule, claim_time):
                            if schedule.misfire_policy == "SKIP":
                                skip_next = next_schedule_fire(
                                    cutoff_policy=schedule.cutoff_policy,
                                    after=claim_time,
                                )
                                fence_now = _now_for_fence()
                                outcome = await fence_and_finalize_schedule_lease(
                                    db,
                                    schedule=schedule,
                                    run=None,
                                    lease_token=claim.lease_token,
                                    fence_now=fence_now,
                                    completed_at=fence_now,
                                    max_retries=self._max_retries,
                                    retry_base_seconds=self._retry_base_seconds,
                                    retry_max_seconds=self._retry_max_seconds,
                                    next_run_at_override=skip_next,
                                    terminal_error_override="SCHEDULE_MISFIRE_SKIPPED",
                                )
                                if outcome.fenced:
                                    self._lease_fenced_count += 1
                                return
                            if schedule.misfire_policy == "RUN_ONCE":
                                scheduled_fire_at = latest_schedule_fire(
                                    cutoff_policy=schedule.cutoff_policy,
                                    at=claim_time,
                                )
                        run = await service.run_claimed_schedule(
                            schedule_id=schedule.id,
                            scheduled_fire_at=scheduled_fire_at,
                            run_type="SCHEDULED",
                        )
                    else:
                        fence_now = _now_for_fence()
                        outcome = await fence_and_finalize_schedule_lease(
                            db,
                            schedule=schedule,
                            run=None,
                            lease_token=claim.lease_token,
                            fence_now=fence_now,
                            completed_at=fence_now,
                            max_retries=self._max_retries,
                            retry_base_seconds=self._retry_base_seconds,
                            retry_max_seconds=self._retry_max_seconds,
                            terminal_error_override="SCHEDULE_FIRE_MISSING",
                        )
                        if outcome.fenced:
                            self._lease_fenced_count += 1
                        return
                except ScheduleLeaseFencedError:
                    await db.rollback()
                    self._lease_fenced_count += 1
                    return

                fence_now = _now_for_fence()
                completed_at = (
                    fence_now if explicit_now_supplied or self._clock is not None else _now()
                )
                outcome = await fence_and_finalize_schedule_lease(
                    db,
                    schedule=schedule,
                    run=run,
                    lease_token=claim.lease_token,
                    fence_now=fence_now,
                    completed_at=completed_at,
                    max_retries=self._max_retries,
                    retry_base_seconds=self._retry_base_seconds,
                    retry_max_seconds=self._retry_max_seconds,
                )
                if outcome.fenced:
                    self._lease_fenced_count += 1
        except Exception as exc:
            err_code = str(getattr(exc, "code", None) or type(exc).__name__)
            if err_code == LEASE_FENCED_ERROR_CODE:
                self._lease_fenced_count += 1
                return
            await self._recover_unhandled_claim(claim, error_code=err_code)
        finally:
            pop_active_schedule_lease_context(lease_ctx_token)

    def _is_misfire(self, schedule: AssetSignalSchedule, claim_time: datetime) -> bool:
        if schedule.next_run_at is None:
            return False
        due_at = _as_utc(schedule.next_run_at)
        return claim_time > due_at + timedelta(seconds=self._misfire_grace_seconds)

    async def _recover_unhandled_claim(self, claim: ClaimedSchedule, *, error_code: str) -> None:
        try:
            async with self._session_maker() as db:
                result = await db.execute(
                    update(AssetSignalSchedule)
                    .where(
                        AssetSignalSchedule.id == claim.schedule_id,
                        AssetSignalSchedule.lease_token == claim.lease_token,
                    )
                    .values(
                        last_error_code=error_code,
                        lease_token=None,
                        lease_expires_at=None,
                    )
                )
                if int(getattr(result, "rowcount", 0) or 0) == 1:
                    await db.commit()
                else:
                    await db.rollback()
        except Exception:
            return

    def _ensure_scheduler(self) -> Any:
        if self.scheduler is not None:
            return self.scheduler
        try:
            from apscheduler.executors.asyncio import AsyncIOExecutor
            from apscheduler.schedulers.asyncio import AsyncIOScheduler
            from apscheduler.triggers.interval import IntervalTrigger
        except ImportError as exc:
            raise RuntimeError("APScheduler is not installed") from exc
        scheduler = AsyncIOScheduler(
            executors={"default": AsyncIOExecutor()},
            job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 300},
            timezone="UTC",
        )
        scheduler.add_job(
            self.run_due,
            trigger=IntervalTrigger(seconds=get_settings().ASSET_RESEARCH_SCHEDULE_POLL_SECONDS),
            id="asset_research_schedule_poll",
            replace_existing=True,
        )
        self.scheduler = scheduler
        return scheduler

    async def start(self) -> bool:
        """Start a disabled-by-default bounded database poller."""
        if not get_settings().ASSET_RESEARCH_SCHEDULE_ENABLED:
            return False
        scheduler = self._ensure_scheduler()
        if not scheduler.running:
            scheduler.start()
        return True

    async def shutdown(self) -> None:
        if self.scheduler is not None and self.scheduler.running:
            self.scheduler.shutdown(wait=False)
        self.scheduler = None


@lru_cache
def get_asset_research_schedule_runner() -> AssetResearchScheduleRunner:
    """Return the lifecycle-owned runner; tests may instantiate an isolated one."""
    return AssetResearchScheduleRunner()
