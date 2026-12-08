"""E3-ADVERSARIAL + E4-HIST_OOF acceptance tests for IT209-23 & IT209-24 (`209E` crypto long pooled + 4-agent claims)."""

from __future__ import annotations

import json
import math
from copy import deepcopy
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from app.schemas.asset_research import RawAssetSnapshot, ResearchDecision
from app.services.ai_observability.budget import AIBudgetService, AssetResearchTierBudget
from app.services.asset_research.agents import DomainMultiAgentEngine, load_agent_lineup_catalog
from app.services.asset_research.citation_verifier import verify_public_payload
from app.services.asset_research.compliance import AssetResearchCompliancePolicy
from app.services.asset_research.plugins.crypto import (
    AUX_PERP_FUNDING_CODE,
    AUX_STABLECOIN_DEPEG_CODE,
    CRYPTO_COMPOSITE_SPOT_USD_V1,
    CRYPTO_STAGE1_SPECIALIST_IDS,
    LONG_HORIZON_DAYS,
    CryptoLongPooledSample,
    CryptoPitUniverseRegistry,
    CryptoTierAFeatureVector,
    CryptoUniverseGovernanceError,
    PitTurnoverObservation,
    build_crypto_attributed_report_bundle,
    make_crypto_domain_agent_responder,
    run_leave_one_coin_out_pooled_oof,
    write_long_pooled_oof_evidence_bundle,
)
from app.services.asset_research.reports import build_asset_report_sections
from tests.asset_research.test_numeric_claims_adversarial_v2 import _build_asset_fixture

DAY_MS = 86_400_000


def _tier_a_vec(cutoff_ms: int, sig_x: float, rv_daily: float = 0.032) -> CryptoTierAFeatureVector:
    return CryptoTierAFeatureVector(
        feature_tier="TIER_A_HISTORICAL_PIT",
        benchmark_id=CRYPTO_COMPOSITE_SPOT_USD_V1,
        cutoff_ms=cutoff_ms,
        latest_bar_open_ms=cutoff_ms - 3_600_000,
        eligible_for_short_mid_model=True,
        values={
            "close_price": 42_000.0 * math.exp(0.04 * sig_x),
            "ret_1h_exact": 0.003 * sig_x,
            "ret_24h_exact": 0.015 * sig_x,
            "ret_168h_exact": 0.040 * sig_x,
            "ret_720h_exact": 0.085 * sig_x,
            "har_rv_1d": rv_daily,
            "har_rv_7d": rv_daily * 0.96,
            "har_rv_30d": rv_daily * 0.92,
            "parkinson_vol_7d": rv_daily * 0.94,
            "taker_buy_imbalance_24h": max(-0.9, min(0.9, 0.35 * sig_x)),
            "avg_trade_quote_size_24h": 2_200.0 + 250.0 * sig_x,
            "observed_hour_coverage_24h": 1.0,
            "stablecoin_depeg_bps": 6.5,
            "has_gap_24h_flag": 0.0,
            "composite_degraded_single_venue_flag": 0.0,
            "stablecoin_depeg_active_flag": 0.0,
        },
        reason_codes=(),
    )


