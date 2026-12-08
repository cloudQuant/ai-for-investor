"""Snapshots, task/report API responses, signal scorecards, and stock compatibility contracts."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field

from app.schemas.asset_research_parts.claims import NumericClaim
from app.schemas.asset_research_parts.common import (
    Actionability,
    AssetType,
    MarketView,
    MaturityReason,
    NormalizedDirection,
    OutcomeStatus,
    PositionContext,
    PublicAssetType,
    QualityStatus,
    Recommendation,
    StrictModel,
    TaskStatus,
    VisibleOwnerScope,
)
from app.schemas.asset_research_parts.decisions import ResearchDecision
from app.schemas.asset_research_parts.forecasts import PublicTermForecastResponse
from app.schemas.asset_research_parts.identities import InstrumentIdentity


class RawObservation(StrictModel):
    """One source field with the four timestamps required for PIT replay."""

    value: Any = None
    source_id: str | None = Field(default=None, min_length=1, max_length=128)
    observed_at: datetime | None = None
    published_at: datetime | None = None
    available_at: datetime | None = None
    retrieved_at: datetime
    license_tag: str | None = Field(default=None, min_length=1, max_length=64)
    missing_reason: str | None = Field(default=None, min_length=1, max_length=128)


class RawAssetSnapshot(StrictModel):
    """Unfiltered source state retained before quality gating can reject it."""

    identity: InstrumentIdentity
    cutoff_at: datetime
    retrieved_at: datetime
    raw_schema_version: str = Field(min_length=1, max_length=64)
    raw_fields: dict[str, Any] = Field(default_factory=dict)
    history_rows: list[dict[str, Any]] = Field(default_factory=list)
    observations: dict[str, RawObservation] = Field(default_factory=dict)
    source_manifest: dict[str, Any] = Field(default_factory=dict)
    license_tags: list[str] = Field(default_factory=list)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class QualityAssessment(StrictModel):
    status: QualityStatus
    reason_codes: list[str] = Field(default_factory=list)
    checks: dict[str, bool | str | int | float | None] = Field(default_factory=dict)


class EligibleAssetSnapshot(StrictModel):
    """A narrowed snapshot which only exists after a quality gate passes."""

    raw_snapshot: RawAssetSnapshot
    quality: QualityAssessment


class FeatureSet(StrictModel):
    feature_version: str = Field(min_length=1, max_length=64)
    values: dict[str, float | int | str | None] = Field(default_factory=dict)


class ReportSection(StrictModel):
    section_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=255)
    markdown: str
    evidence_ids: list[str] = Field(default_factory=list)
    claims: list[NumericClaim] = Field(default_factory=list)


class OutcomeEvaluation(StrictModel):
    outcome_kind: str = Field(min_length=1, max_length=128)
    head_spec_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    horizon_code: str = Field(min_length=1, max_length=64)
    evaluator_version: str = Field(min_length=1, max_length=64)
    status: OutcomeStatus
    maturity_reason: MaturityReason | None = None
    maturity_at: datetime | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    reason_codes: list[str] = Field(default_factory=list)


class AssetAnalysisTaskResponse(StrictModel):
    task_id: str
    status: TaskStatus
    asset_type: AssetType
    canonical_id: str
    progress: int = Field(ge=0, le=100)
    message: str | None = None
    error_code: str | None = None
    report_id: str | None = None
    prediction_id: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class AssetAnalysisResultResponse(StrictModel):
    task_id: str
    status: TaskStatus
    report_id: str | None = None
    prediction_id: str | None = None
    published_decision: ResearchDecision | None = None
    report: dict[str, Any] | None = None
    term_forecasts: list[PublicTermForecastResponse] = Field(default_factory=list)


class AssetResearchReportResponse(StrictModel):
    report_id: str
    task_id: str
    prediction_id: str | None = None
    report: dict[str, Any]
    rendered_markdown: str
    content_hash: str
    created_at: datetime


class AssetAnalysisExportCreateRequest(StrictModel):
    format: Literal["MARKDOWN", "PDF"] = "MARKDOWN"


class AssetAnalysisExportResponse(StrictModel):
    export_id: str
    report_id: str
    format: Literal["MARKDOWN", "PDF"]
    status: Literal["QUEUED", "SUCCEEDED", "FAILED"]
    content_hash: str | None = None
    error_code: str | None = None
    download_url: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class AssetReportPublicationCreateRequest(StrictModel):
    target_type: Literal["KNOWLEDGE_BASE", "WORKSPACE"]
    target_ref: str = Field(min_length=1, max_length=256)
    title: str | None = Field(default=None, min_length=1, max_length=500)


class AssetReportPublicationResponse(StrictModel):
    publication_id: str
    report_id: str
    target_type: Literal["KNOWLEDGE_BASE", "WORKSPACE"]
    target_ref: str
    status: Literal["QUEUED", "SUCCEEDED", "FAILED"]
    external_ref: str | None = None
    content_hash: str | None = None
    error_code: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class SignalSummaryResponse(StrictModel):
    asset_type: AssetType
    canonical_id: str
    head_spec_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    available_head_spec_hashes: list[str] = Field(default_factory=list)
    cohort_selection_required: bool = False
    total_generated_count: int = Field(ge=0)
    excluded_prediction_count: int = Field(ge=0)
    generated_count: int = Field(ge=0)
    scorable_count: int = Field(ge=0)
    actioned_generated_count: int = Field(ge=0)
    actioned_scorable_count: int = Field(ge=0)
    actioned_success_count: int = Field(ge=0)
    actioned_success_rate: float | None = Field(default=None, ge=0, le=1)
    coverage_rate: float | None = Field(default=None, ge=0, le=1)
    maturity_rate: float | None = Field(default=None, ge=0, le=1)
    brier_score: float | None = Field(default=None, ge=0)
    brier_skill_score: float | None = None
    average_net_return: float | None = None
    max_drawdown: float | None = Field(default=None, le=0)
    calibration_bins: list[dict[str, float | int]] = Field(default_factory=list)
    action_breakdown: list[dict[str, Any]] = Field(default_factory=list)


class AssetSignalHistoryItem(StrictModel):
    prediction_id: str
    owner_scope: VisibleOwnerScope
    asset_type: AssetType
    canonical_id: str
    as_of_at: datetime
    horizon_code: str
    position_context: PositionContext
    actionability: Actionability
    quality_status: QualityStatus
    published_decision: ResearchDecision
    created_at: datetime


class AssetSignalHistoryResponse(StrictModel):
    items: list[AssetSignalHistoryItem] = Field(default_factory=list)
    next_cursor: str | None = None


class AssetSignalEvidenceSourceResponse(StrictModel):
    """Whitelisted provenance fields safe to return for a published prediction."""

    source_id: str | None = None
    provider: str | None = None
    license_status: str | None = None
    source_registry_status: str | None = None
    observed_at: datetime | None = None
    available_at: datetime | None = None
    retrieved_at: datetime | None = None
    capabilities: list[str] = Field(default_factory=list)
    allowed_uses: list[str] = Field(default_factory=list)


class AssetSignalEvidenceVersionsResponse(StrictModel):
    """Frozen version identifiers needed to reproduce a published result."""

    feature_version: str | None = None
    policy_version: str | None = None
    model_version: str | None = None
    calibration_version: str | None = None
    capability_version: str | None = None
    compliance_policy_version: str | None = None
    cutoff_policy_version: str | None = None
    head_spec_set_hash: str | None = None


class AssetSignalEvidenceResponse(StrictModel):
    """Redacted evidence manifest; raw source payloads and candidate decisions are excluded."""

    prediction_id: str
    canonical_id: str
    asset_type: PublicAssetType
    source: AssetSignalEvidenceSourceResponse
    source_snapshot_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    license_tags: list[str] = Field(default_factory=list)
    versions: AssetSignalEvidenceVersionsResponse
    reason_codes: list[str] = Field(default_factory=list)


class AssetSignalOutcomeResponse(StrictModel):
    outcome_id: str
    prediction_id: str
    outcome_kind: str
    head_spec_hash: str
    horizon_code: str
    evaluator_version: str
    status: OutcomeStatus
    maturity_reason: str | None = None
    maturity_at: datetime | None = None
    gross_return: Decimal | None = None
    net_return: Decimal | None = None
    benchmark_return: Decimal | None = None
    success_label: bool | None = None
    reason_codes: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    scored_at: datetime | None = None


class LegacyStockCompatibilityIdentity(StrictModel):
    """Legacy stock display identity intentionally kept outside canonical masters."""

    asset_type: Literal["stock"] = "stock"
    legacy_symbol: str = Field(min_length=1, max_length=32)
    symbol_name: str | None = Field(default=None, max_length=255)
    market_type: str = Field(min_length=1, max_length=32)
    identity_status: Literal["LEGACY_UNRESOLVED"] = "LEGACY_UNRESOLVED"


class LegacyStockCompatibilityDecision(StrictModel):
    """Versioned semantic view of one legacy action, always research-only."""

    legacy_signal_action: Literal["BUY", "SELL", "WATCH"]
    recommendation: Recommendation
    market_view: MarketView
    normalized_direction: NormalizedDirection
    confidence: float = Field(ge=0, le=1)
    risk_score: float = Field(ge=0, le=1)
    expected_excess_return: float | None = None
    actionability: Literal["RESEARCH_ONLY"] = "RESEARCH_ONLY"
    execution_disabled: Literal[True] = True


class LegacyStockCompatibilityOutcome(StrictModel):
    """Legacy score fields without fabricating a new outcome-head contract."""

    legacy_outcome_status: Literal["PENDING", "PARTIAL", "SCORED", "UNSCORABLE"]
    outcome_reason: str | None = None
    entry_date: date | None = None
    entry_price: float | None = None
    horizon_1d_return: float | None = None
    horizon_5d_return: float | None = None
    horizon_20d_return: float | None = None
    benchmark_20d_return: float | None = None
    excess_20d_return: float | None = None
    legacy_20d_action_correct: bool | None = None


class StockResearchCompatibilityItem(StrictModel):
    """Read-only bridge record; it is not an ``AssetSignalPrediction`` row."""

    compatibility_version: str = Field(min_length=1, max_length=64)
    legacy_prediction_id: str = Field(min_length=1, max_length=64)
    legacy_identity: LegacyStockCompatibilityIdentity
    source: str = Field(min_length=1, max_length=32)
    universe_code: str = Field(min_length=1, max_length=32)
    as_of_date: date
    available_at: datetime
    next_trading_date: date | None = None
    horizon_code: str = Field(min_length=1, max_length=64)
    decision: LegacyStockCompatibilityDecision
    quality_status: QualityStatus
    quality_reason_codes: list[str] = Field(default_factory=list)
    model_versions: dict[str, str] = Field(default_factory=dict)
    outcome: LegacyStockCompatibilityOutcome
    report_reference_id: str | None = None
    semantic_loss_reason_codes: list[str] = Field(default_factory=list)


class StockResearchCompatibilityHistoryResponse(StrictModel):
    """Scoped stock history rendered via the versioned compatibility adapter."""

    compatibility_version: str = Field(min_length=1, max_length=64)
    items: list[StockResearchCompatibilityItem] = Field(default_factory=list)
    next_cursor: str | None = None
