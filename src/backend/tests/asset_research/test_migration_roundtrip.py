"""IT209-08: Populated legacy-row upgrade/downgrade round-trip and cross-dialect DDL contracts."""

from __future__ import annotations

import importlib.util
import os
from decimal import Decimal
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, IntegrityError

from alembic import command

_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_PREV_REVISION = "20261207_01_report_evidence_and_budget_reservations"
_HEAD_REVISION = "20261207_02_term_forecasts_and_metric_projections"
_MIGRATION_PATH = _BACKEND_ROOT / "alembic" / "versions" / f"{_HEAD_REVISION}.py"


def _run_alembic(database_url: str, action: str, target: str) -> None:
    config = Config(str(_BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(_BACKEND_ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", database_url)
    engine = create_engine(database_url)
    try:
        with engine.begin() as conn:
            config.attributes["connection"] = conn
            getattr(command, action)(config, target)
    finally:
        engine.dispose()


def _load_migration_module() -> Any:
    spec = importlib.util.spec_from_file_location("it209_08_migration", _MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _seed_legacy_rows(engine: Engine) -> None:
    ts = "2026-08-01 07:00:00"
    params = {
        "ts": ts,
        "false_val": False,
        "h1": "1" * 64,
        "pk": "2" * 64,
        "dih": "3" * 64,
        "hsh": "4" * 64,
        "sk": "5" * 64,
        "pah": "6" * 64,
        "cah": "7" * 64,
    }
    statements = (
        "INSERT INTO users (id, username, email, hashed_password) "
        "VALUES ('u-it209-08', 'it209_08_user', 'it209_08@example.test', 'hash')",
        "INSERT INTO asset_instruments (id, canonical_id, asset_type, identity_level, "
        "identity_json, metadata_version, lifecycle_status, valid_from, created_at, "
        "retention_class, legal_hold) VALUES ('inst-bond-08', 'bond:CFETS:240001.IB:CNY', "
        "'bond', 'PRODUCT', '{}', 'v1', 'ACTIVE', :ts, :ts, 'research-v1', :false_val)",
        "INSERT INTO asset_source_snapshots (id, instrument_id, asset_type, canonical_id, "
        "identity_version, cutoff_at, raw_schema_version, raw_fields_json, source_manifest_json, "
        "content_hash, license_tags_json, created_at, retention_class, legal_hold) VALUES "
        "('snap-bond-08', 'inst-bond-08', 'bond', 'bond:CFETS:240001.IB:CNY', 'v1', :ts, "
        "'v1', '{}', '{}', :h1, '[]', :ts, 'research-v1', :false_val)",
        "INSERT INTO asset_signal_predictions (id, prediction_key, decision_input_hash, "
        "owner_scope, user_id, instrument_id, asset_type, canonical_id, identity_version, "
        "as_of_at, horizon_code, horizon_spec_json, position_context, candidate_decision_json, "
        "published_decision_json, actionability, quality_status, quality_json, snapshot_id, "
        "head_spec_set_hash, feature_version, policy_version, model_version, calibration_version, "
        "capability_version, compliance_policy_version, cutoff_policy_version, cost_snapshot_json, "
        "created_at, retention_class, legal_hold) VALUES ('pred-legacy-08', :pk, :dih, 'USER', "
        "'u-it209-08', 'inst-bond-08', 'bond', 'bond:CFETS:240001.IB:CNY', 'v1', :ts, 'standard', "
        "'{}', 'FLAT', '{\"legacy\": true}', '{\"legacy\": true}', 'RESEARCH_ONLY', 'ELIGIBLE', "
        "'{}', 'snap-bond-08', :hsh, 'feat-v1', 'pol-v1', 'mod-v1', 'cal-v1', 'cap-v1', "
        "'comp-v1', 'cut-v1', '{\"total_cost\": \"0.0005\"}', :ts, 'research-v1', :false_val)",
        "INSERT INTO asset_signal_outcomes (id, prediction_id, outcome_kind, head_spec_hash, "
        "horizon_code, evaluator_version, status, maturity_reason, gross_return, net_return, "
        "total_cost, metrics_json, risk_json, reason_codes_json, retention_class, legal_hold) "
        "VALUES ('out-legacy-08', 'pred-legacy-08', 'bond.total_return', :hsh, 'standard', "
        "'eval-v1', 'SCORED', 'HORIZON_REACHED', 0.0125, 0.0120, 0.0005, '{}', '{}', '[]', "
        "'research-v1', :false_val)",
        "INSERT INTO asset_model_registry (id, promotion_scope_key, promotion_scope_type, "
        "asset_type, instrument_class, canonical_id_scope, scope_parameters_json, signal_head, "
        "horizon_code, head_spec_hash, target_spec_version, scoreability_rule_version, "
        "baseline_version, policy_version, model_version, probability_artifact_hash, "
        "calibration_version, calibration_artifact_hash, training_cutoff_at, status, "
        "metrics_json, approval_set_json, created_at, retention_class, legal_hold) VALUES "
        "('reg-legacy-08', :sk, 'INSTRUMENT_SPECIFIC', 'bond', 'GOVT_BOND', "
        "'bond:CFETS:240001.IB:CNY', '{}', 'bond.total_return', 'standard', :hsh, 'v1', 'v1', "
        "'v1', 'pol-v1', 'mod-v1', :pah, 'cal-v1', :cah, :ts, 'SHADOW', '{}', '{}', :ts, "
        "'research-v1', :false_val)",
    )
    with engine.begin() as conn:
        if engine.dialect.name == "sqlite":
            conn.execute(text("PRAGMA foreign_keys = ON"))
        for stmt in statements:
            conn.execute(text(stmt), params)


def _assert_legacy_rows_intact(engine: Engine) -> None:
    with engine.connect() as conn:
        pred = conn.execute(
            text(
                "SELECT canonical_id, actionability, quality_status "
                "FROM asset_signal_predictions WHERE id = 'pred-legacy-08'"
            )
        ).one()
        assert tuple(pred) == ("bond:CFETS:240001.IB:CNY", "RESEARCH_ONLY", "ELIGIBLE")
        out = conn.execute(
            text(
                "SELECT status, maturity_reason, gross_return, net_return, total_cost "
                "FROM asset_signal_outcomes WHERE id = 'out-legacy-08'"
            )
        ).one()
        assert (out[0], out[1]) == ("SCORED", "HORIZON_REACHED")
        assert Decimal(str(out[2])) - Decimal(str(out[4])) == Decimal(str(out[3]))
        reg_status = conn.execute(
            text("SELECT status FROM asset_model_registry WHERE id = 'reg-legacy-08'")
        ).scalar_one()
        assert reg_status == "SHADOW"


def _exercise_populated_roundtrip(database_url: str) -> None:
    _run_alembic(database_url, "upgrade", _PREV_REVISION)
    engine = create_engine(database_url)
    try:
        _seed_legacy_rows(engine)
    finally:
        engine.dispose()

    _run_alembic(database_url, "upgrade", _HEAD_REVISION)
    engine = create_engine(database_url)
    try:
        assert {"asset_term_forecasts", "asset_term_metric_projections"} <= set(
            inspect(engine).get_table_names()
        )
        _assert_legacy_rows_intact(engine)
        ts = "2026-08-01 07:00:00"
        insert_tf = (
            "INSERT INTO asset_term_forecasts (id, prediction_id, horizon_code, "
            "requested_horizon_code, effective_horizon_code, primary_metric_code, unit, "
            "return_basis, neutral_band_tau, cost_rate_assumed, up_probability, flat_probability, "
            "down_probability, gross_up_probability, return_quantiles_json, price_quantiles_json, "
            "n_eff, disclosure_tier, maturity_at, maturity_reason, head_spec_hash, head_lineage, "
            "model_version, calibration_version, reason_codes_json, created_at, retention_class, "
            "legal_hold) VALUES (:id, 'pred-legacy-08', :hc, :hc, :ehc, "
            "'bond.dirty_total_return_ratio', :unit, 'dirty_total_return', 0.001, 0.0005, :up_p, "
            ":flat_p, :down_p, :gross_p, '{\"p50\": 0.004}', '{}', :neff, :tier, :ts, :mr, :hsh, "
            "'v2_stable', 'bond-v2', 'cal-v2', '[]', :ts, 'research-v1', :false_val)"
        )
        with engine.begin() as conn:
            conn.execute(
                text(insert_tf),
                {
                    "id": "tf-30d",
                    "hc": "30d",
                    "ehc": "30d",
                    "unit": "ratio",
                    "up_p": 0.48,
                    "flat_p": 0.22,
                    "down_p": 0.30,
                    "gross_p": 0.55,
                    "neff": 42.5,
                    "tier": "OOF_SKILLFUL_PENDING_SHADOW",
                    "ts": ts,
                    "mr": "HORIZON_REACHED",
                    "hsh": "a" * 64,
                    "false_val": False,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO asset_term_metric_projections (id, term_forecast_id, "
                    "metric_code, unit, base_value, point_estimate, quantiles_json, outcome_kind, "
                    "reason_codes_json, created_at, retention_class, legal_hold) VALUES "
                    "('mp-30d-ytm', 'tf-30d', 'bond.ytm_change_bps', 'bps', 215.0, -6.5, "
                    "'{\"p50\": -6.5}', 'bond.ytm_change', '[]', :ts, 'research-v1', :false_val)"
                ),
                {"ts": ts, "false_val": False},
            )
            conn.execute(
                text(insert_tf),
                {
                    "id": "tf-365d-cone",
                    "hc": "365d",
                    "ehc": "EXPIRY_CAPPED_120d",
                    "unit": "ratio",
                    "up_p": None,
                    "flat_p": None,
                    "down_p": None,
                    "gross_p": None,
                    "neff": 6.0,
                    "tier": "SCENARIO_CONE_ONLY",
                    "ts": ts,
                    "mr": "EXPIRY_CAPPED",
                    "hsh": "b" * 64,
                    "false_val": False,
                },
            )

        for bad_id, bad_h, bad_unit, bad_tier, up_p, gross_p in (
            ("tf-bad-unit", "1d", "bps", "OOF_CALIBRATED", 0.4, 0.5),
            ("tf-bad-cone", "7d", "ratio", "SCENARIO_CONE_ONLY", 0.4, 0.5),
            ("tf-bad-mono", "90d", "ratio", "OOF_CALIBRATED", 0.6, 0.5),
        ):
            with pytest.raises((IntegrityError, DBAPIError)):
                with engine.begin() as conn:
                    conn.execute(
                        text(insert_tf),
                        {
                            "id": bad_id,
                            "hc": bad_h,
                            "ehc": bad_h,
                            "unit": bad_unit,
                            "up_p": up_p,
                            "flat_p": 0.2,
                            "down_p": 1.0 - up_p - 0.2,
                            "gross_p": gross_p,
                            "neff": 35.0,
                            "tier": bad_tier,
                            "ts": ts,
                            "mr": "HORIZON_REACHED",
                            "hsh": "c" * 64,
                            "false_val": False,
                        },
                    )

        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO asset_signal_outcomes (id, prediction_id, outcome_kind, "
                    "head_spec_hash, horizon_code, evaluator_version, status, maturity_reason, "
                    "metrics_json, risk_json, reason_codes_json, retention_class, legal_hold) "
                    "VALUES ('out-capped-08', 'pred-legacy-08', 'bond.term_distribution', :hsh, "
                    "'365d', 'eval-v2', 'PENDING', 'EXPIRY_CAPPED', '{}', '{}', '[]', "
                    "'research-v1', :false_val)"
                ),
                {"hsh": "b" * 64, "false_val": False},
            )
        with pytest.raises(RuntimeError, match="ASSET_FORECAST_V2_ENUM_DOWNGRADE_UNSUPPORTED"):
            _run_alembic(database_url, "downgrade", _PREV_REVISION)
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM asset_signal_outcomes WHERE id = 'out-capped-08'"))
    finally:
        engine.dispose()

    _run_alembic(database_url, "downgrade", _PREV_REVISION)
    engine = create_engine(database_url)
    try:
        tables_down = set(inspect(engine).get_table_names())
        assert "asset_term_forecasts" not in tables_down
        assert "asset_term_metric_projections" not in tables_down
        _assert_legacy_rows_intact(engine)
    finally:
        engine.dispose()

    _run_alembic(database_url, "upgrade", _HEAD_REVISION)
    engine = create_engine(database_url)
    try:
        assert {"asset_term_forecasts", "asset_term_metric_projections"} <= set(
            inspect(engine).get_table_names()
        )
        _assert_legacy_rows_intact(engine)
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == _HEAD_REVISION
            )
    finally:
        engine.dispose()

    _run_alembic(database_url, "upgrade", "head")
    engine = create_engine(database_url)
    try:
        assert "kb_chunk_snapshots" in set(inspect(engine).get_table_names())
        _assert_legacy_rows_intact(engine)
    finally:
        engine.dispose()


def test_sqlite_populated_legacy_rows_upgrade_dual_table_write_downgrade_reupgrade(
    tmp_path: Path,
) -> None:
    _exercise_populated_roundtrip(f"sqlite:///{tmp_path / 'it209_08_roundtrip.db'}")


@pytest.mark.parametrize(
    ("dialect_name", "expected_drop_check"),
    [
        ("mysql", "DROP CHECK ck_asset_outcome_maturity_reason"),
        ("postgresql", "DROP CONSTRAINT ck_asset_outcome_maturity_reason"),
    ],
)
def test_offline_mysql_and_postgresql_upgrade_and_downgrade_ddl_contracts(
    dialect_name: str, expected_drop_check: str
) -> None:
    migration = _load_migration_module()
    up_buf = StringIO()
    with Operations.context(
        MigrationContext.configure(
            dialect_name=dialect_name, opts={"as_sql": True, "output_buffer": up_buf}
        )
    ):
        migration.upgrade()
    up_sql = up_buf.getvalue()
    for fragment in (
        "CREATE TABLE asset_term_forecasts",
        "CREATE TABLE asset_term_metric_projections",
        expected_drop_check,
        "EXPIRY_CAPPED",
        "SHADOW_QUALIFYING",
        "CANDIDATE_UNVERIFIED",
    ):
        assert fragment in up_sql

    down_buf = StringIO()
    with Operations.context(
        MigrationContext.configure(
            dialect_name=dialect_name, opts={"as_sql": True, "output_buffer": down_buf}
        )
    ):
        migration.downgrade()
    down_sql = down_buf.getvalue()
    assert expected_drop_check in down_sql
    assert (
        down_sql.index("ASSET_FORECAST_V2_ENUM_DOWNGRADE_UNSUPPORTED")
        < down_sql.index("DROP TABLE asset_term_metric_projections")
        < down_sql.index("DROP TABLE asset_term_forecasts")
    )


@pytest.mark.parametrize("env_var", ["DISPOSABLE_MYSQL_URL", "DISPOSABLE_PG_URL"])
def test_disposable_mysql_or_pg_populated_roundtrip_when_configured(env_var: str) -> None:
    raw_url = os.getenv(env_var, "").strip()
    if not raw_url:
        pytest.skip(f"{env_var} not set; offline DDL verified above")
    sync_url = raw_url.replace("mysql+aiomysql://", "mysql+pymysql://").replace(
        "postgresql+asyncpg://", "postgresql+psycopg://"
    )
    _exercise_populated_roundtrip(sync_url)