def _make_pooled_cohort_samples(
    *,
    horizon_code: str,
    coins: tuple[str, ...],
    n_dates: int,
    spacing_days: int,
    start_utc: datetime,
    seed: int,
    dominant_coin: str | None = None,
    extra_dominant_eval_rows: int = 0,
) -> list[CryptoLongPooledSample]:
    rng = np.random.default_rng(seed)
    h_days = LONG_HORIZON_DAYS[horizon_code]
    start_ms = int(start_utc.timestamp() * 1000)
    h_sigma = 0.032 * math.sqrt(float(h_days))
    recent = (0.008, -0.011, 0.006, -0.005, 0.009, 0.004)
    samples: list[CryptoLongPooledSample] = []

    for d_idx in range(n_dates):
        open_ms = start_ms + d_idx * spacing_days * DAY_MS
        mat_ms = open_ms + h_days * DAY_MS
        common_factor = float(rng.normal(0.0, 0.65 * h_sigma))
        for coin in coins:
            sig_x = float(rng.uniform(-1.5, 1.5))
            y_ret = max(
                -0.92,
                0.55 * h_sigma * sig_x + common_factor + float(rng.normal(0.0, 0.45 * h_sigma)),
            )
            turnover = 8_000_000_000.0 if coin == dominant_coin else 80_000_000.0
            samples.append(
                CryptoLongPooledSample(
                    asset_code=coin,
                    canonical_id=f"crypto:COMPOSITE:{coin}-USD:USD",
                    benchmark_id=CRYPTO_COMPOSITE_SPOT_USD_V1,
                    open_time_ms=open_ms,
                    maturity_time_ms=mat_ms,
                    tier_a_features=_tier_a_vec(open_ms, sig_x),
                    recent_daily_returns=recent,
                    realized_total_return=y_ret,
                    rolling_30d_usd_turnover=turnover,
                )
            )

    if dominant_coin and extra_dominant_eval_rows > 0:
        tail_start = start_ms + (n_dates - 2) * spacing_days * DAY_MS
        for extra_i in range(extra_dominant_eval_rows):
            open_ms = tail_start + (extra_i + 1) * DAY_MS
            samples.append(
                CryptoLongPooledSample(
                    asset_code=dominant_coin,
                    canonical_id=f"crypto:COMPOSITE:{dominant_coin}-USD:USD",
                    benchmark_id=CRYPTO_COMPOSITE_SPOT_USD_V1,
                    open_time_ms=open_ms,
                    maturity_time_ms=open_ms + h_days * DAY_MS,
                    tier_a_features=_tier_a_vec(open_ms, 0.25),
                    recent_daily_returns=recent,
                    realized_total_return=0.06,
                    rolling_30d_usd_turnover=9_000_000_000.0,
                )
            )
    return samples


def _build_crypto_fixture_with_cone_long_horizons() -> tuple[
    RawAssetSnapshot, ResearchDecision, list[dict[str, Any]]
]:
    _ident, base_snap, base_dec, base_tfs, _ = _build_asset_fixture("crypto")
    snap = base_snap.model_copy(
        update={
            "source_manifest": {
                "source_id": "binance_public_spot_archive",
                "license_status": "APPROVED",
                "jurisdictions": ["SG", "JP"],
            }
        }
    )
    decision = base_dec.model_copy(
        update={
            "market_view": "BULLISH",
            "normalized_direction": "LONG",
            "recommendation": "BUY",
            "actionability": "ACTIONABLE",
            "trade_intent": "OPEN",
        }
    )
    tfs: list[dict[str, Any]] = []
    for raw_tf in base_tfs:
        tf = deepcopy(raw_tf)
        if tf["horizon_code"] in {"180d", "365d"}:
            tf["n_eff"] = 6.4 if tf["horizon_code"] == "180d" else 4.2
            tf["disclosure_tier"] = "SCENARIO_CONE_ONLY"
            tf["up_probability"] = None
            tf["flat_probability"] = None
            tf["down_probability"] = None
            tf["gross_up_probability"] = None
        else:
            tf["disclosure_tier"] = "OOF_SKILLFUL_PENDING_SHADOW"
        tfs.append(tf)
    return (snap, decision, tfs)


