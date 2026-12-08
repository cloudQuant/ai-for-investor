"""IT209-26 Final Acceptance Suite: 42-cell full-matrix regression, WP00 budgets & E1-E5 sign-off separation."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.db.database import async_session_maker
from app.models.asset_forecast import AssetTermForecast, AssetTermMetricProjection
from app.models.asset_research import (
    AssetDataSourceRegistry,
    AssetSignalOutcome,
    AssetSignalPrediction,
)
from app.models.user import User
from app.schemas.asset_research import AssetAnalysisCreateRequest
from app.services.asset_research.calendar import (
    STANDARD_HORIZON_CODES,
    VerifiedTradingSession,
    resolve_calendar_horizon_maturity,
)
from app.services.asset_research.compliance import AssetResearchCompliancePolicy
from app.services.asset_research.forecasting import (
    MaturedBucketSample,
    compute_active_bucket_neff,
)
from app.services.asset_research.model_artifacts import compute_term_forecast_head_spec_hash
from app.services.asset_research.orchestrator import AssetResearchOrchestrator
from app.services.asset_research.promotion import classify_disclosure_tier
from tests.asset_research.test_fund_option_and_42cell_closure import (
    CLOSURE_SOURCE_ID,
    EXPECTED_PRIMARY_METRICS,
    _Full42CellAdapter,
    _seven_identities,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
ITER209_DIR = (
    REPO_ROOT / "docs" / "iterations" / "迭代209-多资产多期限概率预测与领域多智能体研报升级计划"
)

EXPECTED_AUX_METRICS_AND_UNITS: dict[str, dict[str, str]] = {
    "futures": {"futures.roll_adjusted_return_ratio": "ratio"},
    "bond": {"bond.ytm_change_bps": "bps"},
    "fx": {"fx.carry_inclusive_return_ratio": "ratio"},
    "crypto": {
        "crypto.stablecoin_depeg_bps": "bps",
        "crypto.perp_funding_cum_ratio": "ratio",
    },
    "stock": {"stock.excess_vs_index_ratio": "ratio"},
    "fund": {
        "fund.etf_market_price_cny": "CNY",
        "fund.etf_premium_discount_bps": "bps",
    },
    "option": {
        "option.underlying_return_ratio": "ratio",
        "option.iv_change_vol_pts": "vol_pts",
    },
}


def _line_count(rel_path: str) -> int:
    target = REPO_ROOT / rel_path
    assert target.is_file(), f"Expected file missing: {rel_path}"
    return len(target.read_text(encoding="utf-8").splitlines())


def test_it209_26_wp00_line_budgets_and_three_tier_evidence_separation() -> None:
    """Verify WP00 6-file >=250-line margins, new-package <=600/<=450 caps, and E4/E5 evidence separation."""
    wp00_targets = (
        ("src/backend/app/schemas/asset_research.py", 180, 1300),
        ("src/backend/app/services/asset_research/providers/akshare.py", 150, 1310),
        ("src/backend/app/services/asset_research/orchestrator.py", 2550, 3044),
        ("src/backend/app/services/stock_analysis/pipeline.py", 850, 1124),
        ("src/frontend/src/views/investment/AssetAnalysisPage.vue", 1050, 1512),
        ("src/frontend/src/views/investment/StockAnalysisPage.vue", 1350, 1615),
    )
    for rel_path, ceiling, baseline in wp00_targets:
        lines = _line_count(rel_path)
        assert lines <= ceiling, f"{rel_path} has {lines} lines > ceiling {ceiling}"
        assert baseline - lines >= 250, f"{rel_path} margin {baseline - lines} < 250"

    assert _line_count("src/backend/app/services/rag_service.py") == 1187
    assert _line_count("src/backend/app/models/asset_research.py") <= 985
    assert _line_count("src/backend/app/models/asset_forecast.py") <= 450
    assert _line_count("src/backend/app/services/asset_research/rag_context_adapter.py") <= 400
    assert _line_count("src/backend/app/services/stock_analysis/tasks.py") <= 1000

    py_ts_globs = (
        "src/backend/app/schemas/asset_research_parts/*.py",
        "src/backend/app/services/asset_research/providers/akshare_parts/*.py",
        "src/backend/app/services/asset_research/forecasting/*.py",
        "src/backend/app/services/asset_research/agents/*.py",
        "src/backend/app/services/asset_research/plugins/crypto/*.py",
        "src/backend/app/services/asset_research/plugins/stock/*.py",
        "src/backend/app/services/asset_research/plugins/fund/*.py",
        "src/backend/app/services/asset_research/plugins/option/*.py",
        "src/backend/app/services/asset_research/plugins/bond/*.py",
        "src/backend/app/services/asset_research/plugins/futures/*.py",
        "src/backend/app/services/asset_research/plugins/fx/*.py",
        "src/frontend/src/composables/useAsset*.ts",
        "src/frontend/src/composables/useStockAnalysisWorkspace.ts",
        "src/frontend/src/components/asset-research/*.ts",
    )
    checked_count = 0
    for pattern in py_ts_globs:
        for path in sorted(REPO_ROOT.glob(pattern)):
            checked_count += 1
            n_lines = len(path.read_text(encoding="utf-8").splitlines())
            assert n_lines <= 600, f"{path.relative_to(REPO_ROOT)} has {n_lines} lines > 600"
    assert checked_count >= 35

    for vue_path in sorted(REPO_ROOT.glob("src/frontend/src/components/asset-research/*.vue")):
        n_lines = len(vue_path.read_text(encoding="utf-8").splitlines())
        assert n_lines <= 450, f"{vue_path.relative_to(REPO_ROOT)} has {n_lines} lines > 450"

    e4_dir = ITER209_DIR / "evidence" / "E4"
    e5_dir = ITER209_DIR / "evidence" / "E5"
    required_bundles = (
        e4_dir / "crypto_per_key_gap_audit_v1.json",
        e4_dir / "crypto_short_mid_oof_evidence_v1.json",
        e4_dir / "crypto_long_pooled_oof_evidence_v1.json",
        e4_dir / "it209_42cell_matrix_ledger_v1.json",
        e5_dir / "shadow_schedule_maturity_ledger_v1.json",
    )
    for bundle in required_bundles:
        assert bundle.is_file(), f"Missing required evidence artifact: {bundle}"
        payload = json.loads(bundle.read_text(encoding="utf-8"))
        assert isinstance(payload, dict)

    short_oof = json.loads(
        (e4_dir / "crypto_short_mid_oof_evidence_v1.json").read_text(encoding="utf-8")
    )
    long_oof = json.loads(
        (e4_dir / "crypto_long_pooled_oof_evidence_v1.json").read_text(encoding="utf-8")
    )
    matrix_ledger = json.loads(
        (e4_dir / "it209_42cell_matrix_ledger_v1.json").read_text(encoding="utf-8")
    )
    shadow_ledger = json.loads(
        (e5_dir / "shadow_schedule_maturity_ledger_v1.json").read_text(encoding="utf-8")
    )

    assert short_oof.get("live_warehouse_e4_human_signoff_required") is True
    assert long_oof.get("live_warehouse_e4_human_signoff_required") is True
    assert long_oof.get("e5_forward_shadow_status") == "PENDING_WALL_CLOCK_MATURITY"

    for doc in (matrix_ledger, shadow_ledger):
        recorded_sha = doc["content_sha256"]
        copy_without_sha = {k: v for k, v in doc.items() if k != "content_sha256"}
        recomputed_sha = hashlib.sha256(
            json.dumps(copy_without_sha, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        assert recorded_sha == recomputed_sha
        assert doc["execution_disabled"] is True

    assert matrix_ledger["total_cells"] == 42
    assert (
        matrix_ledger["signoff_separation"]["e4_historical_oof_live_warehouse_status"]
        == "PENDING_LIVE_WAREHOUSE_HUMAN_REVIEW"
    )
    assert (
        matrix_ledger["signoff_separation"]["e5_real_wall_clock_shadow_promotion_status"]
        == "PENDING_WALL_CLOCK_MATURITY"
    )
    for long_h in ("180d", "365d"):
        h_status = shadow_ledger["horizon_promotion_status"][long_h]
        assert h_status["e5_promotion_state"] == "PENDING_WALL_CLOCK_MATURITY"
        assert h_status["runtime_registry_status"] != "PROMOTED"


@pytest.mark.asyncio
async def test_it209_26_degradation_and_compliance_contracts() -> None:
    """Verify benchmark isolation, calendar coverage fail-closed, sparse N_eff cone degradation, and CN redaction."""
    entry_cutoff = datetime(2026, 7, 1, 7, 0, tzinfo=UTC)

    usdt_hash = compute_term_forecast_head_spec_hash(
        asset_type="crypto",
        horizon_code="30d",
        primary_metric_code="crypto.binance_usdt_spot_return_ratio",
        return_basis="spot_close_return",
        price_benchmark_id="CRYPTO_SINGLE_VENUE_BINANCE_USDT",
        frozen_training_cutoff_at=entry_cutoff,
    )
    usd_comp_hash = compute_term_forecast_head_spec_hash(
        asset_type="crypto",
        horizon_code="30d",
        primary_metric_code="crypto.composite_usd_spot_return_ratio",
        return_basis="spot_close_return",
        price_benchmark_id="CRYPTO_COMPOSITE_SPOT_USD_V1",
        frozen_training_cutoff_at=entry_cutoff,
    )
    assert usdt_hash != usd_comp_hash

    short_sessions = [
        VerifiedTradingSession(
            trading_date=(entry_cutoff + timedelta(days=d)).date(),
            open_at=entry_cutoff + timedelta(days=d, hours=-6),
            close_at=entry_cutoff + timedelta(days=d),
        )
        for d in range(1, 125)
    ]
    short_cov_end = entry_cutoff + timedelta(days=120)
    assert (
        resolve_calendar_horizon_maturity(
            calendar_code="SSE",
            horizon_code="30d",
            as_of=entry_cutoff,
            sessions=short_sessions,
            official_coverage_end_at=short_cov_end,
        ).maturity_at
        is not None
    )
    for beyond_h in ("180d", "365d"):
        beyond_mat = resolve_calendar_horizon_maturity(
            calendar_code="SSE",
            horizon_code=beyond_h,
            as_of=entry_cutoff,
            sessions=short_sessions,
            official_coverage_end_at=short_cov_end,
        )
        assert beyond_mat.maturity_at is None
        assert "COMMON.CALENDAR_COVERAGE_INSUFFICIENT" in beyond_mat.reason_codes

    sparse_neff = compute_active_bucket_neff(
        [
            MaturedBucketSample(
                canonical_id="crypto:BINANCE:BTCUSDT:SPOT:USDT",
                as_of_at=entry_cutoff - timedelta(days=1500),
                effective_calendar_days=180.0,
                residual=0.04,
            ),
            MaturedBucketSample(
                canonical_id="crypto:BINANCE:BTCUSDT:SPOT:USDT",
                as_of_at=entry_cutoff - timedelta(days=20),
                effective_calendar_days=180.0,
                residual=-0.03,
            ),
        ]
    )
    assert sparse_neff.n_eff <= 2.0
    tier_decision = classify_disclosure_tier(
        asset_type="crypto",
        history_bar_count=200,
        n_eff=sparse_neff.n_eff,
        oof_evaluated=True,
        oof_interval_80_coverage=0.80,
    )
    assert tier_decision.disclosure_tier == "SCENARIO_CONE_ONLY"
    assert tier_decision.registry_status == "INELIGIBLE"

    identities = _seven_identities(entry_cutoff)
    adapter = _Full42CellAdapter(entry_cutoff=entry_cutoff)
    default_restricted_policy = AssetResearchCompliancePolicy(
        operator_jurisdiction="CN",
        directional_fx_crypto_enabled=False,
        restricted_distribution_view_approved=False,
    )
    async with async_session_maker() as db:
        user = User(
            username="it209_26_compliance",
            email="it209_26_compliance@example.test",
            hashed_password="h",
        )
        db.add_all(
            [
                user,
                AssetDataSourceRegistry(
                    source_id=CLOSURE_SOURCE_ID,
                    asset_types=["fx", "crypto"],
                    jurisdictions=["GLOBAL"],
                    license_status="APPROVED",
                    allowed_uses=["RESEARCH_ONLY"],
                    redistribution_policy="NO_REDISTRIBUTION",
                    derived_data_policy="ALLOWED",
                    retention_policy="research-v1",
                    effective_from=datetime(2020, 1, 1, tzinfo=UTC),
                    freshness_sla={},
                    enabled=True,
                ),
            ]
        )
        await db.flush()
        uid = str(user.id)
        orch_restricted = AssetResearchOrchestrator(
            db, data_adapter=adapter, compliance_policy=default_restricted_policy
        )
        for restricted_asset in ("fx", "crypto"):
            await orch_restricted.persist_identity(
                identities[restricted_asset], valid_from=datetime(2020, 1, 1, tzinfo=UTC)
            )
            restricted_task = await orch_restricted.create_and_run(
                user_id=uid,
                request=AssetAnalysisCreateRequest(
                    asset_type=restricted_asset,
                    canonical_id=identities[restricted_asset].canonical_id,
                ),
                cutoff_at=entry_cutoff,
            )
            restricted_res = await orch_restricted.get_result(
                user_id=uid, task_id=restricted_task.id
            )
            assert restricted_res is not None and restricted_res.published_decision is not None
            assert restricted_res.published_decision.actionability == "REGION_RESTRICTED"
            assert restricted_res.published_decision.recommendation == "AVOID"
            assert all(tf.up_probability is None for tf in restricted_res.term_forecasts)
            assert all(tf.return_quantiles == {} for tf in restricted_res.term_forecasts)


@pytest.mark.asyncio
async def test_it209_26_full_42cell_matrix_and_exact_maturity_regression() -> None:
    """Verify all 7x6 = 42 cells, typed auxiliary units, CDF invariants, and exact-maturity scoring."""
    entry_cutoff = datetime(2026, 7, 1, 7, 0, tzinfo=UTC)
    identities = _seven_identities(entry_cutoff)
    adapter = _Full42CellAdapter(entry_cutoff=entry_cutoff)
    signed_policy = AssetResearchCompliancePolicy(
        operator_jurisdiction="CN",
        directional_fx_crypto_enabled=False,
        restricted_distribution_view_approved=True,
    )

    async with async_session_maker() as db:
        user = User(
            username="it209_26_accept",
            email="it209_26_accept@example.test",
            hashed_password="h",
        )
        db.add_all(
            [
                user,
                AssetDataSourceRegistry(
                    source_id=CLOSURE_SOURCE_ID,
                    asset_types=list(identities.keys()),
                    jurisdictions=["GLOBAL"],
                    license_status="APPROVED",
                    allowed_uses=["RESEARCH_ONLY"],
                    redistribution_policy="NO_REDISTRIBUTION",
                    derived_data_policy="ALLOWED",
                    retention_policy="research-v1",
                    effective_from=datetime(2020, 1, 1, tzinfo=UTC),
                    freshness_sla={},
                    enabled=True,
                ),
            ]
        )
        await db.flush()
        uid = str(user.id)

        orch = AssetResearchOrchestrator(db, data_adapter=adapter, compliance_policy=signed_policy)
        for ident in identities.values():
            await orch.persist_identity(ident, valid_from=datetime(2020, 1, 1, tzinfo=UTC))

        predictions: dict[str, AssetSignalPrediction] = {}
        for asset_type, ident in identities.items():
            task = await orch.create_and_run(
                user_id=uid,
                request=AssetAnalysisCreateRequest(
                    asset_type=asset_type,
                    canonical_id=ident.canonical_id,
                ),
                cutoff_at=entry_cutoff,
            )
            assert task.status == "SUCCEEDED"
            result = await orch.get_result(user_id=uid, task_id=task.id)
            assert result is not None and result.prediction_id is not None
            assert result.published_decision is not None
            assert result.published_decision.execution_disabled is True
            assert len(result.term_forecasts) == 6
            pred = await db.get(AssetSignalPrediction, result.prediction_id)
            assert pred is not None
            predictions[asset_type] = pred

        eval_errors: dict[str, str] = {}
        await orch.evaluate_due_outcomes(
            cutoff_at=entry_cutoff + timedelta(days=380),
            prediction_ids=[p.id for p in predictions.values()],
            errors=eval_errors,
        )
        assert eval_errors == {}
        await db.commit()

        all_tfs = list(
            (
                await db.execute(
                    select(AssetTermForecast).where(
                        AssetTermForecast.prediction_id.in_([p.id for p in predictions.values()])
                    )
                )
            ).scalars()
        )
        assert len(all_tfs) == 42
        all_aux_rows = list(
            (
                await db.execute(
                    select(AssetTermMetricProjection).where(
                        AssetTermMetricProjection.term_forecast_id.in_([tf.id for tf in all_tfs])
                    )
                )
            ).scalars()
        )
        aux_by_tf_id: dict[str, list[AssetTermMetricProjection]] = defaultdict(list)
        for aux_row in all_aux_rows:
            aux_by_tf_id[aux_row.term_forecast_id].append(aux_row)

        for asset_type, pred in predictions.items():
            asset_tfs = {tf.horizon_code: tf for tf in all_tfs if tf.prediction_id == pred.id}
            assert set(asset_tfs) == set(STANDARD_HORIZON_CODES)
            expected_aux = EXPECTED_AUX_METRICS_AND_UNITS[asset_type]

            for h_code, tf in asset_tfs.items():
                assert tf.unit == "ratio"
                assert tf.primary_metric_code == EXPECTED_PRIMARY_METRICS[asset_type]
                rq: dict[str, Any] = dict(tf.return_quantiles_json)
                pq: dict[str, Any] = dict(tf.price_quantiles_json)
                assert rq["p10"] <= rq["p25"] <= rq["p50"] <= rq["p75"] <= rq["p90"]
                assert pq["p10"] <= pq["p25"] <= pq["p50"] <= pq["p75"] <= pq["p90"]

                if tf.disclosure_tier in {"SCENARIO_CONE_ONLY", "INSUFFICIENT_DATA"}:
                    assert tf.up_probability is None
                    assert tf.flat_probability is None
                    assert tf.down_probability is None
                    assert tf.gross_up_probability is None
                else:
                    assert tf.up_probability is not None
                    assert tf.flat_probability is not None
                    assert tf.down_probability is not None
                    assert tf.gross_up_probability is not None
                    p_sum = float(tf.up_probability + tf.flat_probability + tf.down_probability)
                    assert p_sum == pytest.approx(1.0, abs=1e-6)
                    assert float(tf.up_probability) <= float(tf.gross_up_probability) + 1e-9

                aux_map = {a.metric_code: a.unit for a in aux_by_tf_id[tf.id]}
                assert aux_map == expected_aux, f"{asset_type}/{h_code} aux mismatch: {aux_map}"

            if asset_type == "futures":
                assert asset_tfs["30d"].maturity_reason == "HORIZON_REACHED"
                assert asset_tfs["90d"].maturity_reason == "EXPIRY_CAPPED"
            if asset_type == "option":
                assert asset_tfs["7d"].maturity_reason == "HORIZON_REACHED"
                assert asset_tfs["30d"].maturity_reason == "EXPIRY_CAPPED"

        outcomes = list(
            (
                await db.execute(
                    select(AssetSignalOutcome).where(
                        AssetSignalOutcome.prediction_id.in_([p.id for p in predictions.values()]),
                        AssetSignalOutcome.outcome_kind.like("%.term_distribution"),
                    )
                )
            ).scalars()
        )
        assert len(outcomes) == 42
        for out in outcomes:
            assert out.status == "SCORED"
            assert out.gross_return is not None
            assert out.total_cost is not None
            assert out.net_return is not None
            assert Decimal(str(out.gross_return)) - Decimal(str(out.total_cost)) == Decimal(
                str(out.net_return)
            )

    matrix_ledger = json.loads(
        (ITER209_DIR / "evidence" / "E4" / "it209_42cell_matrix_ledger_v1.json").read_text(
            encoding="utf-8"
        )
    )
    archived_pairs = {(c["asset_type"], c["horizon_code"]) for c in matrix_ledger["cells"]}
    expected_pairs = {(at, h) for at in EXPECTED_PRIMARY_METRICS for h in STANDARD_HORIZON_CODES}
    assert len(archived_pairs) == 42
    assert archived_pairs == expected_pairs
