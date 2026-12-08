"""AI spending snapshots and crash-safe durable budget reservations."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from weakref import WeakKeyDictionary

from sqlalchemy import case, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.db.database import async_session_maker
from app.db.session_provider import unit_of_work
from app.models.ai_call_log import AICallLog
from app.models.asset_forecast import AIBudgetReservation
from app.models.user import User
from app.utils.exceptions import BaseAppError

DepthTier = Literal["FAST", "STANDARD", "DEEP"]
ReservationStatus = Literal[
    "RESERVED",
    "SETTLED",
    "RELEASED",
    "OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED",
]

_LOOP_RESERVATION_LOCKS: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    WeakKeyDictionary()
)


def _current_loop_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _LOOP_RESERVATION_LOCKS.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _LOOP_RESERVATION_LOCKS[loop] = lock
    return lock


@asynccontextmanager
async def _optional_lock(enabled: bool) -> AsyncIterator[None]:
    if enabled:
        async with _current_loop_lock():
            yield
    else:
        yield


@dataclass(frozen=True)
class AIBudgetSettings:
    global_daily_usd: float | None = None
    global_mode: str = "soft"

    @classmethod
    def from_app_settings(cls) -> AIBudgetSettings:
        settings = get_settings()
        return cls(
            global_daily_usd=getattr(settings, "AI_BUDGET_DAILY_USD", None),
            global_mode=str(getattr(settings, "AI_BUDGET_MODE", "soft") or "soft"),
        )


@dataclass(frozen=True)
class AssetResearchTierBudget:
    """Token and USD caps for one research depth tier plus daily pools."""

    depth_tier: DepthTier
    per_task_tokens: int
    per_task_cost_usd: Decimal
    user_daily_tokens: int
    user_daily_cost_usd: Decimal
    global_daily_tokens: int
    global_daily_cost_usd: Decimal

    @classmethod
    def for_depth(cls, depth_tier: str = "FAST") -> AssetResearchTierBudget:
        settings = get_settings()
        upper = str(depth_tier).upper()
        normalized: DepthTier = (
            "DEEP" if upper == "DEEP" else ("STANDARD" if upper == "STANDARD" else "FAST")
        )
        tier_tokens = {
            "FAST": int(settings.ASSET_RESEARCH_LLM_FAST_TOKENS),
            "STANDARD": int(settings.ASSET_RESEARCH_LLM_STANDARD_TOKENS),
            "DEEP": int(settings.ASSET_RESEARCH_LLM_DEEP_TOKENS),
        }[normalized]
        tier_cost = {
            "FAST": Decimal(str(settings.ASSET_RESEARCH_LLM_FAST_COST_USD)),
            "STANDARD": Decimal(str(settings.ASSET_RESEARCH_LLM_STANDARD_COST_USD)),
            "DEEP": Decimal(str(settings.ASSET_RESEARCH_LLM_DEEP_COST_USD)),
        }[normalized]
        daily_tokens = int(settings.ASSET_RESEARCH_LLM_DAILY_TOKENS)
        daily_cost = Decimal(str(settings.ASSET_RESEARCH_LLM_DAILY_COST_USD))
        global_ai_daily = getattr(settings, "AI_BUDGET_DAILY_USD", None)
        global_daily_cost = (
            min(daily_cost, Decimal(str(global_ai_daily)))
            if global_ai_daily is not None
            else daily_cost
        )
        return cls(
            depth_tier=normalized,
            per_task_tokens=tier_tokens,
            per_task_cost_usd=tier_cost,
            user_daily_tokens=daily_tokens,
            user_daily_cost_usd=daily_cost,
            global_daily_tokens=daily_tokens,
            global_daily_cost_usd=global_daily_cost,
        )


@dataclass(frozen=True)
class BudgetReservationReceipt:
    """Immutable receipt returned when a durable reservation is committed."""

    reservation_id: str
    reservation_key: str
    task_id: str
    stage_id: str
    agent_id: str
    attempt_no: int
    depth_tier: DepthTier
    reserved_tokens: int
    reserved_cost_usd: Decimal
    status: str
    lease_expires_at: datetime


@dataclass(frozen=True)
class AIBudgetSnapshot:
    user_id: str | None
    limit_usd: float | None
    used_usd: float
    remaining_usd: float | None
    mode: str
    exceeded: bool
    reset_at: datetime


class AIBudgetExceededError(BaseAppError):
    """Raised when a hard AI spending or token limit has been reached."""

    def __init__(
        self,
        *,
        reason_code: str,
        limit_usd: float,
        used_usd: float,
        reset_at: datetime,
    ) -> None:
        details = {
            "reason_code": reason_code,
            "message": "AI budget exceeded",
            "limit_usd": limit_usd,
            "used_usd": used_usd,
            "reset_at": reset_at.isoformat(),
        }
        super().__init__(
            "AI budget exceeded",
            details=details,
            error_code="AIBudgetExceededError",
        )

    @property
    def detail(self) -> dict[str, float | str]:
        return self.details


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _active_tokens_expr():
    return case(
        (
            AIBudgetReservation.status == "SETTLED",
            func.coalesce(AIBudgetReservation.actual_tokens, AIBudgetReservation.reserved_tokens),
        ),
        else_=AIBudgetReservation.reserved_tokens,
    )


def _active_cost_expr():
    return case(
        (
            AIBudgetReservation.status == "SETTLED",
            func.coalesce(
                AIBudgetReservation.actual_cost_usd, AIBudgetReservation.reserved_cost_usd
            ),
        ),
        else_=AIBudgetReservation.reserved_cost_usd,
    )


def _active_status_clause(now_utc: datetime):
    return or_(
        AIBudgetReservation.status.in_(("SETTLED", "OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED")),
        (AIBudgetReservation.status == "RESERVED")
        & (AIBudgetReservation.lease_expires_at > now_utc),
    )


class AIBudgetService:
    """Observes daily AI spend and enforces crash-safe durable reservations."""

    def __init__(
        self,
        settings: AIBudgetSettings | None = None,
        *,
        session_maker: async_sessionmaker[AsyncSession] | None = None,
        tier_budget_override: AssetResearchTierBudget | None = None,
        use_in_process_lock: bool = True,
    ) -> None:
        self.settings = settings or AIBudgetSettings.from_app_settings()
        self._session_maker = session_maker or async_session_maker
        self._tier_budget_override = tier_budget_override
        self._use_in_process_lock = use_in_process_lock

    async def get_daily_budget_snapshot(self, *, user_id: str | None) -> AIBudgetSnapshot:
        now = datetime.now(UTC)
        start_at = datetime(now.year, now.month, now.day, tzinfo=UTC)
        reset_at = start_at + timedelta(days=1)
        limit_usd = self.settings.global_daily_usd
        mode = _normalize_mode(self.settings.global_mode)

        async with unit_of_work() as session:
            if user_id:
                user = await session.get(User, user_id)
                if user is not None:
                    user_limit = getattr(user, "ai_budget_daily_usd", None)
                    user_mode = getattr(user, "ai_budget_mode", None)
                    if user_limit is not None:
                        limit_usd = float(user_limit)
                    if user_mode:
                        mode = _normalize_mode(str(user_mode))

            call_filters = [AICallLog.created_at >= start_at, AICallLog.created_at < reset_at]
            res_filters = [
                AIBudgetReservation.created_at >= start_at,
                AIBudgetReservation.created_at < reset_at,
                _active_status_clause(now),
            ]
            if user_id:
                call_filters.append(AICallLog.user_id == user_id)
                res_filters.append(AIBudgetReservation.user_id == user_id)

            call_sum = (
                await session.execute(
                    select(func.sum(AICallLog.estimated_cost_usd)).where(*call_filters)
                )
            ).scalar_one_or_none()
            res_sum = (
                await session.execute(select(func.sum(_active_cost_expr())).where(*res_filters))
            ).scalar_one_or_none()
            used_usd = float(call_sum or 0.0) + float(res_sum or 0.0)

        remaining_usd = None if limit_usd is None else max(float(limit_usd) - used_usd, 0.0)
        exceeded = False if limit_usd is None else used_usd >= float(limit_usd)
        return AIBudgetSnapshot(
            user_id=user_id,
            limit_usd=None if limit_usd is None else float(limit_usd),
            used_usd=used_usd,
            remaining_usd=remaining_usd,
            mode=mode,
            exceeded=exceeded,
            reset_at=reset_at,
        )

    async def ensure_budget_available(self, *, user_id: str | None) -> None:
        snapshot = await self.get_daily_budget_snapshot(user_id=user_id)
        if snapshot.limit_usd is None or snapshot.mode != "hard" or not snapshot.exceeded:
            return
        raise AIBudgetExceededError(
            reason_code="budget_exceeded",
            limit_usd=snapshot.limit_usd,
            used_usd=snapshot.used_usd,
            reset_at=snapshot.reset_at,
        )

    async def sweep_expired_reservations(
        self,
        *,
        now: datetime | None = None,
        session: AsyncSession | None = None,
    ) -> dict[str, int]:
        """Recover expired leases: undispatched -> RELEASED, dispatched -> CONSERVATIVE_CHARGED."""
        now_utc = _as_utc(now or datetime.now(UTC))
        if session is not None:
            return await self._sweep_in_session(session, now_utc=now_utc)
        async with self._session_maker() as owned_session:
            counts = await self._sweep_in_session(owned_session, now_utc=now_utc)
            await owned_session.commit()
            return counts

    @staticmethod
    async def _sweep_in_session(session: AsyncSession, *, now_utc: datetime) -> dict[str, int]:
        released_res = await session.execute(
            update(AIBudgetReservation)
            .where(
                AIBudgetReservation.status == "RESERVED",
                AIBudgetReservation.lease_expires_at <= now_utc,
                AIBudgetReservation.provider_request_dispatched_at.is_(None),
            )
            .values(status="RELEASED", updated_at=now_utc)
        )
        charged_res = await session.execute(
            update(AIBudgetReservation)
            .where(
                AIBudgetReservation.status == "RESERVED",
                AIBudgetReservation.lease_expires_at <= now_utc,
                AIBudgetReservation.provider_request_dispatched_at.is_not(None),
            )
            .values(status="OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED", updated_at=now_utc)
        )
        return {
            "released": int(getattr(released_res, "rowcount", 0) or 0),
            "conservative_charged": int(getattr(charged_res, "rowcount", 0) or 0),
        }

    async def reserve_budget(
        self,
        *,
        task_id: str,
        stage_id: str,
        agent_id: str,
        attempt_no: int = 1,
        user_id: str | None = None,
        depth_tier: str = "FAST",
        requested_tokens: int,
        requested_cost_usd: float | Decimal,
        lease_seconds: int = 90,
        now: datetime | None = None,
    ) -> BudgetReservationReceipt:
        """Atomically reserve tokens and USD across task, user-daily, and global-daily pools."""
        now_utc = _as_utc(now or datetime.now(UTC))
        start_at = datetime(now_utc.year, now_utc.month, now_utc.day, tzinfo=UTC)
        reset_at = start_at + timedelta(days=1)
        req_tokens = max(0, int(requested_tokens))
        req_cost = max(Decimal("0"), Decimal(str(requested_cost_usd))).quantize(Decimal("0.000001"))
        tier = self._tier_budget_override or AssetResearchTierBudget.for_depth(depth_tier)
        reservation_key = f"{task_id}:{stage_id}:{agent_id}:{attempt_no}"

        for retry_idx in range(8):
            try:
                async with _optional_lock(self._use_in_process_lock):
                    return await self._reserve_in_transaction(
                        reservation_key=reservation_key,
                        task_id=task_id,
                        stage_id=stage_id,
                        agent_id=agent_id,
                        attempt_no=attempt_no,
                        user_id=user_id,
                        tier=tier,
                        req_tokens=req_tokens,
                        req_cost=req_cost,
                        lease_seconds=lease_seconds,
                        now_utc=now_utc,
                        start_at=start_at,
                        reset_at=reset_at,
                    )
            except OperationalError as exc:
                if "locked" in str(exc).lower() and retry_idx < 7:
                    await asyncio.sleep(0.01 * (retry_idx + 1))
                    continue
                raise
        raise RuntimeError("RESERVATION_CONTENTION_EXHAUSTED")

    async def _reserve_in_transaction(
        self,
        *,
        reservation_key: str,
        task_id: str,
        stage_id: str,
        agent_id: str,
        attempt_no: int,
        user_id: str | None,
        tier: AssetResearchTierBudget,
        req_tokens: int,
        req_cost: Decimal,
        lease_seconds: int,
        now_utc: datetime,
        start_at: datetime,
        reset_at: datetime,
    ) -> BudgetReservationReceipt:
        async with self._session_maker() as session:
            bind = session.get_bind()
            if bind is not None and bind.dialect.name == "sqlite" and not self._use_in_process_lock:
                conn = await session.connection()
                try:
                    await conn.exec_driver_sql("BEGIN IMMEDIATE")
                except OperationalError as begin_exc:
                    if "within a transaction" in str(begin_exc).lower():
                        await conn.exec_driver_sql("COMMIT")
                        await conn.exec_driver_sql("BEGIN IMMEDIATE")
                    else:
                        raise

            await self._sweep_in_session(session, now_utc=now_utc)
            existing = (
                await session.execute(
                    select(AIBudgetReservation).where(
                        AIBudgetReservation.reservation_key == reservation_key
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return self._to_receipt(existing)

            user_daily_cost_cap = tier.user_daily_cost_usd
            if user_id:
                user_stmt = select(User).where(User.id == user_id)
                if bind is not None and bind.dialect.name != "sqlite":
                    user_stmt = user_stmt.with_for_update()
                user = (await session.execute(user_stmt)).scalar_one_or_none()
                if user is not None and getattr(user, "ai_budget_daily_usd", None) is not None:
                    user_daily_cost_cap = min(
                        user_daily_cost_cap, Decimal(str(user.ai_budget_daily_usd))
                    )

            task_tokens, task_cost = await self._sum_usage(
                session, now_utc=now_utc, extra_filters=[AIBudgetReservation.task_id == task_id]
            )
            global_tokens, global_cost = await self._sum_usage(
                session,
                now_utc=now_utc,
                extra_filters=[
                    AIBudgetReservation.created_at >= start_at,
                    AIBudgetReservation.created_at < reset_at,
                ],
            )
            if user_id:
                user_tokens, user_cost = await self._sum_usage(
                    session,
                    now_utc=now_utc,
                    extra_filters=[
                        AIBudgetReservation.user_id == user_id,
                        AIBudgetReservation.created_at >= start_at,
                        AIBudgetReservation.created_at < reset_at,
                    ],
                )
            else:
                user_tokens, user_cost = global_tokens, global_cost

            if (
                task_tokens + req_tokens > tier.per_task_tokens
                or user_tokens + req_tokens > tier.user_daily_tokens
                or global_tokens + req_tokens > tier.global_daily_tokens
            ):
                await session.rollback()
                raise AIBudgetExceededError(
                    reason_code="BUDGET_TOKENS_EXCEEDED",
                    limit_usd=float(tier.per_task_cost_usd),
                    used_usd=float(task_cost),
                    reset_at=reset_at,
                )
            for reason, used_c, limit_c in (
                ("TASK_BUDGET_EXCEEDED", task_cost, tier.per_task_cost_usd),
                ("USER_DAILY_BUDGET_EXCEEDED", user_cost, user_daily_cost_cap),
                ("GLOBAL_DAILY_BUDGET_EXCEEDED", global_cost, tier.global_daily_cost_usd),
            ):
                if used_c + req_cost > limit_c:
                    await session.rollback()
                    raise AIBudgetExceededError(
                        reason_code=reason,
                        limit_usd=float(limit_c),
                        used_usd=float(used_c),
                        reset_at=reset_at,
                    )

            record = AIBudgetReservation(
                reservation_key=reservation_key,
                user_id=user_id,
                task_id=task_id,
                stage_id=stage_id,
                agent_id=agent_id,
                attempt_no=attempt_no,
                depth_tier=tier.depth_tier,
                reserved_tokens=req_tokens,
                reserved_cost_usd=req_cost,
                status="RESERVED",
                lease_expires_at=now_utc + timedelta(seconds=max(5, int(lease_seconds))),
                created_at=now_utc,
                updated_at=now_utc,
            )
            session.add(record)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                existing_after = (
                    await session.execute(
                        select(AIBudgetReservation).where(
                            AIBudgetReservation.reservation_key == reservation_key
                        )
                    )
                ).scalar_one()
                return self._to_receipt(existing_after)
            return self._to_receipt(record)

    async def mark_provider_dispatched(
        self,
        *,
        reservation_id: str,
        provider_request_id: str | None = None,
        dispatched_at: datetime | None = None,
    ) -> None:
        """Record upstream LLM HTTP dispatch (enables conservative charge on crash/timeout)."""
        ts = _as_utc(dispatched_at or datetime.now(UTC))
        async with self._session_maker() as session:
            values: dict[str, object] = {"provider_request_dispatched_at": ts, "updated_at": ts}
            if provider_request_id is not None:
                values["provider_request_id"] = provider_request_id
            await session.execute(
                update(AIBudgetReservation)
                .where(
                    AIBudgetReservation.id == reservation_id,
                    AIBudgetReservation.status == "RESERVED",
                )
                .values(**values)
            )
            await session.commit()

    async def settle_reservation(
        self,
        *,
        reservation_id: str,
        actual_tokens: int,
        actual_cost_usd: float | Decimal,
        provider_request_id: str | None = None,
        settled_at: datetime | None = None,
    ) -> None:
        """Settle a reservation with observed token/USD usage (supports late reconciliation)."""
        ts = _as_utc(settled_at or datetime.now(UTC))
        tokens_val = max(0, int(actual_tokens))
        cost_val = max(Decimal("0"), Decimal(str(actual_cost_usd))).quantize(Decimal("0.000001"))
        async with self._session_maker() as session:
            values: dict[str, object] = {
                "actual_tokens": tokens_val,
                "actual_cost_usd": cost_val,
                "status": "SETTLED",
                "updated_at": ts,
            }
            if provider_request_id is not None:
                values["provider_request_id"] = provider_request_id
            await session.execute(
                update(AIBudgetReservation)
                .where(
                    AIBudgetReservation.id == reservation_id,
                    AIBudgetReservation.status.in_(
                        ("RESERVED", "OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED", "SETTLED")
                    ),
                )
                .values(**values)
            )
            await session.commit()

    async def release_or_conservative_charge(
        self,
        *,
        reservation_id: str,
        at: datetime | None = None,
    ) -> str:
        """Release if undispatched; charge conservatively if upstream request was dispatched."""
        ts = _as_utc(at or datetime.now(UTC))
        async with self._session_maker() as session:
            record = await session.get(AIBudgetReservation, reservation_id)
            if record is None:
                return "NOT_FOUND"
            if record.status != "RESERVED":
                return record.status
            record.status = (
                "RELEASED"
                if record.provider_request_dispatched_at is None
                else "OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED"
            )
            record.updated_at = ts
            await session.commit()
            return record.status

    @staticmethod
    async def _sum_usage(
        session: AsyncSession,
        *,
        now_utc: datetime,
        extra_filters: list[object],
    ) -> tuple[int, Decimal]:
        row = (
            await session.execute(
                select(
                    func.coalesce(func.sum(_active_tokens_expr()), 0),
                    func.coalesce(func.sum(_active_cost_expr()), 0),
                ).where(_active_status_clause(now_utc), *extra_filters)  # type: ignore[arg-type]
            )
        ).one()
        return int(row[0] or 0), Decimal(str(row[1] or 0))

    @staticmethod
    def _to_receipt(record: AIBudgetReservation) -> BudgetReservationReceipt:
        tier_raw = str(record.depth_tier or "FAST").upper()
        tier: DepthTier = (
            "DEEP" if tier_raw == "DEEP" else ("STANDARD" if tier_raw == "STANDARD" else "FAST")
        )
        return BudgetReservationReceipt(
            reservation_id=record.id,
            reservation_key=record.reservation_key,
            task_id=record.task_id,
            stage_id=record.stage_id,
            agent_id=record.agent_id,
            attempt_no=record.attempt_no,
            depth_tier=tier,
            reserved_tokens=int(record.reserved_tokens),
            reserved_cost_usd=Decimal(str(record.reserved_cost_usd)),
            status=record.status,
            lease_expires_at=_as_utc(record.lease_expires_at),
        )


def _normalize_mode(value: str) -> str:
    return "hard" if str(value or "soft").strip().lower() == "hard" else "soft"


_ = text