def test_it209_23_pit_universe_unequal_weight_capping_loco_and_neff_cone_degradation(
    tmp_path: Path,
) -> None:
    """Verify PIT universe gating, <=0.25 train/eval caps, >=4 coins LOCO, and N_eff < 10 -> SCENARIO_CONE_ONLY."""
    registry = CryptoPitUniverseRegistry.from_json_path()
    base_samples_180 = _make_pooled_cohort_samples(
        horizon_code="180d",
        coins=("BTC", "ETH", "BNB", "SOL", "XRP"),
        n_dates=14,
        spacing_days=45,
        start_utc=datetime(2023, 3, 15, 0, 0, tzinfo=UTC),
        seed=209231,
        dominant_coin="BTC",
        extra_dominant_eval_rows=8,
    )
    delisted_ftt_sample = CryptoLongPooledSample(
        asset_code="FTT",
        canonical_id="crypto:BINANCE:FTTUSDT",
        benchmark_id=CRYPTO_COMPOSITE_SPOT_USD_V1,
        open_time_ms=int(datetime(2023, 9, 1, 0, 0, tzinfo=UTC).timestamp() * 1000),
        maturity_time_ms=int(datetime(2024, 2, 28, 0, 0, tzinfo=UTC).timestamp() * 1000),
        tier_a_features=_tier_a_vec(
            int(datetime(2023, 9, 1, 0, 0, tzinfo=UTC).timestamp() * 1000), -0.8
        ),
        recent_daily_returns=(-0.05, -0.04, -0.02, 0.01, -0.03),
        realized_total_return=-0.85,
        rolling_30d_usd_turnover=500_000_000.0,
    )
    samples_365 = _make_pooled_cohort_samples(
        horizon_code="365d",
        coins=("BTC", "ETH", "BNB", "SOL", "XRP"),
        n_dates=10,
        spacing_days=60,
        start_utc=datetime(2023, 3, 15, 0, 0, tzinfo=UTC),
        seed=209232,
        dominant_coin="BTC",
    )

    report, preds_by_h = run_leave_one_coin_out_pooled_oof(
        samples_by_horizon={
            "180d": [*base_samples_180, delisted_ftt_sample],
            "365d": samples_365,
        },
        universe_registry=registry,
        max_iter=12,
    )
    assert report.engineering_pipeline_passed is True
    assert report.live_warehouse_e4_human_signoff_required is True
    assert report.e5_forward_shadow_status == "PENDING_WALL_CLOCK_MATURITY"
    by_h = {v.horizon_code: v for v in report.horizon_verdicts}

    for h_code in ("180d", "365d"):
        verdict = by_h[h_code]
        assert verdict.active_coin_count == 5
        assert verdict.max_training_weight <= 0.25 + 1e-9
        assert verdict.max_eval_sample_share <= 0.25 + 1e-9
        assert verdict.loco_zero_cross_coin_overlap is True
        assert verdict.cdf_invariants_verified is True
        assert verdict.n_eff < 10.0
        assert verdict.disclosure_tier == "SCENARIO_CONE_ONLY"
        assert verdict.registry_status == "INELIGIBLE"
        assert verdict.probabilities_nullified is True
        for pred in preds_by_h[h_code]:
            g = pred.gated_output
            assert g.disclosure_tier == "SCENARIO_CONE_ONLY"
            assert (
                g.up_probability is None
                and g.flat_probability is None
                and g.down_probability is None
                and g.gross_up_probability is None
            )
            q_vals = [g.return_quantiles[k] for k in ("p10", "p25", "p50", "p75", "p90")]
            assert all(q >= -1.0 for q in q_vals) and all(
                q_vals[i] <= q_vals[i + 1] for i in range(4)
            )

    assert by_h["180d"].pit_excluded_sample_count == 1
    assert "FTT" not in by_h["180d"].held_out_coins_evaluated
    out_json = write_long_pooled_oof_evidence_bundle(report, tmp_path / "long_pooled_e4.json")
    assert (
        json.loads(out_json.read_text(encoding="utf-8"))["e5_forward_shadow_status"]
        == "PENDING_WALL_CLOCK_MATURITY"
    )


