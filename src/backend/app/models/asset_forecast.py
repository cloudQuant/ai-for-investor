"""Crash-safe AI budget reservations and multi-horizon forecast persistence models."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
    inspect,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base
from app.models.asset_research import RetentionMixin


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


_BUDGET_RESERVATION_STATUS_CHECK = (
    "status IN ('RESERVED', 'SETTLED', 'RELEASED', 'OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED')"
)
_TERM_FORECAST_HORIZON_CHECK = "horizon_code IN ('1d', '7d', '30d', '90d', '180d', '365d')"
_TERM_FORECAST_DISCLOSURE_CHECK = (
    "disclosure_tier IN ("
    "'INSUFFICIENT_DATA', 'SCENARIO_CONE_ONLY', 'BASELINE_UNCALIBRATED', "
    "'LOW_POWER_RESEARCH', 'OOF_CALIBRATED', 'OOF_SKILLFUL_PENDING_SHADOW', "
    "'PROMOTED_SKILLFUL')"
)
_TERM_FORECAST_MATURITY_REASON_CHECK = (
    "maturity_reason IS NULL OR maturity_reason IN ("
    "'HORIZON_REACHED', 'EXPIRY', 'EXPIRY_CAPPED', 'MATURITY', 'CALL', "
    "'REDEMPTION', 'ROLL', 'DELISTING', 'LIQUIDATION', 'EXERCISE')"
)
_TERM_FORECAST_PROBABILITIES_CHECK = (
    "(disclosure_tier IN ('INSUFFICIENT_DATA', 'SCENARIO_CONE_ONLY') "
    "AND up_probability IS NULL AND flat_probability IS NULL "
    "AND down_probability IS NULL AND gross_up_probability IS NULL) OR "
    "(disclosure_tier NOT IN ('INSUFFICIENT_DATA', 'SCENARIO_CONE_ONLY') AND ("
    "(up_probability IS NULL AND flat_probability IS NULL "
    "AND down_probability IS NULL AND gross_up_probability IS NULL) OR "
    "(up_probability IS NOT NULL AND flat_probability IS NOT NULL "
    "AND down_probability IS NOT NULL AND gross_up_probability IS NOT NULL "
    "AND up_probability >= 0 AND up_probability <= 1 "
    "AND flat_probability >= 0 AND flat_probability <= 1 "
    "AND down_probability >= 0 AND down_probability <= 1 "
    "AND gross_up_probability >= 0 AND gross_up_probability <= 1 "
    "AND up_probability <= gross_up_probability)))"
)


class AIBudgetReservation(Base):
    """Durable, crash-safe token and USD cost reservation per stage/agent attempt."""

    __tablename__ = "ai_budget_reservations"
    __table_args__ = (
        UniqueConstraint("reservation_key", name="uq_ai_budget_reservation_key"),
        UniqueConstraint(
            "task_id",
            "stage_id",
            "agent_id",
            "attempt_no",
            name="uq_ai_budget_reservation_attempt",
        ),
        Index("ix_ai_budget_reservations_user_created", "user_id", "created_at"),
        Index("ix_ai_budget_reservations_task", "task_id"),
        Index("ix_ai_budget_reservations_status_lease", "status", "lease_expires_at"),
        CheckConstraint(
            _BUDGET_RESERVATION_STATUS_CHECK,
            name="ck_ai_budget_reservation_status",
        ),
        CheckConstraint(
            "reserved_tokens >= 0 AND reserved_cost_usd >= 0",
            name="ck_ai_budget_reservation_non_negative",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    reservation_key: Mapped[str] = mapped_column(String(256), nullable=False)
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    task_id: Mapped[str] = mapped_column(String(128), nullable=False)
    stage_id: Mapped[str] = mapped_column(String(64), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    depth_tier: Mapped[str] = mapped_column(
        String(32), nullable=False, default="FAST", server_default="FAST"
    )
    reserved_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_cost_usd: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    actual_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actual_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    status: Mapped[str] = mapped_column(
        String(64), nullable=False, default="RESERVED", server_default="RESERVED"
    )
    lease_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    provider_request_dispatched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    provider_request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )


class AssetTermForecast(RetentionMixin, Base):
    """Immutable primary economic return forecast per (prediction_id, horizon_code), strictly in ratio units."""

    __tablename__ = "asset_term_forecasts"
    __table_args__ = (
        UniqueConstraint(
            "prediction_id",
            "horizon_code",
            name="uq_asset_term_forecast_prediction_horizon",
        ),
        Index("ix_asset_term_forecasts_head_tier", "head_spec_hash", "disclosure_tier"),
        Index("ix_asset_term_forecasts_maturity", "maturity_at"),
        CheckConstraint(
            _TERM_FORECAST_HORIZON_CHECK,
            name="ck_asset_term_forecast_horizon_code",
        ),
        CheckConstraint(
            "unit = 'ratio'",
            name="ck_asset_term_forecast_ratio_unit",
        ),
        CheckConstraint(
            "neutral_band_tau >= 0 AND cost_rate_assumed >= 0",
            name="ck_asset_term_forecast_non_negative_bands",
        ),
        CheckConstraint(
            _TERM_FORECAST_DISCLOSURE_CHECK,
            name="ck_asset_term_forecast_disclosure_tier",
        ),
        CheckConstraint(
            _TERM_FORECAST_PROBABILITIES_CHECK,
            name="ck_asset_term_forecast_probabilities",
        ),
        CheckConstraint(
            _TERM_FORECAST_MATURITY_REASON_CHECK,
            name="ck_asset_term_forecast_maturity_reason",
        ),
        CheckConstraint(
            "head_lineage IN ('v2_stable', 'v1_legacy_cutoff_bound')",
            name="ck_asset_term_forecast_head_lineage",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    prediction_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("asset_signal_predictions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    horizon_code: Mapped[str] = mapped_column(String(32), nullable=False)
    requested_horizon_code: Mapped[str] = mapped_column(String(32), nullable=False)
    effective_horizon_code: Mapped[str] = mapped_column(String(64), nullable=False)
    primary_metric_code: Mapped[str] = mapped_column(String(128), nullable=False)
    unit: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ratio", server_default="ratio"
    )
    return_basis: Mapped[str] = mapped_column(String(64), nullable=False)
    price_basis: Mapped[str | None] = mapped_column(String(64), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(32), nullable=True)
    base_reference_value: Mapped[Decimal | None] = mapped_column(Numeric(30, 10), nullable=True)
    neutral_band_tau: Mapped[Decimal] = mapped_column(
        Numeric(18, 10), nullable=False, default=Decimal("0"), server_default="0"
    )
    cost_rate_assumed: Mapped[Decimal] = mapped_column(
        Numeric(18, 10), nullable=False, default=Decimal("0"), server_default="0"
    )
    up_probability: Mapped[Decimal | None] = mapped_column(Numeric(12, 9), nullable=True)
    flat_probability: Mapped[Decimal | None] = mapped_column(Numeric(12, 9), nullable=True)
    down_probability: Mapped[Decimal | None] = mapped_column(Numeric(12, 9), nullable=True)
    gross_up_probability: Mapped[Decimal | None] = mapped_column(Numeric(12, 9), nullable=True)
    return_quantiles_json: Mapped[Any] = mapped_column(JSON, nullable=False, default=dict)
    price_quantiles_json: Mapped[Any] = mapped_column(JSON, nullable=False, default=dict)
    n_eff: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    disclosure_tier: Mapped[str] = mapped_column(String(64), nullable=False)
    maturity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    maturity_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    calendar_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    calendar_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    head_spec_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    head_lineage: Mapped[str] = mapped_column(
        String(32), nullable=False, default="v2_stable", server_default="v2_stable"
    )
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    calibration_version: Mapped[str] = mapped_column(String(64), nullable=False)
    probability_artifact_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    calibration_artifact_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason_codes_json: Mapped[Any] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )


class AssetTermMetricProjection(RetentionMixin, Base):
    """Immutable auxiliary metric projection (e.g. bond YTM bps, option IV vol_pts, ETF premium bps)."""

    __tablename__ = "asset_term_metric_projections"
    __table_args__ = (
        UniqueConstraint(
            "term_forecast_id",
            "metric_code",
            name="uq_asset_term_metric_projection_forecast_metric",
        ),
        Index("ix_asset_term_metric_projections_metric", "metric_code"),
        CheckConstraint(
            "length(metric_code) > 0 AND length(unit) > 0",
            name="ck_asset_term_metric_projection_nonempty",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    term_forecast_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("asset_term_forecasts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    metric_code: Mapped[str] = mapped_column(String(128), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    base_value: Mapped[Decimal | None] = mapped_column(Numeric(30, 10), nullable=True)
    point_estimate: Mapped[Decimal | None] = mapped_column(Numeric(30, 10), nullable=True)
    quantiles_json: Mapped[Any] = mapped_column(JSON, nullable=False, default=dict)
    outcome_kind: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reason_codes_json: Mapped[Any] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )


class KBChunkSnapshot(RetentionMixin, Base):
    """Immutable PIT-frozen knowledge-base chunk snapshot for historical cutoff replay (IT209-17)."""

    __tablename__ = "kb_chunk_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "document_id",
            "document_content_sha256",
            "chunk_index",
            name="uq_kb_chunk_snapshot_doc_ver_idx",
        ),
        Index("ix_kb_chunk_snapshots_kb_indexed", "knowledge_base_id", "indexed_at"),
        Index("ix_kb_chunk_snapshots_doc_indexed", "document_id", "indexed_at"),
        CheckConstraint(
            "chunk_index >= 0 AND token_count >= 0",
            name="ck_kb_chunk_snapshot_non_negative",
        ),
        CheckConstraint(
            "length(document_content_sha256) = 64 AND length(chunk_sha256) = 64",
            name="ck_kb_chunk_snapshot_sha256_len",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    knowledge_base_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("knowledge_bases.id", ondelete="RESTRICT"),
        nullable=False,
    )
    document_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("kb_documents.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_chunk_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    document_title: Mapped[str] = mapped_column(String(255), nullable=False)
    document_content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metadata_json: Mapped[Any] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )


_FROZEN_SNAPSHOT_FIELDS: tuple[str, ...] = (
    "knowledge_base_id",
    "document_id",
    "document_content_sha256",
    "chunk_index",
    "chunk_sha256",
    "content",
    "indexed_at",
)


@event.listens_for(KBChunkSnapshot, "before_update")
def _forbid_kb_chunk_snapshot_mutation(
    _mapper: Any, _connection: Any, target: KBChunkSnapshot
) -> None:
    state = inspect(target)
    for field_name in _FROZEN_SNAPSHOT_FIELDS:
        if state.attrs[field_name].history.has_changes():
            raise ValueError("RAG.IMMUTABLE_SNAPSHOT_VIOLATION")
