"""Add frozen report evidence registry columns and crash-safe AI budget reservations.

Revision ID: 20261207_01_report_evidence_and_budget_reservations
Revises: 20261106_akshare_run_coordinator_claims
Create Date: 2026-12-07

# alembic-meta: estimated_rows=100; lock_kind=short
# alembic-safety-ack: drop-column, drop-table
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import context, op

revision = "20261207_01_report_evidence_and_budget_reservations"
down_revision = "20261106_akshare_run_coordinator_claims"
branch_labels = None
depends_on = None

_REPORT_TABLE = "asset_analysis_reports"
_BUDGET_TABLE = "ai_budget_reservations"

_REPORT_NEW_COLUMNS: tuple[tuple[str, sa.Column[object]], ...] = (
    (
        "report_schema_version",
        sa.Column(
            "report_schema_version", sa.String(length=32), nullable=False, server_default="v1"
        ),
    ),
    ("evidence_registry_json", sa.Column("evidence_registry_json", sa.JSON(), nullable=True)),
    (
        "evidence_registry_hash",
        sa.Column("evidence_registry_hash", sa.String(length=64), nullable=True),
    ),
    ("canonical_id", sa.Column("canonical_id", sa.String(length=512), nullable=True)),
    ("cutoff_at", sa.Column("cutoff_at", sa.DateTime(timezone=True), nullable=True)),
    (
        "jurisdiction_policy_version",
        sa.Column("jurisdiction_policy_version", sa.String(length=64), nullable=True),
    ),
    ("disclosure_mode", sa.Column("disclosure_mode", sa.String(length=64), nullable=True)),
)

_BUDGET_INDEXES: tuple[tuple[str, list[str]], ...] = (
    ("ix_ai_budget_reservations_user_created", ["user_id", "created_at"]),
    ("ix_ai_budget_reservations_task", ["task_id"]),
    ("ix_ai_budget_reservations_status_lease", ["status", "lease_expires_at"]),
)


def _existing_columns(table_name: str) -> set[str]:
    if context.is_offline_mode():
        return set()
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(table_name):
        return set()
    return {str(col["name"]) for col in inspector.get_columns(table_name)}


def _has_table(table_name: str) -> bool:
    if context.is_offline_mode():
        return False
    return bool(sa.inspect(op.get_bind()).has_table(table_name))


def upgrade() -> None:
    """Expand asset_analysis_reports and create ai_budget_reservations."""
    if context.is_offline_mode() or _has_table(_REPORT_TABLE):
        existing_report_cols = _existing_columns(_REPORT_TABLE)
        for col_name, col_def in _REPORT_NEW_COLUMNS:
            if col_name not in existing_report_cols:
                op.add_column(_REPORT_TABLE, col_def)

    if not _has_table(_BUDGET_TABLE):
        op.create_table(
            _BUDGET_TABLE,
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("reservation_key", sa.String(length=256), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=True),
            sa.Column("task_id", sa.String(length=128), nullable=False),
            sa.Column("stage_id", sa.String(length=64), nullable=False),
            sa.Column("agent_id", sa.String(length=64), nullable=False),
            sa.Column("attempt_no", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("depth_tier", sa.String(length=32), nullable=False, server_default="FAST"),
            sa.Column("reserved_tokens", sa.Integer(), nullable=False),
            sa.Column("reserved_cost_usd", sa.Numeric(precision=18, scale=6), nullable=False),
            sa.Column("actual_tokens", sa.Integer(), nullable=True),
            sa.Column("actual_cost_usd", sa.Numeric(precision=18, scale=6), nullable=True),
            sa.Column("status", sa.String(length=64), nullable=False, server_default="RESERVED"),
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("provider_request_dispatched_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("provider_request_id", sa.String(length=128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.ForeignKeyConstraint(
                ["user_id"],
                ["users.id"],
                name="fk_ai_budget_reservations_user_id",
                ondelete="RESTRICT",
            ),
            sa.UniqueConstraint("reservation_key", name="uq_ai_budget_reservation_key"),
            sa.UniqueConstraint(
                "task_id",
                "stage_id",
                "agent_id",
                "attempt_no",
                name="uq_ai_budget_reservation_attempt",
            ),
            sa.CheckConstraint(
                "status IN ('RESERVED', 'SETTLED', 'RELEASED', 'OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED')",
                name="ck_ai_budget_reservation_status",
            ),
            sa.CheckConstraint(
                "reserved_tokens >= 0 AND reserved_cost_usd >= 0",
                name="ck_ai_budget_reservation_non_negative",
            ),
        )
        for index_name, columns in _BUDGET_INDEXES:
            op.create_index(index_name, _BUDGET_TABLE, columns, unique=False)


def downgrade() -> None:
    """Drop ai_budget_reservations and revert new asset_analysis_reports columns."""
    if context.is_offline_mode() or _has_table(_BUDGET_TABLE):
        for index_name, _ in reversed(_BUDGET_INDEXES):
            op.drop_index(index_name, table_name=_BUDGET_TABLE)
        # alembic-safety-ack: drop-table
        op.drop_table(_BUDGET_TABLE)

    existing_report_cols = _existing_columns(_REPORT_TABLE)
    cols_to_drop = [
        col_name
        for col_name, _ in reversed(_REPORT_NEW_COLUMNS)
        if context.is_offline_mode() or col_name in existing_report_cols
    ]
    if cols_to_drop:
        with op.batch_alter_table(_REPORT_TABLE) as batch_op:
            for col_name in cols_to_drop:
                # alembic-safety-ack: drop-column
                batch_op.drop_column(col_name)