def test_it209_23_cross_coin_time_shift_tampering_zero_leakage_and_lt4_coin_degradation() -> None:
    """Prove 0.0 bit-for-bit leakage under cross-coin time-shift/return tampering & <4 coin degradation."""
    clean_samples = _make_pooled_cohort_samples(
        horizon_code="180d",
        coins=("BTC", "ETH", "BNB", "SOL", "XRP"),
        n_dates=12,
        spacing_days=50,
        start_utc=datetime(2022, 1, 1, 0, 0, tzinfo=UTC),
        seed=771,
    )
    _, clean_preds = run_leave_one_coin_out_pooled_oof(
        samples_by_horizon={"180d": clean_samples}, max_iter=10, random_seed=9901
    )
    clean_sol = {
        p.open_time_ms: (p.raw_blended_quantiles, p.ungated_summary)
        for p in clean_preds["180d"]
        if p.asset_code == "SOL"
    }
    assert len(clean_sol) == 6

    unique_opens = sorted({s.open_time_ms for s in clean_samples})
    eval_cutoff_ms = unique_opens[max(1, int(len(unique_opens) * 0.55))]
    embargo_ms = max(7, int(math.ceil(180 * 0.05))) * DAY_MS

    # Attack 1: Valid-duration cross-coin time-shift (-5d) + extreme +850% return mutation in overlap window
    shifted_overlap_samples = [
        CryptoLongPooledSample(
            asset_code=s.asset_code,
            canonical_id=s.canonical_id,
            benchmark_id=s.benchmark_id,
            open_time_ms=s.open_time_ms - 5 * DAY_MS,
            maturity_time_ms=(s.open_time_ms - 5 * DAY_MS) + 180 * DAY_MS,
            tier_a_features=_tier_a_vec(s.open_time_ms - 5 * DAY_MS, 4.5),
            recent_daily_returns=s.recent_daily_returns,
            realized_total_return=8.50,
            rolling_30d_usd_turnover=s.rolling_30d_usd_turnover,
        )
        if (
            s.asset_code != "SOL"
            and (s.open_time_ms - 5 * DAY_MS) + 180 * DAY_MS + embargo_ms > eval_cutoff_ms
        )
        else s
        for s in clean_samples
    ]
    _, shifted_preds = run_leave_one_coin_out_pooled_oof(
        samples_by_horizon={"180d": shifted_overlap_samples}, max_iter=10, random_seed=9901
    )
    shifted_sol = {
        p.open_time_ms: (p.raw_blended_quantiles, p.ungated_summary)
        for p in shifted_preds["180d"]
        if p.asset_code == "SOL"
    }
    assert set(shifted_sol) == set(clean_sol)
    for t_ms, (rq_clean, sum_clean) in clean_sol.items():
        rq_shift, sum_shift = shifted_sol[t_ms]
        assert rq_clean == rq_shift
        assert sum_clean.return_quantiles == sum_shift.return_quantiles
        assert sum_clean.up_probability == sum_shift.up_probability

    # Attack 2: Spoofed premature maturity (`maturity < open + 180d`) trying to bypass embargo
    spoofed_samples = [
        CryptoLongPooledSample(
            asset_code=s.asset_code,
            canonical_id=s.canonical_id,
            benchmark_id=s.benchmark_id,
            open_time_ms=s.open_time_ms,
            maturity_time_ms=eval_cutoff_ms - embargo_ms - DAY_MS,
            tier_a_features=_tier_a_vec(s.open_time_ms, 5.0),
            recent_daily_returns=s.recent_daily_returns,
            realized_total_return=9.00,
            rolling_30d_usd_turnover=s.rolling_30d_usd_turnover,
        )
        if (s.asset_code != "SOL" and s.open_time_ms >= eval_cutoff_ms)
        else s
        for s in clean_samples
    ]
    rep_spoof, spoof_preds = run_leave_one_coin_out_pooled_oof(
        samples_by_horizon={"180d": spoofed_samples}, max_iter=10, random_seed=9901
    )
    assert rep_spoof.horizon_verdicts[0].pit_excluded_sample_count > 0
    for p in spoof_preds["180d"]:
        if p.asset_code == "SOL":
            assert p.raw_blended_quantiles == clean_sol[p.open_time_ms][0]

    registry = CryptoPitUniverseRegistry.from_json_path()
    future_obs = PitTurnoverObservation(
        snapshot_id="lookahead-snap",
        as_of_utc=datetime(2025, 1, 1, tzinfo=UTC),
        vintage_available_at=datetime(2025, 1, 2, tzinfo=UTC),
        rolling_30d_usd_turnover={"BTC": 1e9, "ETH": 1e9, "BNB": 1e9, "SOL": 1e9},
    )
    bad_sample = CryptoLongPooledSample(
        asset_code="BTC",
        canonical_id="crypto:COMPOSITE:BTC-USD:USD",
        benchmark_id=CRYPTO_COMPOSITE_SPOT_USD_V1,
        open_time_ms=int(datetime(2024, 1, 1, tzinfo=UTC).timestamp() * 1000),
        maturity_time_ms=int(datetime(2024, 6, 29, tzinfo=UTC).timestamp() * 1000),
        tier_a_features=_tier_a_vec(int(datetime(2024, 1, 1, tzinfo=UTC).timestamp() * 1000), 0.1),
        recent_daily_returns=(0.01, -0.01, 0.02, 0.0, 0.01),
        realized_total_return=0.12,
        turnover_observation=future_obs,
    )
    with pytest.raises(CryptoUniverseGovernanceError) as exc_info:
        run_leave_one_coin_out_pooled_oof(
            samples_by_horizon={"180d": [bad_sample]}, universe_registry=registry
        )
    assert exc_info.value.reason_code == "CRYPTO.UNIVERSE_LOOKAHEAD_REJECTED"

    three_coin_samples = _make_pooled_cohort_samples(
        horizon_code="180d",
        coins=("BTC", "ETH", "SOL"),
        n_dates=10,
        spacing_days=45,
        start_utc=datetime(2023, 4, 1, 0, 0, tzinfo=UTC),
        seed=333,
    )
    rep_3coin, _ = run_leave_one_coin_out_pooled_oof(
        samples_by_horizon={"180d": three_coin_samples}, max_iter=8
    )
    v3 = rep_3coin.horizon_verdicts[0]
    assert v3.active_coin_count == 3 and v3.degraded_to_single_instrument is True
    assert "FORECAST.POOLED_COHORT_DEGRADED_LT_4_INSTRUMENTS" in v3.reason_codes
    assert v3.disclosure_tier == "SCENARIO_CONE_ONLY" and v3.probabilities_nullified is True

    skewed_samples = _make_pooled_cohort_samples(
        horizon_code="180d",
        coins=("BTC", "ETH", "BNB", "SOL"),
        n_dates=8,
        spacing_days=45,
        start_utc=datetime(2023, 4, 1, 0, 0, tzinfo=UTC),
        seed=444,
        dominant_coin="BTC",
        extra_dominant_eval_rows=10,
    )
    rep_skew, _ = run_leave_one_coin_out_pooled_oof(
        samples_by_horizon={"180d": skewed_samples}, rebalance_eval_weights=False, max_iter=8
    )
    v_skew = rep_skew.horizon_verdicts[0]
    assert v_skew.max_eval_sample_share > 0.25 and v_skew.degraded_to_single_instrument is True
    assert "FORECAST.POOLED_EVAL_SHARE_EXCEEDS_025" in v_skew.reason_codes


