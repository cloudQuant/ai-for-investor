"""IT209-08: Stable v2 head_spec_hash, JSON ModelArtifactStore, and 7-state promotion gate tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from app.db.database import async_session_maker
from app.models.asset_research import AssetModelRegistry
from app.schemas.asset_research import (
    AssetModelStatusTransitionRequest,
    PromotionScope,
    TermForecastRecord,
    TermMetricProjectionRecord,
)
from app.services.asset_research.model_artifacts import (
    ModelArtifactError,
    ModelArtifactStore,
    classify_head_spec_lineage,
    compute_term_forecast_head_spec_hash,
)
from app.services.asset_research.model_governance import (
    AssetModelGovernanceError,
    AssetModelGovernanceService,
)
from app.services.asset_research.promotion import (
    classify_disclosure_tier,
    has_complete_t2_metrics,
    has_matching_promotion_event,
)


def test_stable_head_spec_hash_and_content_addressed_model_artifact_store(
    tmp_path: Path,
) -> None:
    frozen_cutoff = datetime(2026, 6, 30, 0, 0, tzinfo=UTC)
    hash_usdt_1 = compute_term_forecast_head_spec_hash(
        asset_type="crypto",
        horizon_code="30d",
        primary_metric_code="crypto.binance_usdt_spot_return_ratio",
        return_basis="spot_close_return",
        price_benchmark_id="CRYPTO_SINGLE_VENUE_BINANCE_USDT",
        frozen_training_cutoff_at=frozen_cutoff,
    )
    hash_usdt_2 = compute_term_forecast_head_spec_hash(
        asset_type="crypto",
        horizon_code="30d",
        primary_metric_code="crypto.binance_usdt_spot_return_ratio",
        return_basis="spot_close_return",
        price_benchmark_id="CRYPTO_SINGLE_VENUE_BINANCE_USDT",
        frozen_training_cutoff_at=frozen_cutoff,
    )
    hash_usd_comp = compute_term_forecast_head_spec_hash(
        asset_type="crypto",
        horizon_code="30d",
        primary_metric_code="crypto.composite_usd_spot_return_ratio",
        return_basis="spot_close_return",
        price_benchmark_id="CRYPTO_COMPOSITE_SPOT_USD_V1",
        frozen_training_cutoff_at=frozen_cutoff,
    )
    assert hash_usdt_1 == hash_usdt_2 and hash_usdt_1 != hash_usd_comp
    assert classify_head_spec_lineage("term-target-v2") == "v2_stable"
    assert classify_head_spec_lineage("target-v1") == "v1_legacy_cutoff_bound"

    with pytest.raises(ModelArtifactError, match="HEAD_PRIMARY_UNIT_NOT_RATIO"):
        compute_term_forecast_head_spec_hash(
            asset_type="bond",
            horizon_code="30d",
            primary_metric_code="bond.ytm_change_bps",
            return_basis="ytm_change",
            unit="bps",
        )

    cone = TermForecastRecord(
        horizon_code="180d",
        requested_horizon_code="180d",
        effective_horizon_code="180d",
        primary_metric_code="bond.dirty_total_return_ratio",
        return_basis="dirty_total_return",
        disclosure_tier="SCENARIO_CONE_ONLY",
        return_quantiles={"p10": -0.02, "p50": 0.01, "p90": 0.03},
        head_spec_hash=hash_usdt_1,
        model_version="v2",
        calibration_version="v2",
        auxiliary_projections=[
            TermMetricProjectionRecord(
                metric_code="bond.ytm_change_bps",
                unit="bps",
                point_estimate=-4.5,
                quantiles={"p50": -4.5},
            )
        ],
    )
    assert cone.up_probability is None
    with pytest.raises(ValidationError, match="SCENARIO_CONE_ONLY"):
        TermForecastRecord(
            horizon_code="180d",
            requested_horizon_code="180d",
            effective_horizon_code="180d",
            primary_metric_code="bond.dirty_total_return_ratio",
            return_basis="dirty_total_return",
            disclosure_tier="SCENARIO_CONE_ONLY",
            up_probability=0.4,
            flat_probability=0.3,
            down_probability=0.3,
            gross_up_probability=0.5,
            head_spec_hash=hash_usdt_1,
            model_version="v2",
            calibration_version="v2",
        )

    store = ModelArtifactStore(tmp_path / "artifacts")
    saved = store.save_artifact(
        artifact_kind="pit_calibrator",
        model_version="crypto-hgb-v2",
        head_spec_hash=hash_usdt_1,
        training_cutoff_at=frozen_cutoff,
        parameters={"knots_x": [0.0, 0.5, 1.0], "knots_y": [0.0, 0.49, 1.0]},
    )
    assert store.load_artifact(saved.artifact_hash, expected_head_spec_hash=hash_usdt_1).parameters[
        "knots_y"
    ] == [0.0, 0.49, 1.0]
    with pytest.raises(ModelArtifactError, match="MODEL_ARTIFACT_HEAD_MISMATCH"):
        store.load_artifact(saved.artifact_hash, expected_head_spec_hash=hash_usd_comp)
    assert saved.storage_path is not None
    saved.storage_path.write_text(
        saved.storage_path.read_text(encoding="utf-8").replace("0.49", "0.51"),
        encoding="utf-8",
    )
    with pytest.raises(ModelArtifactError, match="MODEL_ARTIFACT_HASH_MISMATCH"):
        store.load_artifact(saved.artifact_hash)


@pytest.mark.asyncio
async def test_seven_state_disclosure_machine_and_tightened_promotion_gate() -> None:
    assert classify_disclosure_tier(asset_type="crypto", history_bar_count=12).disclosure_tier == (
        "INSUFFICIENT_DATA"
    )
    assert classify_disclosure_tier(asset_type="crypto", n_eff=8.5).disclosure_tier == (
        "SCENARIO_CONE_ONLY"
    )
    assert (
        classify_disclosure_tier(
            asset_type="crypto",
            n_eff=45.0,
            oof_evaluated=True,
            baseline_brier_score=0.22,
            oof_interval_80_coverage=0.62,
        ).disclosure_tier
        == "BASELINE_UNCALIBRATED"
    )
    assert (
        classify_disclosure_tier(
            asset_type="bond",
            n_eff=18.0,
            oof_evaluated=True,
            baseline_brier_score=0.20,
            oof_interval_80_coverage=0.81,
        ).disclosure_tier
        == "LOW_POWER_RESEARCH"
    )
    assert (
        classify_disclosure_tier(
            asset_type="crypto",
            n_eff=50.0,
            oof_evaluated=True,
            baseline_brier_score=0.22,
            oof_interval_80_coverage=0.79,
            bss_ci95_lower=-0.01,
            multiple_comparisons_controlled=True,
        ).disclosure_tier
        == "OOF_CALIBRATED"
    )

    skillful_kwargs: dict[str, Any] = {
        "asset_type": "crypto",
        "n_eff": 64.0,
        "oof_evaluated": True,
        "baseline_brier_score": 0.22,
        "oof_interval_80_coverage": 0.80,
        "bss_ci95_lower": 0.035,
        "multiple_comparisons_controlled": True,
        "matured_forward_outcomes": 65,
        "sample_count": 240,
        "unique_evaluation_days": 80,
        "mean_net_utility": 0.004,
        "delta_net_utility_ci_lower": 0.001,
        "scope_type": "POOLED",
        "max_eval_sample_share": 0.25,
        "max_training_weight": 0.25,
        "active_pooled_instrument_count": 4,
        "approvals_complete": True,
    }
    v6 = classify_disclosure_tier(**skillful_kwargs, forward_shadow_days=75)
    assert (v6.disclosure_tier, v6.registry_status) == (
        "OOF_SKILLFUL_PENDING_SHADOW",
        "SHADOW_QUALIFYING",
    )
    v7 = classify_disclosure_tier(**skillful_kwargs, forward_shadow_days=90)
    assert (v7.disclosure_tier, v7.registry_status) == ("PROMOTED_SKILLFUL", "PROMOTED")

    head_hash = "d" * 64
    scope = PromotionScope(
        scope_type="POOLED",
        asset_type="crypto",
        instrument_class="SPOT",
        canonical_id=None,
        venue="BINANCE",
        product_type="SPOT",
        quote_or_settlement_asset="USDT",
        signal_head="crypto.binance_usdt_spot_return_ratio",
        horizon_code="180d",
        scope_parameters={"cohort": "it209-08-pooled"},
    )
    base_metrics: dict[str, Any] = {
        "head_spec_hash": head_hash,
        "sample_count": 240,
        "unique_evaluation_days": 90,
        "market_regime_count": 3,
        "walk_forward_train_before_test": True,
        "overlap_purged": True,
        "embargo_applied": True,
        "vintage_data_enforced": True,
        "block_length_covers_max_overlap": True,
        "brier_score": 0.18,
        "baseline_brier_score": 0.225,
        "brier_skill_score": 0.20,
        "expected_calibration_error": 0.02,
        "reliability_reviewed": True,
        "mean_net_utility": 0.004,
        "delta_net_utility_ci_lower": 0.0005,
        "tail_risk_approved": True,
        "maximum_drawdown_approved": True,
        "coverage_approved": True,
        "data_failure_rate_approved": True,
        "multiple_comparisons_controlled": True,
        "forward_shadow_days": 90,
        "all_attempts_manifest_hash": "e" * 64,
        "evaluation_artifact_hash": "f" * 64,
        "model_card_hash": "8" * 64,
        "drift_report_hash": "9" * 64,
        "max_instrument_share": 0.26,
        "max_eval_sample_share": 0.26,
        "active_pooled_instrument_count": 4,
        "cross_instrument_extrapolation_reviewed": True,
        "n_eff": 48.0,
        "matured_forward_outcomes": 60,
        "oof_interval_80_coverage": 0.80,
        "bss_ci95_lower": 0.03,
    }
    record = AssetModelRegistry(
        promotion_scope_key=scope.scope_key(),
        promotion_scope_type="POOLED",
        asset_type="crypto",
        instrument_class="SPOT",
        canonical_id_scope=None,
        venue_scope="BINANCE",
        product_type_scope="SPOT",
        scope_parameters_json={"cohort": "it209-08-pooled", "quote_or_settlement_asset": "USDT"},
        signal_head=scope.signal_head,
        horizon_code="180d",
        head_spec_hash=head_hash,
        target_spec_version="term-target-v2",
        scoreability_rule_version="term-scoreability-v2",
        baseline_version="dual-baseline-v2",
        policy_version="policy-v2",
        model_version="crypto-pooled-v2",
        probability_artifact_hash="1" * 64,
        calibration_version="pit-cal-v2",
        calibration_artifact_hash="2" * 64,
        training_cutoff_at=datetime(2026, 6, 1, tzinfo=UTC),
        status="SHADOW_ONLY",
        metrics_json=base_metrics,
        approval_set_json=dict.fromkeys(
            ("model_quality", "product", "compliance", "data_license", "security"), True
        ),
        evidence_uri="evidence://it209-08/pooled.json",
        evidence_content_hash="3" * 64,
        effective_from=datetime(2026, 6, 1, tzinfo=UTC),
    )
    assert not has_complete_t2_metrics(record, approved_at=datetime(2026, 9, 5, tzinfo=UTC))
    record.metrics_json = {
        **base_metrics,
        "max_instrument_share": 0.25,
        "max_eval_sample_share": 0.25,
    }
    assert has_complete_t2_metrics(record, approved_at=datetime(2026, 9, 5, tzinfo=UTC))

    async with async_session_maker() as db:
        db.add(record)
        await db.flush()
        gov = AssetModelGovernanceService(db)
        with pytest.raises(AssetModelGovernanceError, match="MODEL_STATUS_TRANSITION_INVALID"):
            await gov.transition_model_scope(
                registry_id=record.id,
                actor_id="u-gov-08",
                request=AssetModelStatusTransitionRequest(
                    to_status="PROMOTED",
                    reason_codes=["COMMON.T2_GATE_PASSED"],
                ),
            )
        await db.execute(
            text(
                "INSERT OR IGNORE INTO users (id, username, email, hashed_password) "
                "VALUES ('u-gov-08', 'u_gov_08', 'u_gov_08@example.test', 'hash')"
            )
        )
        qual = await gov.transition_model_scope(
            registry_id=record.id,
            actor_id="u-gov-08",
            request=AssetModelStatusTransitionRequest(
                to_status="SHADOW_QUALIFYING",
                reason_codes=["COMMON.OOF_SKILLFUL_QUALIFIED"],
            ),
        )
        assert qual.model_scope.status == "SHADOW_QUALIFYING"
        prom = await gov.transition_model_scope(
            registry_id=record.id,
            actor_id="u-gov-08",
            request=AssetModelStatusTransitionRequest(
                to_status="PROMOTED",
                reason_codes=["COMMON.T2_GATE_PASSED"],
            ),
        )
        assert prom.model_scope.status == "PROMOTED"
        assert await has_matching_promotion_event(db, record=record, as_of_at=datetime.now(UTC))
        await db.rollback()
