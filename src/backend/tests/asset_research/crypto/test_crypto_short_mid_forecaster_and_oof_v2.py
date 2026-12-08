"""Unit and E4-HIST_OOF contract tests for IT209-21 & IT209-22 (`1d/7d/30d/90d` crypto OOF)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from app.services.asset_research.plugins.crypto import (
    CRYPTO_COMPOSITE_SPOT_USD_V1,
    SHORT_MID_HORIZON_DAYS,
    SHORT_MID_HORIZONS,
    CryptoShortMidDirectForecaster,
    CryptoShortMidTrainingSample,
    CryptoTierAFeatureVector,
    HarGjrGarchScaleModel,
    run_crypto_short_mid_walk_forward_oof,
    write_short_mid_oof_evidence_bundle,
)
from app.services.asset_research.trial_ledger import (
    HypothesisPValueRecord,
    TrialLedger,
    benjamini_hochberg_fdr,
)

DAY_MS = 86_400_000


def _synthetic_tier_a_vector(
    *,
    cutoff_ms: int,
    signal_x: float,
    rv_daily: float,
    degraded: bool = False,
    depeg_active: bool = False,
) -> CryptoTierAFeatureVector:
    return CryptoTierAFeatureVector(
        feature_tier="TIER_A_HISTORICAL_PIT",
        benchmark_id=CRYPTO_COMPOSITE_SPOT_USD_V1,
        cutoff_ms=cutoff_ms,
        latest_bar_open_ms=cutoff_ms - 3_600_000,
        eligible_for_short_mid_model=True,
        values={
            "close_price": 50_000.0 * math.exp(0.05 * signal_x),
            "ret_1h_exact": 0.004 * signal_x,
            "ret_24h_exact": 0.018 * signal_x,
            "ret_168h_exact": 0.045 * signal_x,
            "ret_720h_exact": 0.080 * signal_x,
            "har_rv_1d": rv_daily,
            "har_rv_7d": rv_daily * 0.95,
            "har_rv_30d": rv_daily * 0.90,
            "parkinson_vol_7d": rv_daily * 0.92,
            "taker_buy_imbalance_24h": max(-0.95, min(0.95, 0.45 * signal_x)),
            "avg_trade_quote_size_24h": 2_400.0 + 300.0 * signal_x,
            "observed_hour_coverage_24h": 1.0,
            "stablecoin_depeg_bps": 68.0 if depeg_active else 4.0,
            "has_gap_24h_flag": 0.0,
            "composite_degraded_single_venue_flag": 1.0 if degraded else 0.0,
            "stablecoin_depeg_active_flag": 1.0 if depeg_active else 0.0,
        },
        reason_codes=(),
    )


def _generate_horizon_samples(
    *,
    horizon_code: str,
    n_samples: int,
    spacing_days: int,
    signal_strength: float,
    noise_sigma_daily: float,
    seed: int,
    distort_scale: float = 1.0,
) -> list[CryptoShortMidTrainingSample]:
    """Generate non-fabricated PIT training/OOF observations with controllable signal-to-noise."""
    rng = np.random.default_rng(seed)
    h_days = SHORT_MID_HORIZON_DAYS[horizon_code]
    base_ms = 1_546_300_800_000  # 2019-01-01T00:00:00Z
    horizon_sigma = noise_sigma_daily * math.sqrt(float(h_days))

    out: list[CryptoShortMidTrainingSample] = []
    recent_rets = [0.005, -0.012, 0.008, -0.004, 0.006]
    for idx in range(n_samples):
        open_ms = base_ms + idx * spacing_days * DAY_MS
        mat_ms = open_ms + h_days * DAY_MS
        sig_x = float(rng.uniform(-1.6, 1.6))
        rv_d = noise_sigma_daily * (1.15 if sig_x < -0.5 else 0.95)
        eps = float(rng.normal(0.0, horizon_sigma * distort_scale))
        # Bounded above -0.95 so realized spot return always lives in [-1.0, +inf)
        y_ret = max(-0.95, signal_strength * horizon_sigma * sig_x + eps)
        vec = _synthetic_tier_a_vector(
            cutoff_ms=open_ms,
            signal_x=sig_x,
            rv_daily=rv_d,
            degraded=(idx % 19 == 0),
            depeg_active=(idx % 29 == 0),
        )
        out.append(
            CryptoShortMidTrainingSample(
                open_time_ms=open_ms,
                maturity_time_ms=mat_ms,
                tier_a_features=vec,
                recent_daily_returns=tuple(recent_rets),
                realized_total_return=y_ret,
            )
        )
    return out


def test_it209_21_direct_multi_horizon_bitwise_reproducibility_and_cdf_invariants() -> None:
    rng = np.random.default_rng(20921)
    daily_rets = rng.normal(0.0, 0.032, size=90).tolist()
    rv1 = np.abs(rng.normal(0.032, 0.006, size=90)).tolist()
    rv7 = np.abs(rng.normal(0.031, 0.004, size=90)).tolist()
    rv30 = np.abs(rng.normal(0.030, 0.003, size=90)).tolist()

    scale_a = HarGjrGarchScaleModel.fit(
        daily_returns=daily_rets,
        har_rv_1d=rv1,
        har_rv_7d=rv7,
        har_rv_30d=rv30,
    )
    scale_b = HarGjrGarchScaleModel.from_payload(scale_a.to_payload())
    assert scale_a.persistence < 0.995
    assert scale_a.omega > 0.0
    assert scale_a.to_payload() == scale_b.to_payload()

    model_1 = CryptoShortMidDirectForecaster(scale_model=scale_a, random_seed=20921, max_iter=25)
    model_2 = CryptoShortMidDirectForecaster(scale_model=scale_b, random_seed=20921, max_iter=25)

    for h_idx, h_code in enumerate(SHORT_MID_HORIZONS):
        samples = _generate_horizon_samples(
            horizon_code=h_code,
            n_samples=84,
            spacing_days=2,
            signal_strength=1.1,
            noise_sigma_daily=0.028,
            seed=700 + h_idx,
        )
        train_s, cal_s = samples[:56], samples[56:]
        model_1.fit_horizon(horizon_code=h_code, train_samples=train_s, calibration_samples=cal_s)
        model_2.fit_horizon(horizon_code=h_code, train_samples=train_s, calibration_samples=cal_s)

    probe_feat = _synthetic_tier_a_vector(
        cutoff_ms=1_725_000_000_000,
        signal_x=0.85,
        rv_daily=0.034,
        degraded=True,
        depeg_active=True,
    )
    preds_1 = model_1.predict_all_horizons(
        tier_a_features=probe_feat,
        recent_daily_returns=(-0.025, -0.018, 0.009),
        cost_rate_assumed=0.002,
        reference_price=58_000.0,
    )
    preds_2 = model_2.predict_all_horizons(
        tier_a_features=probe_feat,
        recent_daily_returns=(-0.025, -0.018, 0.009),
        cost_rate_assumed=0.002,
        reference_price=58_000.0,
    )

    assert set(preds_1.keys()) == set(SHORT_MID_HORIZONS)
    for h_code in SHORT_MID_HORIZONS:
        p1 = preds_1[h_code]
        p2 = preds_2[h_code]
        # Bit-for-bit identical deterministic single-thread reproduction
        assert p1.raw_return_quantiles == p2.raw_return_quantiles
        assert p1.conformal_offsets == p2.conformal_offsets
        assert p1.summary.up_probability == p2.summary.up_probability
        assert p1.summary.flat_probability == p2.summary.flat_probability
        assert p1.summary.down_probability == p2.summary.down_probability
        assert p1.summary.gross_up_probability == p2.summary.gross_up_probability
        assert p1.summary.return_quantiles == p2.summary.return_quantiles
        assert p1.summary.price_quantiles == p2.summary.price_quantiles

        # Section 4.1 mathematical invariants
        s = p1.summary
        assert abs((s.up_probability + s.flat_probability + s.down_probability) - 1.0) <= 1e-9
        assert 0.0 <= s.up_probability <= s.gross_up_probability <= 1.0
        rq = [s.return_quantiles[k] for k in ("p10", "p25", "p50", "p75", "p90")]
        pq = [s.price_quantiles[k] for k in ("p10", "p25", "p50", "p75", "p90")]
        assert all(q >= -1.0 for q in rq)
        assert all(rq[i] <= rq[i + 1] for i in range(4))
        assert all(pq[i] <= pq[i + 1] for i in range(4))
        assert all(px >= 0.0 for px in pq)


def test_it209_22_four_horizons_with_one_challenge_failure_separates_engineering_from_skill(
    tmp_path: Path,
) -> None:
    """Verify 1d/7d/30d win dual baselines (`OOF_SKILLFUL_PENDING_SHADOW`) while 90d fails (`OOF_CALIBRATED`)."""
    # Spacing exceeds horizon_days/2 so 3-stage nested purged folds retain >= 45 matured active buckets (N_eff >= 30)
    samples_map = {
        ("BTC", "1d"): _generate_horizon_samples(
            horizon_code="1d",
            n_samples=210,
            spacing_days=2,
            signal_strength=2.1,
            noise_sigma_daily=0.025,
            seed=9101,
        ),
        ("BTC", "7d"): _generate_horizon_samples(
            horizon_code="7d",
            n_samples=210,
            spacing_days=8,
            signal_strength=2.0,
            noise_sigma_daily=0.024,
            seed=9107,
        ),
        ("BTC", "30d"): _generate_horizon_samples(
            horizon_code="30d",
            n_samples=210,
            spacing_days=31,
            signal_strength=2.0,
            noise_sigma_daily=0.022,
            seed=9130,
        ),
        # 90d has zero predictive signal (signal_strength=0.0) -> calibrated via conformal, but fails dual-baseline!
        ("BTC", "90d"): _generate_horizon_samples(
            horizon_code="90d",
            n_samples=210,
            spacing_days=91,
            signal_strength=0.0,
            noise_sigma_daily=0.022,
            seed=9190,
        ),
    }

    report = run_crypto_short_mid_walk_forward_oof(
        samples_by_coin_horizon=samples_map,
        canonical_id_by_coin={"BTC": "crypto:COMPOSITE:BTC-USD:USD"},
        benchmark_id_by_coin={"BTC": CRYPTO_COMPOSITE_SPOT_USD_V1},
        experiment_id="it209d-four-horizon-split-test",
        fdr_alpha=0.05,
        n_outer_folds=2,
        max_iter=12,
        random_seed=20922,
    )

    # 1. Engineering pipeline passes cleanly even though 90d failed the skill challenge!
    assert report.engineering_pipeline_passed is True
    assert report.trial_manifest["trial_count"] == 4
    assert len(report.trial_manifest_sha256) == 64

    by_horizon = {v.horizon_code: v for v in report.head_verdicts}
    assert set(by_horizon.keys()) == {"1d", "7d", "30d", "90d"}

    # 2. Every fold strictly enforces Purge and Embargo
    for h_code, verdict in by_horizon.items():
        assert verdict.walk_forward_train_before_test is True
        assert verdict.overlap_purged is True
        assert verdict.embargo_applied is True
        assert verdict.cdf_invariants_verified is True
        assert verdict.n_eff >= 30.0, f"{h_code} expected N_eff >= 30, got {verdict.n_eff}"
        assert 0.70 <= verdict.oof_interval_80_coverage <= 0.90, (
            f"{h_code} coverage={verdict.oof_interval_80_coverage}"
        )
        for fa in verdict.fold_audits:
            assert fa.max_train_maturity_ms <= fa.min_cal_open_ms
            assert fa.max_cal_maturity_ms + fa.embargo_ms_applied <= fa.min_test_open_ms

    # 3. 1d, 7d, 30d beat BOTH Climatology & VolatilityRW after BH-FDR -> OOF_SKILLFUL_PENDING_SHADOW
    for win_h in ("1d", "7d", "30d"):
        v_win = by_horizon[win_h]
        assert v_win.skill_challenge_passed is True
        assert v_win.bh_fdr_q_value <= 0.05
        assert v_win.dual_baseline_stats.dual_bss_ci95_lower > 0.0
        assert v_win.disclosure_tier == "OOF_SKILLFUL_PENDING_SHADOW"
        assert v_win.registry_status == "SHADOW_QUALIFYING"

    # 4. 90d fails dual-baseline challenge while staying interval-calibrated -> locked in OOF_CALIBRATED
    v_90 = by_horizon["90d"]
    assert v_90.skill_challenge_passed is False
    assert v_90.disclosure_tier == "OOF_CALIBRATED"
    assert v_90.registry_status == "SHADOW_ONLY"

    assert report.winning_heads == ("BTC:1d", "BTC:7d", "BTC:30d")
    assert report.calibrated_non_skillful_heads == ("BTC:90d",)

    # 5. Persist E4 OOF evidence JSON and verify round-trip schema
    out_file = write_short_mid_oof_evidence_bundle(report, tmp_path / "e4_oof.json")
    persisted = json.loads(out_file.read_text(encoding="utf-8"))
    assert persisted["engineering_pipeline_passed"] is True
    assert persisted["winning_heads"] == ["BTC:1d", "BTC:7d", "BTC:30d"]
    assert persisted["calibrated_non_skillful_heads"] == ["BTC:90d"]


def test_it209_22_miscalibrated_head_falls_back_to_baseline_uncalibrated_and_bh_fdr_monotonicity() -> (
    None
):
    # 1. BH-FDR step-up monotonicity unit check
    decisions = benjamini_hochberg_fdr(
        [
            HypothesisPValueRecord(
                "h1", raw_p_value=0.005, effect_size_bss=0.18, bss_ci95_lower=0.09
            ),
            HypothesisPValueRecord(
                "h2", raw_p_value=0.022, effect_size_bss=0.11, bss_ci95_lower=0.04
            ),
            HypothesisPValueRecord(
                "h3", raw_p_value=0.280, effect_size_bss=-0.01, bss_ci95_lower=-0.08
            ),
        ],
        alpha=0.05,
    )
    assert decisions["h1"].rejected_null is True
    assert decisions["h2"].rejected_null is True
    assert decisions["h3"].rejected_null is False
    assert decisions["h1"].q_value <= decisions["h2"].q_value <= decisions["h3"].q_value

    # Duplicate trial registration is rejected Fail-Closed
    ledger = TrialLedger(experiment_id="dup-check")
    ledger.register_trial(trial_id="t1", params={"a": 1}, oos_brier_score=0.2)
    with pytest.raises(ValueError):
        ledger.register_trial(trial_id="t1", params={"a": 2}, oos_brier_score=0.21)

    # 2. Miscalibrated OOF head (train noise 1x, outer test shock 3.5x without conformal adjustment)
    # causes 80% interval coverage < 0.70 -> classified as BASELINE_UNCALIBRATED
    base_samples = _generate_horizon_samples(
        horizon_code="1d",
        n_samples=95,
        spacing_days=2,
        signal_strength=0.0,
        noise_sigma_daily=0.015,
        seed=551,
        distort_scale=1.0,
    )
    shock_samples = _generate_horizon_samples(
        horizon_code="1d",
        n_samples=65,
        spacing_days=2,
        signal_strength=0.0,
        noise_sigma_daily=0.015,
        seed=552,
        distort_scale=4.5,
    )
    # Shift shock_samples timestamps seamlessly after base_samples
    shift_base = base_samples[-1].open_time_ms + 2 * DAY_MS
    shifted_shock = [
        CryptoShortMidTrainingSample(
            open_time_ms=shift_base + i * 2 * DAY_MS,
            maturity_time_ms=shift_base + (i * 2 + 1) * DAY_MS,
            tier_a_features=s.tier_a_features,
            recent_daily_returns=s.recent_daily_returns,
            realized_total_return=s.realized_total_return,
        )
        for i, s in enumerate(shock_samples)
    ]

    rep = run_crypto_short_mid_walk_forward_oof(
        samples_by_coin_horizon={("ETH", "1d"): [*base_samples, *shifted_shock]},
        canonical_id_by_coin={"ETH": "crypto:COMPOSITE:ETH-USD:USD"},
        benchmark_id_by_coin={"ETH": CRYPTO_COMPOSITE_SPOT_USD_V1},
        apply_conformal_calibration=False,
        n_outer_folds=2,
    )
    v_eth = rep.head_verdicts[0]
    assert v_eth.oof_interval_80_coverage < 0.70
    assert v_eth.disclosure_tier == "BASELINE_UNCALIBRATED"
    assert v_eth.registry_status == "CANDIDATE_UNVERIFIED"