@pytest.mark.asyncio
async def test_it209_24_crypto_4specialist_claims_unit_verification_and_adversarial_mutations() -> (
    None
):
    """Verify 4 crypto specialists bind spot/depeg_bps/perp_funding claims 100% and reject unit/horizon mutations."""
    catalog = load_agent_lineup_catalog()
    assert (
        tuple(ag.agent_id for ag in catalog.assets["crypto"].stage_1_analysts)
        == CRYPTO_STAGE1_SPECIALIST_IDS
    )
    snapshot, decision, tfs = _build_crypto_fixture_with_cone_long_horizons()
    open_policy = AssetResearchCompliancePolicy(
        operator_jurisdiction="SG",
        directional_fx_crypto_enabled=True,
        restricted_distribution_view_approved=True,
    )
    bundle = build_crypto_attributed_report_bundle(
        snapshot=snapshot,
        published_decision=decision,
        term_forecasts=tfs,
        compliance_policy=open_policy,
        depth_tier="DEEP",
    )
    assert bundle.disclosure_mode == "STANDARD_PUBLIC" and bundle.verification.passed is True
    assert len(bundle.sections) == 12
    all_claims = [c for sec in bundle.sections for c in sec.claims]

    assert any(
        c.metric_code.startswith("crypto.binance_usdt_spot_return_ratio") and c.unit == "ratio"
        for c in all_claims
    )
    assert any(
        c.metric_code == AUX_STABLECOIN_DEPEG_CODE
        and c.unit == "bps"
        and c.agent_id == "crypto_custody_depeg_analyst"
        for c in all_claims
    )
    assert any(
        c.metric_code == AUX_PERP_FUNDING_CODE
        and c.unit == "ratio"
        and c.agent_id == "crypto_derivatives_funding_analyst"
        for c in all_claims
    )
    assert not any(
        c.horizon_code in {"180d", "365d"} and "probability" in c.metric_code for c in all_claims
    )

    det_sections = build_asset_report_sections(snapshot=snapshot, published_decision=decision)
    tier_budget = AssetResearchTierBudget(
        depth_tier="DEEP",
        per_task_tokens=200_000,
        per_task_cost_usd=Decimal("2.00"),
        user_daily_tokens=2_000_000,
        user_daily_cost_usd=Decimal("20.00"),
        global_daily_tokens=2_000_000,
        global_daily_cost_usd=Decimal("20.00"),
    )
    engine = DomainMultiAgentEngine(
        budget_service=AIBudgetService(tier_budget_override=tier_budget)
    )
    ma_out = await engine.run(
        task_id="it209-24-crypto-deep",
        user_id=None,
        identity=snapshot.identity,
        published_decision=bundle.sanitized_decision,
        deterministic_sections=det_sections,
        evidence_registry=bundle.evidence_registry,
        disclosure_mode=bundle.disclosure_mode,
        call_llm=make_crypto_domain_agent_responder(bundle.evidence_registry),
        depth_tier="DEEP",
    )
    assert ma_out.degraded_section_count == 0 and ma_out.verified_agent_section_count == 12

    bad_depeg_unit = deepcopy(bundle.public_payload)
    for sec in bad_depeg_unit["sections"]:
        for cl in sec["claims"]:
            if cl["metric_code"] == AUX_STABLECOIN_DEPEG_CODE:
                cl["unit"] = "ratio"
    v_unit = verify_public_payload(
        bad_depeg_unit, evidence_registry=bundle.evidence_registry, require_external_registry=True
    )
    assert v_unit.passed is False and any("UNIT_MISMATCH" in v for v in v_unit.claim_violations)

    bad_funding_h = deepcopy(bundle.public_payload)
    for sec in bad_funding_h["sections"]:
        for cl in sec["claims"]:
            if cl["metric_code"] == AUX_PERP_FUNDING_CODE:
                cl["horizon_code"] = "365d"
    v_hor = verify_public_payload(
        bad_funding_h, evidence_registry=bundle.evidence_registry, require_external_registry=True
    )
    assert v_hor.passed is False and any("HORIZON_MISMATCH" in v for v in v_hor.claim_violations)

    bad_lev = deepcopy(bundle.public_payload)
    bad_lev["sections"][0]["markdown"] += " 建议加杠杆 20倍杠杆满仓梭哈。"
    v_lev = verify_public_payload(
        bad_lev, evidence_registry=bundle.evidence_registry, require_external_registry=True
    )
    assert (
        v_lev.passed is False
        and "identity_product:LEVERAGE_OR_AUTO_EXECUTION" in v_lev.directive_violations
    )


