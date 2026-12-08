"""Immutable evidence registry, external numeric-claim verification, and degradation contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.asset_research_parts.common import AssetType, StrictModel

DisclosureMode = Literal[
    "STANDARD_PUBLIC",
    "REGION_RESTRICTED",
    "RESEARCH_DISTRIBUTION_ONLY",
]

ClaimRole = Literal[
    "PRIMARY_METRIC",
    "AUXILIARY_METRIC",
    "DETAIL",
    "OBSERVATION",
]


class NumericClaim(StrictModel):
    """One structured quantitative assertion bound to a server-frozen evidence entry."""

    claim_id: str = Field(min_length=1, max_length=128)
    metric_code: str = Field(min_length=1, max_length=128)
    horizon_code: str | None = Field(default=None, min_length=1, max_length=64)
    value: float
    unit: str = Field(min_length=1, max_length=32)
    canonical_id: str = Field(min_length=1, max_length=512)
    as_of_at: datetime | None = None
    evidence_id: str = Field(min_length=1, max_length=256)
    claim_role: ClaimRole | None = None
    quantile_key: str | None = Field(default=None, min_length=1, max_length=16)
    stage_id: str | None = Field(default=None, min_length=1, max_length=64)
    agent_id: str | None = Field(default=None, min_length=1, max_length=64)


class SectionDegradationRecord(StrictModel):
    """Chapter-level fallback audit record emitted when an agent stage degrades."""

    section_id: str = Field(min_length=1, max_length=128)
    stage_id: str = Field(min_length=1, max_length=64)
    agent_id: str = Field(min_length=1, max_length=64)
    degraded: bool = True
    fallback_reason_code: str = Field(min_length=1, max_length=128)


class EvidenceFactRecord(StrictModel):
    """One immutable fact registered on the server before any LLM or public report assembly."""

    evidence_id: str = Field(min_length=1, max_length=256)
    evidence_kind: str = Field(min_length=1, max_length=64)
    canonical_id: str = Field(min_length=1, max_length=512)
    as_of_at: datetime
    metric_code: str | None = Field(default=None, max_length=128)
    horizon_code: str | None = Field(default=None, max_length=64)
    numeric_value: float | None = None
    unit: str | None = Field(default=None, max_length=32)
    text_value: str | None = None
    source_snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class EvidenceRegistryPayload(StrictModel):
    """Persisted snapshot of the server-built EvidenceRegistry for deterministic re-verification."""

    schema_version: Literal["evidence-registry-v2"] = "evidence-registry-v2"
    canonical_id: str = Field(min_length=1, max_length=512)
    asset_type: AssetType
    cutoff_at: datetime
    source_snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    disclosure_mode: DisclosureMode = "STANDARD_PUBLIC"
    jurisdiction_policy_version: str = Field(min_length=1, max_length=64)
    required_section_ids: list[str] = Field(default_factory=list)
    entries: dict[str, EvidenceFactRecord] = Field(default_factory=dict)
