"""Create immutable knowledge-base chunk snapshot table for PIT cutoff replay.

Revision ID: 20261208_01_kb_chunk_snapshots
Revises: 20261207_02_term_forecasts_and_metric_projections
Create Date: 2026-12-08

# alembic-meta: estimated_rows=100; lock_kind=short
# alembic-safety-ack: drop-table
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261208_01_kb_chunk_snapshots"
down_revision = "20261207_02_term_forecasts_and_metric_projections"
branch_labels = None
depends_on = None

_SNAPSHOT_TABLE = "kb_chunk_snapshots"
_SNAPSHOT_INDEXES: tuple[tuple[str, list[str]], ...] = (
    ("ix_kb_chunk_snapshots_kb_indexed", ["knowledge_base_id", "indexed_at"]),
    ("ix_kb_chunk_snapshots_doc_indexed", ["document_id", "indexed_at"]),
)


def _is_offline() -> bool:
    return bool(op.get_context().as_sql)


def _has_table(table_name: str) -> bool:
    if _is_offline():
        return False
    return bool(sa.inspect(op.get_bind()).has_table(table_name))


def upgrade() -> None:
    """Create immutable kb_chunk_snapshots table without touching rag_service.py."""
    if _is_offline() or not _has_table(_SNAPSHOT_TABLE):
        op.create_table(
            _SNAPSHOT_TABLE,
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("knowledge_base_id", sa.String(length=36), nullable=False),
            sa.Column("document_id", sa.String(length=36), nullable=False),
            sa.Column("source_chunk_id", sa.String(length=36), nullable=True),
            sa.Column("document_title", sa.String(length=255), nullable=False),
            sa.Column("document_content_sha256", sa.String(length=64), nullable=False),
            sa.Column("chunk_index", sa.Integer(), nullable=False),
            sa.Column("chunk_sha256", sa.String(length=64), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("metadata_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column(
                "retention_class",
                sa.String(length=32),
                nullable=False,
                server_default="research-v1",
            ),
            sa.Column("retention_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "legal_hold",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            ),
            sa.Column("tombstoned_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.ForeignKeyConstraint(
                ["knowledge_base_id"],
                ["knowledge_bases.id"],
                name="fk_kb_chunk_snapshots_knowledge_base_id",
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["document_id"],
                ["kb_documents.id"],
                name="fk_kb_chunk_snapshots_document_id",
                ondelete="RESTRICT",
            ),
            sa.UniqueConstraint(
                "document_id",
                "document_content_sha256",
                "chunk_index",
                name="uq_kb_chunk_snapshot_doc_ver_idx",
            ),
            sa.CheckConstraint(
                "chunk_index >= 0 AND token_count >= 0",
                name="ck_kb_chunk_snapshot_non_negative",
            ),
            sa.CheckConstraint(
                "length(document_content_sha256) = 64 AND length(chunk_sha256) = 64",
                name="ck_kb_chunk_snapshot_sha256_len",
            ),
        )
        for index_name, columns in _SNAPSHOT_INDEXES:
            op.create_index(index_name, _SNAPSHOT_TABLE, columns, unique=False)


def downgrade() -> None:
    """Drop kb_chunk_snapshots table."""
    if _is_offline() or _has_table(_SNAPSHOT_TABLE):
        for index_name, _ in reversed(_SNAPSHOT_INDEXES):
            op.drop_index(index_name, table_name=_SNAPSHOT_TABLE)
        # alembic-safety-ack: drop-table
        op.drop_table(_SNAPSHOT_TABLE)
