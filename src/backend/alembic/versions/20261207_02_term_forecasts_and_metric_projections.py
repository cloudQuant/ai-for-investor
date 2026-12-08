"""Create primary/auxiliary multi-horizon forecast tables and 7-state registry contract.

Revision ID: 20261207_02_term_forecasts_and_metric_projections
Revises: 20261207_01_report_evidence_and_budget_reservations
Create Date: 2026-12-07

# alembic-meta: estimated_rows=100; lock_kind=short
# alembic-safety-ack: drop-table, alter-column-type
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261207_02_term_forecasts_and_metric_projections"
down_revision = "20261207_01_report_evidence_and_budget_reservations"
branch_labels = None
depends_on = None

_FORECAST_TABLE = "asset_term_forecasts"
_PROJECTION_TABLE = "asset_term_metric_projections"
_OUTCOME_TABLE = "asset_signal_outcomes"
_REGISTRY_TABLE = "asset_model_registry"
_EVENTS_TABLE = "asset_model_status_events"

_OUTCOME_MATURITY_CHECK = "ck_asset_outcome_maturity_reason"
_OUTCOME_MATURITY_SQL_V2 = (
    "maturity_reason IS NULL OR maturity_reason IN "
    "('HORIZON_REACHED', 'EXPIRY', 'EXPIRY_CAPPED', 'MATURITY', 'CALL', 'REDEMPTION', "
    "'ROLL', 'DELISTING', 'LIQUIDATION', 'EXERCISE')"
)
_OUTCOME_MATURITY_SQL_V1 = (
    "maturity_reason IS NULL OR maturity_reason IN "
    "('HORIZON_REACHED', 'EXPIRY', 'MATURITY', 'CALL', 'REDEMPTION', "
    "'ROLL', 'DELISTING', 'LIQUIDATION', 'EXERCISE')"
)

_REGISTRY_STATUS_CHECK = "ck_asset_model_registry_status"
_REGISTRY_STATUS_SQL_V2 = (
    "status IN ('DRAFT', 'INELIGIBLE', 'CANDIDATE_UNVERIFIED', 'SHADOW', "
    "'SHADOW_ONLY', 'SHADOW_QUALIFYING', 'PROMOTED', 'SUSPENDED', 'RETIRED')"
)
_REGISTRY_STATUS_SQL_V1 = "status IN ('DRAFT', 'SHADOW', 'PROMOTED', 'SUSPENDED', 'RETIRED')"

_TERM_FORECAST_PROBABILITIES_SQL = (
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

_FORECAST_INDEXES: tuple[tuple[str, list[str]], ...] = (
    ("ix_asset_term_forecasts_head_tier", ["head_spec_hash", "disclosure_tier"]),
    ("ix_asset_term_forecasts_maturity", ["maturity_at"]),
)
_PROJECTION_INDEXES: tuple[tuple[str, list[str]], ...] = (
    ("ix_asset_term_metric_projections_metric", ["metric_code"]),
)

_OUTCOME_DOWNGRADE_PROBE = sa.text(
    "SELECT 1 FROM asset_signal_outcomes WHERE maturity_reason = 'EXPIRY_CAPPED' LIMIT 1"
)
_REGISTRY_DOWNGRADE_PROBE = sa.text(
    "SELECT 1 FROM asset_model_registry "
    "WHERE status IN ('INELIGIBLE', 'CANDIDATE_UNVERIFIED', 'SHADOW_ONLY', 'SHADOW_QUALIFYING') "
    "LIMIT 1"
)
_EVENTS_DOWNGRADE_PROBE = sa.text(
    "SELECT 1 FROM asset_model_status_events "
    "WHERE length(from_status) > 16 OR length(to_status) > 16 LIMIT 1"
)


def _is_offline() -> bool:
    return bool(op.get_context().as_sql)


def _has_table(table_name: str) -> bool:
    if _is_offline():
        return False
    return bool(sa.inspect(op.get_bind()).has_table(table_name))


def _check_names(table_name: str) -> set[str]:
    if _is_offline():
        return set()
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(table_name):
        return set()
    return {
        str(check["name"])
        for check in inspector.get_check_constraints(table_name)
        if check.get("name")
    }


def _replace_check_cross_dialect(table_name: str, check_name: str, check_sql: str) -> None:
    dialect = op.get_context().dialect.name
    if dialect == "sqlite":
        checks = _check_names(table_name)
        with op.batch_alter_table(table_name) as batch:
            if _is_offline() or check_name in checks:
                batch.drop_constraint(check_name, type_="check")
            batch.create_check_constraint(check_name, check_sql)
        return

    if _is_offline() or check_name in _check_names(table_name):
        op.drop_constraint(check_name, table_name, type_="check")
    op.create_check_constraint(check_name, table_name, check_sql)


def _alter_status_widths(*, target_length: int, previous_length: int) -> None:
    dialect = op.get_context().dialect.name
    if _is_offline() or _has_table(_REGISTRY_TABLE):
        if dialect == "sqlite":
            with op.batch_alter_table(_REGISTRY_TABLE) as batch:
                batch.alter_column(
                    "status",
                    existing_type=sa.String(length=previous_length),
                    type_=sa.String(length=target_length),
                    existing_nullable=False,
                )
        else:
            # alembic-safety-ack: alter-column-type
            op.alter_column(
                _REGISTRY_TABLE,
                "status",
                existing_type=sa.String(length=previous_length),
                type_=sa.String(length=target_length),
                existing_nullable=False,
            )

    if _is_offline() or _has_table(_EVENTS_TABLE):
        if dialect == "sqlite":
            with op.batch_alter_table(_EVENTS_TABLE) as batch:
                batch.alter_column(
                    "from_status",
                    existing_type=sa.String(length=previous_length),
                    type_=sa.String(length=target_length),
                    existing_nullable=False,
                )
                batch.alter_column(
                    "to_status",
                    existing_type=sa.String(length=previous_length),
                    type_=sa.String(length=target_length),
                    existing_nullable=False,
                )
        else:
            # alembic-safety-ack: alter-column-type
            op.alter_column(
                _EVENTS_TABLE,
                "from_status",
                existing_type=sa.String(length=previous_length),
                type_=sa.String(length=target_length),
                existing_nullable=False,
            )
            # alembic-safety-ack: alter-column-type
            op.alter_column(
                _EVENTS_TABLE,
                "to_status",
                existing_type=sa.String(length=previous_length),
                type_=sa.String(length=target_length),
                existing_nullable=False,
            )


def _assert_downgrade_safe() -> None:
    if _is_offline():
        op.execute(
            "-- MANUAL PRECHECK: ASSET_FORECAST_V2_ENUM_DOWNGRADE_UNSUPPORTED; abort before "
            "downgrading if any query below returns a row."
        )
        op.execute(_OUTCOME_DOWNGRADE_PROBE)
        op.execute(_REGISTRY_DOWNGRADE_PROBE)
        op.execute(_EVENTS_DOWNGRADE_PROBE)
        return

    bind = op.get_bind()
    if _has_table(_OUTCOME_TABLE) and bind.execute(_OUTCOME_DOWNGRADE_PROBE).first() is not None:
        raise RuntimeError("ASSET_FORECAST_V2_ENUM_DOWNGRADE_UNSUPPORTED: EXPIRY_CAPPED present")
    if _has_table(_REGISTRY_TABLE) and bind.execute(_REGISTRY_DOWNGRADE_PROBE).first() is not None:
        raise RuntimeError("ASSET_FORECAST_V2_ENUM_DOWNGRADE_UNSUPPORTED: 7-state status present")
    if _has_table(_EVENTS_TABLE) and bind.execute(_EVENTS_DOWNGRADE_PROBE).first() is not None:
        raise RuntimeError(
            "ASSET_FORECAST_V2_ENUM_DOWNGRADE_UNSUPPORTED: wide status event present"
        )


def upgrade() -> None:
    """Create primary/auxiliary forecast tables and widen outcome/registry CHECK constraints."""
    if _is_offline() or not _has_table(_FORECAST_TABLE):
        op.create_table(
            _FORECAST_TABLE,
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("prediction_id", sa.String(length=36), nullable=False),
            sa.Column("horizon_code", sa.String(length=32), nullable=False),
            sa.Column("requested_horizon_code", sa.String(length=32), nullable=False),
            sa.Column("effective_horizon_code", sa.String(length=64), nullable=False),
            sa.Column("primary_metric_code", sa.String(length=128), nullable=False),
            sa.Column("unit", sa.String(length=32), nullable=False, server_default="ratio"),
            sa.Column("return_basis", sa.String(length=64), nullable=False),
            sa.Column("price_basis", sa.String(length=64), nullable=True),
            sa.Column("currency", sa.String(length=32), nullable=True),
            sa.Column("base_reference_value", sa.Numeric(precision=30, scale=10), nullable=True),
            sa.Column(
                "neutral_band_tau",
                sa.Numeric(precision=18, scale=10),
                nullable=False,
                server_default="0",
            ),
            sa.Column(
                "cost_rate_assumed",
                sa.Numeric(precision=18, scale=10),
                nullable=False,
                server_default="0",
            ),
            sa.Column("up_probability", sa.Numeric(precision=12, scale=9), nullable=True),
            sa.Column("flat_probability", sa.Numeric(precision=12, scale=9), nullable=True),
            sa.Column("down_probability", sa.Numeric(precision=12, scale=9), nullable=True),
            sa.Column("gross_up_probability", sa.Numeric(precision=12, scale=9), nullable=True),
            sa.Column("return_quantiles_json", sa.JSON(), nullable=False),
            sa.Column("price_quantiles_json", sa.JSON(), nullable=False),
            sa.Column("n_eff", sa.Numeric(precision=18, scale=6), nullable=True),
            sa.Column("disclosure_tier", sa.String(length=64), nullable=False),
            sa.Column("maturity_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("maturity_reason", sa.String(length=32), nullable=True),
            sa.Column("calendar_code", sa.String(length=64), nullable=True),
            sa.Column("calendar_version", sa.String(length=128), nullable=True),
            sa.Column("head_spec_hash", sa.String(length=64), nullable=False),
            sa.Column(
                "head_lineage",
                sa.String(length=32),
                nullable=False,
                server_default="v2_stable",
            ),
            sa.Column("model_version", sa.String(length=64), nullable=False),
            sa.Column("calibration_version", sa.String(length=64), nullable=False),
            sa.Column("probability_artifact_hash", sa.String(length=64), nullable=True),
            sa.Column("calibration_artifact_hash", sa.String(length=64), nullable=True),
            sa.Column("reason_codes_json", sa.JSON(), nullable=False),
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
                ["prediction_id"],
                ["asset_signal_predictions.id"],
                name="fk_asset_term_forecasts_prediction_id",
                ondelete="RESTRICT",
            ),
            sa.UniqueConstraint(
                "prediction_id",
                "horizon_code",
                name="uq_asset_term_forecast_prediction_horizon",
            ),
            sa.CheckConstraint(
                "horizon_code IN ('1d', '7d', '30d', '90d', '180d', '365d')",
                name="ck_asset_term_forecast_horizon_code",
            ),
            sa.CheckConstraint(
                "unit = 'ratio'",
                name="ck_asset_term_forecast_ratio_unit",
            ),
            sa.CheckConstraint(
                "neutral_band_tau >= 0 AND cost_rate_assumed >= 0",
                name="ck_asset_term_forecast_non_negative_bands",
            ),
            sa.CheckConstraint(
                "disclosure_tier IN ("
                "'INSUFFICIENT_DATA', 'SCENARIO_CONE_ONLY', 'BASELINE_UNCALIBRATED', "
                "'LOW_POWER_RESEARCH', 'OOF_CALIBRATED', 'OOF_SKILLFUL_PENDING_SHADOW', "
                "'PROMOTED_SKILLFUL')",
                name="ck_asset_term_forecast_disclosure_tier",
            ),
            sa.CheckConstraint(
                _TERM_FORECAST_PROBABILITIES_SQL,
                name="ck_asset_term_forecast_probabilities",
            ),
            sa.CheckConstraint(
                _OUTCOME_MATURITY_SQL_V2,
                name="ck_asset_term_forecast_maturity_reason",
            ),
            sa.CheckConstraint(
                "head_lineage IN ('v2_stable', 'v1_legacy_cutoff_bound')",
                name="ck_asset_term_forecast_head_lineage",
            ),
        )
        for index_name, columns in _FORECAST_INDEXES:
            op.create_index(index_name, _FORECAST_TABLE, columns, unique=False)

    if _is_offline() or not _has_table(_PROJECTION_TABLE):
        op.create_table(
            _PROJECTION_TABLE,
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("term_forecast_id", sa.String(length=36), nullable=False),
            sa.Column("metric_code", sa.String(length=128), nullable=False),
            sa.Column("unit", sa.String(length=32), nullable=False),
            sa.Column("base_value", sa.Numeric(precision=30, scale=10), nullable=True),
            sa.Column("point_estimate", sa.Numeric(precision=30, scale=10), nullable=True),
            sa.Column("quantiles_json", sa.JSON(), nullable=False),
            sa.Column("outcome_kind", sa.String(length=128), nullable=True),
            sa.Column("reason_codes_json", sa.JSON(), nullable=False),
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
                ["term_forecast_id"],
                ["asset_term_forecasts.id"],
                name="fk_asset_term_metric_projections_forecast_id",
                ondelete="RESTRICT",
            ),
            sa.UniqueConstraint(
                "term_forecast_id",
                "metric_code",
                name="uq_asset_term_metric_projection_forecast_metric",
            ),
            sa.CheckConstraint(
                "length(metric_code) > 0 AND length(unit) > 0",
                name="ck_asset_term_metric_projection_nonempty",
            ),
        )
        for index_name, columns in _PROJECTION_INDEXES:
            op.create_index(index_name, _PROJECTION_TABLE, columns, unique=False)

    if _is_offline() or _has_table(_OUTCOME_TABLE):
        _replace_check_cross_dialect(
            _OUTCOME_TABLE, _OUTCOME_MATURITY_CHECK, _OUTCOME_MATURITY_SQL_V2
        )

    _alter_status_widths(target_length=32, previous_length=16)
    if _is_offline() or _has_table(_REGISTRY_TABLE):
        _replace_check_cross_dialect(
            _REGISTRY_TABLE, _REGISTRY_STATUS_CHECK, _REGISTRY_STATUS_SQL_V2
        )


def downgrade() -> None:
    """Drop auxiliary/primary forecast tables and narrow outcome/registry constraints safely."""
    _assert_downgrade_safe()

    if _is_offline() or _has_table(_REGISTRY_TABLE):
        _replace_check_cross_dialect(
            _REGISTRY_TABLE, _REGISTRY_STATUS_CHECK, _REGISTRY_STATUS_SQL_V1
        )
    _alter_status_widths(target_length=16, previous_length=32)

    if _is_offline() or _has_table(_OUTCOME_TABLE):
        _replace_check_cross_dialect(
            _OUTCOME_TABLE, _OUTCOME_MATURITY_CHECK, _OUTCOME_MATURITY_SQL_V1
        )

    if _is_offline() or _has_table(_PROJECTION_TABLE):
        for index_name, _ in reversed(_PROJECTION_INDEXES):
            op.drop_index(index_name, table_name=_PROJECTION_TABLE)
        # alembic-safety-ack: drop-table
        op.drop_table(_PROJECTION_TABLE)

    if _is_offline() or _has_table(_FORECAST_TABLE):
        for index_name, _ in reversed(_FORECAST_INDEXES):
            op.drop_index(index_name, table_name=_FORECAST_TABLE)
        # alembic-safety-ack: drop-table
        op.drop_table(_FORECAST_TABLE)
