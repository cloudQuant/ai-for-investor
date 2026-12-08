"""Model governance, instrument catalog requests, and schedule control-plane contracts."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.asset_research_parts.common import (
    AssetType,
    IdentityLevel,
    ModelStatus,
    PositionContext,
    PublicAssetType,
    RunStatus,
    ScheduleManifestOwnerScope,
    ScheduleManifestStatus,
    StrictModel,
)
from app.schemas.asset_research_parts.decisions import ResearchDecision
from app.schemas.asset_research_parts.identities import HorizonSpec


class AssetAdminSignalCandidateResponse(StrictModel):
    """Restricted shadow candidate payload for a system-owned evaluation record."""

    prediction_id: str
    owner_scope: Literal["PUBLIC_SHADOW", "ADMIN_EVAL"]
    asset_type: AssetType
    canonical_id: str
    as_of_at: datetime
    horizon_code: str
    candidate_decision: ResearchDecision


class AssetModelScopeResponse(StrictModel):
    """Read-only model-scope projection with its independently verifiable boundary."""

    registry_id: str
    promotion_scope_key: str = Field(pattern=r"^[0-9a-f]{64}$")
    promotion_scope_type: str
    asset_type: AssetType
    instrument_class: str
    canonical_id_scope: str | None = None
    venue_scope: str | None = None
    product_type_scope: str | None = None
    scope_parameters: object
    scope_verified: bool
    signal_head: str
    horizon_code: str
    head_spec_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    target_spec_version: str
    scoreability_rule_version: str
    baseline_version: str
    policy_version: str
    model_version: str
    probability_artifact_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    calibration_version: str
    calibration_artifact_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    training_cutoff_at: datetime
    status: ModelStatus
    metrics: object
    approvals: object
    evidence_uri: str | None = None
    evidence_content_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    approved_at: datetime | None = None
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    created_at: datetime


class AssetModelStatusEventResponse(StrictModel):
    """One immutable transition fact emitted alongside a model-scope projection."""

    event_id: str
    registry_id: str
    from_status: ModelStatus
    to_status: ModelStatus
    reason_codes: list[str] = Field(default_factory=list)
    metrics_snapshot: object
    evidence_uri: str | None = None
    evidence_content_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    actor_id: str | None = None
    created_at: datetime


class AssetModelStatusTransitionRequest(StrictModel):
    """A status-only request; metrics, scope and evidence stay immutable server facts."""

    to_status: ModelStatus
    reason_codes: list[str] = Field(min_length=1, max_length=20)

    @field_validator("reason_codes")
    @classmethod
    def require_distinct_reason_codes(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value or len(value) > 128 for value in normalized):
            raise ValueError("reason_codes must contain non-empty values up to 128 characters")
        if len(normalized) != len(set(normalized)):
            raise ValueError("reason_codes must be distinct")
        return normalized


class AssetModelStatusTransitionResponse(StrictModel):
    """The latest status projection and the append-only event that produced it."""

    model_scope: AssetModelScopeResponse
    event: AssetModelStatusEventResponse


class AssetModelCardResponse(StrictModel):
    """Read-only model-card projection generated from immutable registry facts."""

    registry_id: str
    model_name: str
    head_spec_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    owner: str
    evaluation_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    model_card_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    limitations: list[str] = Field(default_factory=list)
    failure_modes: list[str] = Field(default_factory=list)


class InstrumentSearchRequest(StrictModel):
    asset_type: PublicAssetType
    query: str = Field(min_length=1, max_length=128)
    venue: str | None = Field(default=None, max_length=128)
    identity_level: IdentityLevel | None = None
    limit: int = Field(default=20, ge=1, le=100)


class InstrumentResolveRequest(StrictModel):
    asset_type: PublicAssetType
    query: str = Field(min_length=1, max_length=128)
    venue: str | None = Field(default=None, max_length=128)
    canonical_id: str | None = Field(default=None, min_length=3, max_length=512)
    identity_level: IdentityLevel | None = None


class PositionContextCreateRequest(StrictModel):
    canonical_id: str = Field(min_length=3, max_length=512)
    position_context: PositionContext
    long_quantity: Decimal = Field(default=Decimal("0"), ge=0)
    short_quantity: Decimal = Field(default=Decimal("0"), ge=0)
    as_of_at: datetime
    expires_at: datetime | None = None


class PositionContextSnapshotResponse(StrictModel):
    """Public metadata for a user-declared context, without account details."""

    snapshot_id: str
    asset_type: AssetType
    canonical_id: str
    identity_version: str
    position_context: PositionContext
    long_quantity: Decimal
    short_quantity: Decimal
    as_of_at: datetime
    available_at: datetime
    expires_at: datetime | None = None
    source_type: str
    account_connected: Literal[False] = False
    content_hash: str


class AssetAnalysisCreateRequest(StrictModel):
    asset_type: PublicAssetType
    canonical_id: str = Field(min_length=3, max_length=512)
    horizon_code: str = Field(default="standard", min_length=1, max_length=64)
    position_context: PositionContext = "UNKNOWN"
    position_context_snapshot_id: str | None = None
    request_options: dict[str, Any] = Field(default_factory=dict)


class AssetSignalScheduleCreateRequest(StrictModel):
    """One confirmed asset schedule; v1 deliberately has no account context."""

    asset_type: PublicAssetType
    canonical_id: str = Field(min_length=3, max_length=512)
    horizon_code: str = Field(default="standard", min_length=1, max_length=64)
    horizon_spec: HorizonSpec = Field(default_factory=HorizonSpec)
    cron_expression: str = Field(min_length=9, max_length=128)
    timezone: str = Field(min_length=1, max_length=64)
    cutoff_policy: str = Field(min_length=1, max_length=128)
    misfire_policy: Literal["SKIP", "RUN_ONCE", "BACKFILL"] = "SKIP"


class AssetSignalScheduleUpdateRequest(StrictModel):
    """Only future schedule configuration can change; historical runs are frozen."""

    horizon_code: str | None = Field(default=None, min_length=1, max_length=64)
    horizon_spec: HorizonSpec | None = None
    cron_expression: str | None = Field(default=None, min_length=9, max_length=128)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    cutoff_policy: str | None = Field(default=None, min_length=1, max_length=128)
    misfire_policy: Literal["SKIP", "RUN_ONCE", "BACKFILL"] | None = None
    enabled: bool | None = None

    @model_validator(mode="after")
    def require_mutation(self) -> AssetSignalScheduleUpdateRequest:
        if all(value is None for value in self.model_dump().values()):
            raise ValueError("at least one future schedule field is required")
        return self


class AssetSignalScheduleResponse(StrictModel):
    schedule_id: str
    asset_type: AssetType
    canonical_id: str
    identity_version: str
    horizon_code: str
    horizon_spec: HorizonSpec
    position_context: Literal["UNKNOWN"] = "UNKNOWN"
    cron_expression: str
    timezone: str
    cutoff_policy: str
    cutoff_policy_version: str
    misfire_policy: Literal["SKIP", "RUN_ONCE", "BACKFILL"]
    schedule_version: int = Field(ge=1)
    enabled: bool
    next_run_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class AssetSignalScheduleListResponse(StrictModel):
    items: list[AssetSignalScheduleResponse] = Field(default_factory=list)


class ApprovedScheduleManifestEntry(StrictModel):
    """One explicit, already-resolved target in an approved static manifest."""

    entry_key: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    )
    schedule: AssetSignalScheduleCreateRequest


class ApprovedScheduleManifestCreateRequest(StrictModel):
    """Immutable configuration evidence for bounded system shadow schedules."""

    manifest_key: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    )
    manifest_version: str = Field(min_length=1, max_length=64)
    owner_scope: ScheduleManifestOwnerScope
    approval_reference: str = Field(min_length=1, max_length=512)
    evidence_uri: str = Field(min_length=1, max_length=2048)
    evidence_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    entries: list[ApprovedScheduleManifestEntry] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def require_unique_entry_keys(self) -> ApprovedScheduleManifestCreateRequest:
        entry_keys = [entry.entry_key for entry in self.entries]
        if len(entry_keys) != len(set(entry_keys)):
            raise ValueError("manifest entry_key values must be unique")
        return self


class ApprovedScheduleManifestRetireRequest(StrictModel):
    """An explicit, durable reason for taking a system manifest out of service."""

    reason_codes: list[str] = Field(min_length=1, max_length=20)

    @field_validator("reason_codes")
    @classmethod
    def require_distinct_reason_codes(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value or len(value) > 128 for value in normalized):
            raise ValueError("reason_codes must contain non-empty values up to 128 characters")
        if len(normalized) != len(set(normalized)):
            raise ValueError("reason_codes must be distinct")
        return normalized


class ApprovedScheduleManifestResponse(StrictModel):
    """Public control-plane metadata; it never exposes raw market payloads."""

    manifest_id: str
    manifest_key: str
    manifest_version: str
    owner_scope: ScheduleManifestOwnerScope
    approval_reference: str
    evidence_uri: str
    evidence_content_hash: str
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    approved_by: str
    approved_at: datetime
    status: ScheduleManifestStatus
    retired_by: str | None = None
    retired_at: datetime | None = None
    retirement_reason_codes: list[str] = Field(default_factory=list)
    schedules: list[AssetSignalScheduleResponse] = Field(default_factory=list)


class AssetSignalRunResponse(StrictModel):
    run_id: str
    status: RunStatus
    schedule_id: str | None = None
    task_id: str | None = None
    asset_type: AssetType
    as_of_at: datetime
    cutoff_at: datetime
    counts: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    completed_at: datetime | None = None