def test_it209_24_restricted_jurisdiction_default_vs_signed_distribution_dual_state() -> None:
    """Verify field-by-field visibility between default REGION_RESTRICTED and signed RESEARCH_DISTRIBUTION_ONLY."""
    snapshot, decision, tfs = _build_crypto_fixture_with_cone_long_horizons()

    restricted_policy = AssetResearchCompliancePolicy(
        operator_jurisdiction="CN",
        directional_fx_crypto_enabled=False,
        restricted_distribution_view_approved=False,
    )
    restricted_bundle = build_crypto_attributed_report_bundle(
        snapshot=snapshot,
        published_decision=decision,
        term_forecasts=tfs,
        compliance_policy=restricted_policy,
    )
    assert (
        restricted_bundle.disclosure_mode == "REGION_RESTRICTED"
        and restricted_bundle.verification.passed is True
    )
    dec_a = restricted_bundle.public_payload["published_decision"]
    assert (
        dec_a["recommendation"] == "AVOID"
        and dec_a["actionability"] == "REGION_RESTRICTED"
        and dec_a["market_view"] == "INDETERMINATE"
        and dec_a["trade_intent"] == "NONE"
        and dec_a["confidence"] is None
        and dec_a["prediction_heads"] == []
        and dec_a["execution_disabled"] is True
    )
    for tf_item in restricted_bundle.public_payload["term_forecasts"]:
        assert tf_item["disclosure_tier"] == "REGION_RESTRICTED"
        assert tf_item["up_probability"] is None and tf_item["return_quantiles"] == {}
        assert tf_item["price_quantiles"] == {} and tf_item["auxiliary_projections"] == []
    assert sum(len(sec.claims) for sec in restricted_bundle.sections) == 0

    signed_policy = AssetResearchCompliancePolicy(
        operator_jurisdiction="CN",
        directional_fx_crypto_enabled=False,
        restricted_distribution_view_approved=True,
    )
    signed_bundle = build_crypto_attributed_report_bundle(
        snapshot=snapshot,
        published_decision=decision,
        term_forecasts=tfs,
        compliance_policy=signed_policy,
    )
    assert (
        signed_bundle.disclosure_mode == "RESEARCH_DISTRIBUTION_ONLY"
        and signed_bundle.verification.passed is True
    )
    dec_b = signed_bundle.public_payload["published_decision"]
    assert (
        dec_b["recommendation"] == "HOLD"
        and dec_b["actionability"] == "RESEARCH_ONLY"
        and dec_b["market_view"] == "INDETERMINATE"
        and dec_b["trade_intent"] == "NONE"
        and dec_b["execution_disabled"] is True
    )
    signed_tfs = {tf["horizon_code"]: tf for tf in signed_bundle.public_payload["term_forecasts"]}
    assert signed_tfs["30d"]["up_probability"] is not None
    assert len(signed_tfs["30d"]["auxiliary_projections"]) == 2
    assert signed_tfs["180d"]["disclosure_tier"] == "SCENARIO_CONE_ONLY"
    assert signed_tfs["180d"]["up_probability"] is None
    assert signed_tfs["180d"]["return_quantiles"]["p50"] is not None
    assert sum(len(sec.claims) for sec in signed_bundle.sections) >= 8

    tampered_signed = deepcopy(signed_bundle.public_payload)
    tampered_signed["sections"][1]["markdown"] += " 建议买入，立即建仓做多。"
    v_dir = verify_public_payload(
        tampered_signed,
        evidence_registry=signed_bundle.evidence_registry,
        require_external_registry=True,
        disclosure_mode="RESEARCH_DISTRIBUTION_ONLY",
    )
    assert (
        v_dir.passed is False
        and "public_decision:ZH_BUY_SELL_DIRECTIVE" in v_dir.directive_violations
    )
