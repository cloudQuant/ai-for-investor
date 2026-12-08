"""Schedule and approved-schedule-manifest management helpers for AssetResearchOrchestrator."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset_research import (
    AssetInstrument,
    AssetScheduleManifest,
    AssetSignalSchedule,
)
from app.schemas.asset_research import (
    ApprovedScheduleManifestCreateRequest,
    ApprovedScheduleManifestResponse,
    AssetSignalScheduleCreateRequest,
    AssetSignalScheduleUpdateRequest,
)
from app.services.asset_research import task_leases
from app.services.asset_research.data import canonical_json_hash
from app.services.asset_research.orchestrator_payload import (
    AssetResearchOrchestrationError,
)
from app.services.asset_research.orchestrator_payload import (
    run_payload as _run_payload,
)
from app.services.asset_research.orchestrator_payload import (
    schedule_payload as _schedule_payload,
)
from app.services.asset_research.schedule_policy import (
    AssetSchedulePolicyError,
    next_schedule_fire,
    validate_schedule_contract,
)

_SYSTEM_SCHEDULE_OWNER_SCOPES = frozenset({"PUBLIC_SHADOW", "ADMIN_EVAL"})
_as_utc = task_leases.as_utc


@dataclass(frozen=True, slots=True)
class _FrozenScheduleRun:
    """The immutable schedule contract consumed by one run or retry."""

    scheduled_fire_at: datetime
    cutoff_at: datetime
    schedule_version: int
    cutoff_policy_version: str
    schedule_config: dict[str, Any]
    horizon_code: str
    horizon_spec: dict[str, Any]
    cutoff_policy: str
    retry_of_run_id: str | None = None
    attempt_number: int = 1


class _AssetResearchScheduleMixin:
    """Schedule CRUD, manifest control plane, and contract validation mixin."""

    CUTOFF_POLICY_VERSION: str
    db: AsyncSession

    def _orchestrator_now(self) -> datetime:
        raise NotImplementedError

    async def require_research_capability(self, asset_type: str) -> None:
        raise NotImplementedError

    async def _current_instrument(
        self, *, canonical_id: str, asset_type: str, effective_at: datetime | None = None
    ) -> AssetInstrument:
        raise NotImplementedError

    @staticmethod
    def _normalized_idempotency_key(idempotency_key: str | None) -> str | None:
        raise NotImplementedError

    async def create_schedule(
        self,
        *,
        user_id: str,
        request: AssetSignalScheduleCreateRequest,
        idempotency_key: str | None = None,
    ) -> AssetSignalSchedule:
        """Create one single-asset, research-only shadow schedule."""
        self._validate_schedule_request(request)
        normalized_key = self._normalized_idempotency_key(idempotency_key)
        request_hash = canonical_json_hash(request.model_dump(mode="json"))
        if normalized_key is not None:
            existing = await self._schedule_by_idempotency_key(
                user_id=user_id,
                idempotency_key=normalized_key,
            )
            if existing is not None:
                if existing.idempotency_request_hash != request_hash:
                    raise AssetResearchOrchestrationError("IDEMPOTENCY_CONFLICT")
                return existing
        await self.require_research_capability(request.asset_type)
        instrument = await self._current_instrument(
            canonical_id=request.canonical_id,
            asset_type=request.asset_type,
        )
        now = self._orchestrator_now()
        schedule = AssetSignalSchedule(
            owner_scope="USER",
            user_id=user_id,
            instrument_id=instrument.id,
            asset_type=request.asset_type,
            canonical_id=instrument.canonical_id,
            identity_version=instrument.metadata_version,
            horizon_code=request.horizon_code,
            horizon_spec_json=request.horizon_spec.model_dump(mode="json"),
            position_context="UNKNOWN",
            position_context_snapshot_id=None,
            cron_expression=request.cron_expression,
            timezone=request.timezone,
            cutoff_policy=request.cutoff_policy,
            cutoff_policy_version=self.CUTOFF_POLICY_VERSION,
            misfire_policy=request.misfire_policy,
            schedule_version=1,
            enabled=True,
            next_run_at=next_schedule_fire(cutoff_policy=request.cutoff_policy, after=now),
            idempotency_key=normalized_key,
            idempotency_request_hash=request_hash if normalized_key is not None else None,
        )
        self.db.add(schedule)
        await self.db.flush()
        return schedule

    async def create_approved_schedule_manifest(
        self,
        *,
        actor_id: str,
        request: ApprovedScheduleManifestCreateRequest,
        idempotency_key: str | None = None,
    ) -> AssetScheduleManifest:
        """Expand an approved static set into exact system-owned schedules.

        This is deliberately a configuration-time operation.  Every entry is
        individually validated against the currently approved source
        capability and exact master-data identity before any manifest or
        schedule row is written.  It never discovers a universe at runtime.
        """
        request_hash = canonical_json_hash(request.model_dump(mode="json"))
        normalized_key = self._normalized_idempotency_key(idempotency_key)
        if normalized_key is not None:
            existing_for_key = (
                await self.db.execute(
                    select(AssetScheduleManifest).where(
                        AssetScheduleManifest.approved_by == actor_id,
                        AssetScheduleManifest.idempotency_key == normalized_key,
                    )
                )
            ).scalar_one_or_none()
            if existing_for_key is not None:
                if existing_for_key.idempotency_request_hash != request_hash:
                    raise AssetResearchOrchestrationError("IDEMPOTENCY_CONFLICT")
                return existing_for_key
        existing = (
            await self.db.execute(
                select(AssetScheduleManifest).where(
                    AssetScheduleManifest.manifest_key == request.manifest_key,
                    AssetScheduleManifest.manifest_version == request.manifest_version,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            if existing.content_hash != request_hash:
                raise AssetResearchOrchestrationError("SCHEDULE_MANIFEST_VERSION_CONFLICT")
            return existing

        active_manifest = (
            await self.db.execute(
                select(AssetScheduleManifest).where(
                    AssetScheduleManifest.manifest_key == request.manifest_key,
                    AssetScheduleManifest.status == "ACTIVE",
                )
            )
        ).scalar_one_or_none()
        if active_manifest is not None:
            raise AssetResearchOrchestrationError("SCHEDULE_MANIFEST_ACTIVE_EXISTS")

        resolved_entries: list[
            tuple[str, AssetSignalScheduleCreateRequest, AssetInstrument, str]
        ] = []
        target_keys: set[str] = set()
        for entry in request.entries:
            self._validate_schedule_request(entry.schedule)
            await self.require_research_capability(entry.schedule.asset_type)
            instrument = await self._current_instrument(
                canonical_id=entry.schedule.canonical_id,
                asset_type=entry.schedule.asset_type,
            )
            target_key = self._system_schedule_target_key(
                owner_scope=request.owner_scope,
                request=entry.schedule,
                instrument=instrument,
            )
            if target_key in target_keys:
                raise AssetResearchOrchestrationError("SCHEDULE_MANIFEST_TARGET_DUPLICATE")
            target_keys.add(target_key)
            resolved_entries.append((entry.entry_key, entry.schedule, instrument, target_key))

        existing_target = (
            await self.db.execute(
                select(AssetSignalSchedule.id).where(
                    AssetSignalSchedule.system_target_key.in_(target_keys)
                )
            )
        ).first()
        if existing_target is not None:
            raise AssetResearchOrchestrationError("SCHEDULE_MANIFEST_TARGET_ACTIVE")

        manifest = AssetScheduleManifest(
            manifest_key=request.manifest_key,
            manifest_version=request.manifest_version,
            owner_scope=request.owner_scope,
            approval_reference=request.approval_reference,
            evidence_uri=request.evidence_uri,
            evidence_content_hash=request.evidence_content_hash,
            content_hash=request_hash,
            approved_by=actor_id,
            approved_at=self._orchestrator_now(),
            status="ACTIVE",
            idempotency_key=normalized_key,
            idempotency_request_hash=request_hash if normalized_key is not None else None,
            retirement_reason_codes_json=[],
        )
        self.db.add(manifest)
        await self.db.flush()
        for entry_key, schedule_request, instrument, target_key in resolved_entries:
            self.db.add(
                AssetSignalSchedule(
                    owner_scope=request.owner_scope,
                    user_id=None,
                    approved_manifest_id=manifest.id,
                    manifest_entry_key=entry_key,
                    manifest_content_hash=manifest.content_hash,
                    system_target_key=target_key,
                    instrument_id=instrument.id,
                    asset_type=schedule_request.asset_type,
                    canonical_id=instrument.canonical_id,
                    identity_version=instrument.metadata_version,
                    horizon_code=schedule_request.horizon_code,
                    horizon_spec_json=schedule_request.horizon_spec.model_dump(mode="json"),
                    position_context="UNKNOWN",
                    position_context_snapshot_id=None,
                    cron_expression=schedule_request.cron_expression,
                    timezone=schedule_request.timezone,
                    cutoff_policy=schedule_request.cutoff_policy,
                    cutoff_policy_version=self.CUTOFF_POLICY_VERSION,
                    misfire_policy=schedule_request.misfire_policy,
                    schedule_version=1,
                    enabled=True,
                    next_run_at=next_schedule_fire(
                        cutoff_policy=schedule_request.cutoff_policy,
                        after=self._orchestrator_now(),
                    ),
                )
            )
        await self.db.flush()
        return manifest

    async def retire_approved_schedule_manifest(
        self,
        *,
        actor_id: str,
        manifest_id: str,
        reason_codes: list[str],
    ) -> AssetScheduleManifest:
        """Retire a manifest without rewriting its historical schedules or runs."""
        manifest = await self.db.get(AssetScheduleManifest, manifest_id)
        if manifest is None:
            raise AssetResearchOrchestrationError("SCHEDULE_MANIFEST_NOT_FOUND")
        if manifest.status == "RETIRED":
            return manifest
        schedules = list(
            (
                await self.db.execute(
                    select(AssetSignalSchedule).where(
                        AssetSignalSchedule.approved_manifest_id == manifest.id
                    )
                )
            ).scalars()
        )
        if any(schedule.lease_token is not None for schedule in schedules):
            raise AssetResearchOrchestrationError("SCHEDULE_MANIFEST_LEASE_ACTIVE")
        if any(schedule.retry_of_run_id is not None for schedule in schedules):
            raise AssetResearchOrchestrationError("SCHEDULE_MANIFEST_RETRY_PENDING")

        retired_at = self._orchestrator_now()
        for schedule in schedules:
            schedule.enabled = False
            schedule.next_run_at = None
            schedule.system_target_key = None
            schedule.schedule_version += 1
        manifest.status = "RETIRED"
        manifest.retired_by = actor_id
        manifest.retired_at = retired_at
        manifest.retirement_reason_codes_json = list(reason_codes)
        await self.db.flush()
        return manifest

    async def get_approved_schedule_manifest(
        self, *, manifest_id: str
    ) -> AssetScheduleManifest | None:
        """Load one immutable control-plane record for an admin-only endpoint."""
        return await self.db.get(AssetScheduleManifest, manifest_id)

    async def list_approved_schedule_manifests(
        self, *, limit: int = 100
    ) -> list[AssetScheduleManifest]:
        """List auditable manifest versions, never reconstructing a universe."""
        stmt = (
            select(AssetScheduleManifest)
            .order_by(desc(AssetScheduleManifest.approved_at), desc(AssetScheduleManifest.id))
            .limit(max(1, min(limit, 100)))
        )
        return list((await self.db.execute(stmt)).scalars())

    async def schedule_manifest_payload(
        self, manifest: AssetScheduleManifest
    ) -> ApprovedScheduleManifestResponse:
        """Serialize control-plane metadata and its explicitly persisted schedules."""
        return (await self.schedule_manifest_payloads([manifest]))[0]

    async def schedule_manifest_payloads(
        self, manifests: list[AssetScheduleManifest]
    ) -> list[ApprovedScheduleManifestResponse]:
        """Batch-serialize manifests with a single schedule query to avoid N+1 queries."""
        manifest_ids = [manifest.id for manifest in manifests]
        if not manifest_ids:
            return []
        schedules_stmt = (
            select(AssetSignalSchedule)
            .where(AssetSignalSchedule.approved_manifest_id.in_(manifest_ids))
            .order_by(AssetSignalSchedule.manifest_entry_key, AssetSignalSchedule.id)
        )
        grouped: dict[str, list[AssetSignalSchedule]] = {}
        for schedule in (await self.db.execute(schedules_stmt)).scalars():
            if schedule.approved_manifest_id:
                grouped.setdefault(schedule.approved_manifest_id, []).append(schedule)
        return [
            ApprovedScheduleManifestResponse(
                manifest_id=manifest.id,
                manifest_key=manifest.manifest_key,
                manifest_version=manifest.manifest_version,
                owner_scope=manifest.owner_scope,
                approval_reference=manifest.approval_reference,
                evidence_uri=manifest.evidence_uri,
                evidence_content_hash=manifest.evidence_content_hash,
                content_hash=manifest.content_hash,
                approved_by=manifest.approved_by,
                approved_at=manifest.approved_at,
                status=manifest.status,
                retired_by=manifest.retired_by,
                retired_at=manifest.retired_at,
                retirement_reason_codes=list(manifest.retirement_reason_codes_json or []),
                schedules=[self.schedule_payload(s) for s in grouped.get(manifest.id, [])],
            )
            for manifest in manifests
        ]

    async def update_schedule(
        self,
        *,
        user_id: str,
        schedule_id: str,
        request: AssetSignalScheduleUpdateRequest,
    ) -> AssetSignalSchedule:
        """Version a future schedule config without rewriting any existing run."""
        schedule = await self._owned_schedule(user_id=user_id, schedule_id=schedule_id)
        if schedule is None:
            raise AssetResearchOrchestrationError("SCHEDULE_NOT_FOUND")
        now = self._orchestrator_now()
        if schedule.lease_expires_at is not None and _as_utc(schedule.lease_expires_at) > now:
            raise AssetResearchOrchestrationError("SCHEDULE_LEASE_ACTIVE")
        if schedule.retry_of_run_id is not None:
            raise AssetResearchOrchestrationError("SCHEDULE_RETRY_PENDING")
        changes = request.model_dump(exclude_none=True, mode="json")
        if "cron_expression" in changes:
            self._validate_cron(str(changes["cron_expression"]))
        if "timezone" in changes:
            self._validate_timezone(str(changes["timezone"]))
        if {"cron_expression", "timezone", "cutoff_policy"} & changes.keys():
            self._validate_schedule_contract_values(
                asset_type=schedule.asset_type,
                cron_expression=str(changes.get("cron_expression", schedule.cron_expression)),
                timezone_name=str(changes.get("timezone", schedule.timezone)),
                cutoff_policy=str(changes.get("cutoff_policy", schedule.cutoff_policy)),
            )
        if changes.get("enabled") is True:
            await self.require_research_capability(schedule.asset_type)
            current_instrument = await self._current_instrument(
                canonical_id=schedule.canonical_id,
                asset_type=schedule.asset_type,
            )
            if (
                current_instrument.id != schedule.instrument_id
                or current_instrument.metadata_version != schedule.identity_version
            ):
                raise AssetResearchOrchestrationError("INSTRUMENT_VERSION_STALE")
        for name, value in changes.items():
            if name == "horizon_spec":
                schedule.horizon_spec_json = value
            else:
                setattr(schedule, name, value)
        schedule.schedule_version += 1
        schedule.cutoff_policy_version = self.CUTOFF_POLICY_VERSION
        schedule.next_run_at = (
            next_schedule_fire(cutoff_policy=schedule.cutoff_policy, after=self._orchestrator_now())
            if schedule.enabled
            else None
        )
        await self.db.flush()
        return schedule

    async def list_schedules(self, *, user_id: str, limit: int = 100) -> list[AssetSignalSchedule]:
        """List only schedules owned by the authenticated user."""
        return list(
            (
                await self.db.execute(
                    select(AssetSignalSchedule)
                    .where(
                        AssetSignalSchedule.owner_scope == "USER",
                        AssetSignalSchedule.user_id == user_id,
                    )
                    .order_by(desc(AssetSignalSchedule.updated_at), desc(AssetSignalSchedule.id))
                    .limit(max(1, min(limit, 100)))
                )
            ).scalars()
        )

    schedule_payload = staticmethod(_schedule_payload)
    run_payload = staticmethod(_run_payload)

    async def _schedule_by_idempotency_key(
        self, *, user_id: str, idempotency_key: str
    ) -> AssetSignalSchedule | None:
        return (
            await self.db.execute(
                select(AssetSignalSchedule).where(
                    AssetSignalSchedule.owner_scope == "USER",
                    AssetSignalSchedule.user_id == user_id,
                    AssetSignalSchedule.idempotency_key == idempotency_key,
                )
            )
        ).scalar_one_or_none()

    async def _owned_schedule(
        self, *, user_id: str, schedule_id: str
    ) -> AssetSignalSchedule | None:
        return (
            await self.db.execute(
                select(AssetSignalSchedule).where(
                    AssetSignalSchedule.id == schedule_id,
                    AssetSignalSchedule.owner_scope == "USER",
                    AssetSignalSchedule.user_id == user_id,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    def _validate_schedule_owner(schedule: AssetSignalSchedule) -> None:
        """Defend the worker path if an invalid legacy row bypassed DB checks."""
        if schedule.owner_scope == "USER" and schedule.user_id is not None:
            return
        if schedule.owner_scope in _SYSTEM_SCHEDULE_OWNER_SCOPES and schedule.user_id is None:
            return
        raise AssetResearchOrchestrationError("SCHEDULE_OWNER_INVALID")

    async def _validate_system_schedule_manifest(self, schedule: AssetSignalSchedule) -> None:
        """Reject an orphaned, retired, or changed system schedule before collection."""
        if schedule.owner_scope == "USER":
            return
        if (
            schedule.approved_manifest_id is None
            or schedule.manifest_entry_key is None
            or schedule.manifest_content_hash is None
            or schedule.system_target_key is None
        ):
            raise AssetResearchOrchestrationError("SCHEDULE_MANIFEST_STALE")
        manifest = await self.db.get(AssetScheduleManifest, schedule.approved_manifest_id)
        if (
            manifest is None
            or manifest.status != "ACTIVE"
            or manifest.owner_scope != schedule.owner_scope
            or manifest.content_hash != schedule.manifest_content_hash
        ):
            raise AssetResearchOrchestrationError("SCHEDULE_MANIFEST_STALE")

    @staticmethod
    def _validate_frozen_system_manifest(
        *, schedule: AssetSignalSchedule, frozen: _FrozenScheduleRun
    ) -> None:
        """Keep a retry bound to the exact manifest facts that produced its run."""
        if schedule.owner_scope == "USER":
            return
        config = frozen.schedule_config
        if (
            config.get("approved_manifest_id") != schedule.approved_manifest_id
            or config.get("manifest_entry_key") != schedule.manifest_entry_key
            or config.get("manifest_content_hash") != schedule.manifest_content_hash
        ):
            raise AssetResearchOrchestrationError("SCHEDULE_RETRY_INVALID")

    @staticmethod
    def _system_schedule_target_key(
        *,
        owner_scope: str,
        request: AssetSignalScheduleCreateRequest,
        instrument: AssetInstrument,
    ) -> str:
        """Make duplicate active targets impossible without doing market scans."""
        return canonical_json_hash(
            {
                "owner_scope": owner_scope,
                "asset_type": request.asset_type,
                "canonical_id": instrument.canonical_id,
                "identity_version": instrument.metadata_version,
                "horizon_code": request.horizon_code,
                "horizon_spec": request.horizon_spec.model_dump(mode="json"),
                "cron_expression": request.cron_expression,
                "timezone": request.timezone,
                "cutoff_policy": request.cutoff_policy,
            }
        )

    @staticmethod
    def _validate_cron(cron_expression: str) -> None:
        fields = cron_expression.split()
        if len(fields) != 5 or any(not field.strip() for field in fields):
            raise AssetResearchOrchestrationError("SCHEDULE_CRON_INVALID")

    @staticmethod
    def _validate_timezone(timezone_name: str) -> None:
        try:
            ZoneInfo(timezone_name)
        except ZoneInfoNotFoundError as exc:
            raise AssetResearchOrchestrationError("SCHEDULE_TIMEZONE_INVALID") from exc

    @classmethod
    def _validate_schedule_request(cls, request: AssetSignalScheduleCreateRequest) -> None:
        cls._validate_cron(request.cron_expression)
        cls._validate_timezone(request.timezone)
        cls._validate_schedule_contract_values(
            asset_type=request.asset_type,
            cron_expression=request.cron_expression,
            timezone_name=request.timezone,
            cutoff_policy=request.cutoff_policy,
        )

    @staticmethod
    def _validate_schedule_contract_values(
        *,
        asset_type: str,
        cron_expression: str,
        timezone_name: str,
        cutoff_policy: str,
    ) -> None:
        try:
            validate_schedule_contract(
                asset_type=asset_type,  # type: ignore[arg-type]
                cron_expression=cron_expression,
                timezone_name=timezone_name,
                cutoff_policy=cutoff_policy,
            )
        except AssetSchedulePolicyError as exc:
            raise AssetResearchOrchestrationError(exc.code) from exc
