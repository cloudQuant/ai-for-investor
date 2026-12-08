"""IT209-10 tests: single canonical terminal CDF F*_{t,h}(y) invariants & active-bucket N_eff(h) gating."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app.services.asset_research.forecasting import (
    CANONICAL_PROBABILITY_GRID,
    DEFAULT_MISSING_OVERLAP_CORRELATION,
    MaturedBucketSample,
    MonotonePitRecalibrator,
    build_canonical_terminal_distribution,
    compute_active_bucket_neff,
    compute_neutral_band_tau,
    estimate_ewma_and_parkinson_daily_vol,
    fit_symmetric_conformal_offsets,
    gate_terminal_forecast_by_state_machine,
    project_volatility_cone_quantiles,
)


def _assert_universal_cdf_invariants(summary) -> None:
    for p in (
        summary.down_probability,
        summary.flat_probability,
        summary.up_probability,
        summary.gross_up_probability,
    ):
        assert 0.0 <= p <= 1.0
    assert (
        abs(summary.down_probability + summary.flat_probability + summary.up_probability - 1.0)
        <= 1e-9
    )
    assert summary.up_probability <= summary.gross_up_probability + 1e-12

    q = summary.return_quantiles
    assert q["p10"] <= q["p25"] <= q["p50"] <= q["p75"] <= q["p90"]
    # Generalized median consistency (PLAN §4.1 invariant 3)
    if summary.gross_up_probability > 0.50:
        assert q["p50"] >= 0.0
    if q["p50"] > 0.0:
        assert summary.prob_geq_zero >= 0.50 - 1e-12


def test_tied_zero_premium_quantiles_j1_and_j2_never_raise_pchip_value_error() -> None:
    """DoD #1: Deep OTM option expiring worthless with J=1 (all -1.0) and J=2/partial ties."""
    # J = 1: all 9 quantiles tied at -1.0 (100% point mass at worthless expiry)
    dist_j1 = build_canonical_terminal_distribution(
        raw_quantiles=[-1.0] * 9,
        lower_bound=-1.0,
    )
    assert dist_j1.node_count == 1
    assert dist_j1.has_point_mass is True
    assert dist_j1.cdf(-1.0001) == 0.0
    assert dist_j1.cdf_left(-1.0) == 0.0
    assert dist_j1.cdf(-1.0) == 1.0
    summary_j1 = dist_j1.export_summary(
        neutral_band_tau=0.01,
        cost_rate_assumed=0.005,
        base_reference_value=0.1200,
    )
    _assert_universal_cdf_invariants(summary_j1)
    assert summary_j1.down_probability == 1.0
    assert summary_j1.flat_probability == 0.0
    assert summary_j1.up_probability == 0.0
    assert summary_j1.gross_up_probability == 0.0
    assert all(v == -1.0 for v in summary_j1.return_quantiles.values())
    assert all(v == 0.0 for v in summary_j1.price_quantiles.values())

    # J = 1 degenerate point mass at 0.0 with zero neutral band
    dist_zero = build_canonical_terminal_distribution(raw_quantiles=[0.0] * 9)
    summary_zero = dist_zero.export_summary(neutral_band_tau=0.0)
    _assert_universal_cdf_invariants(summary_zero)
    assert (
        summary_zero.down_probability,
        summary_zero.flat_probability,
        summary_zero.up_probability,
    ) == (
        0.0,
        1.0,
        0.0,
    )

    # J = 2: 7 quantiles tied at -1.0 (u=0.01..0.90) and 2 quantiles tied at +0.60 (u=0.95, 0.99)
    dist_j2 = build_canonical_terminal_distribution(
        raw_quantiles=[-1.0, -1.0, -1.0, -1.0, -1.0, -1.0, -1.0, 0.60, 0.60],
        lower_bound=-1.0,
    )
    assert dist_j2.node_count == 2
    assert dist_j2.cdf_left(-1.0) == 0.0
    assert dist_j2.cdf(-1.0) == pytest.approx(0.90)
    summary_j2 = dist_j2.export_summary(
        neutral_band_tau=0.02,
        cost_rate_assumed=0.01,
        base_reference_value=0.15,
    )
    _assert_universal_cdf_invariants(summary_j2)
    for k in ("p10", "p25", "p50", "p75", "p90"):
        assert summary_j2.return_quantiles[k] == -1.0
        assert summary_j2.price_quantiles[k] == 0.0
    assert dist_j2.quantile(0.97) == pytest.approx(0.60)

    # Interior point mass at Y = 0.0 (u=0.25..0.75 tied at 0.0)
    dist_mid_zero = build_canonical_terminal_distribution(
        raw_quantiles=[-0.08, -0.04, -0.02, 0.0, 0.0, 0.0, 0.03, 0.06, 0.12],
        lower_bound=-1.0,
    )
    sum_mid_zero = dist_mid_zero.export_summary(neutral_band_tau=0.01)
    _assert_universal_cdf_invariants(sum_mid_zero)
    assert sum_mid_zero.return_quantiles["p50"] == 0.0
    assert sum_mid_zero.gross_up_probability == pytest.approx(0.25)
    assert sum_mid_zero.prob_geq_zero == pytest.approx(0.75)


def test_thresholds_outside_outermost_quantile_grid_use_bounded_exponential_tails() -> None:
    """DoD #2: +/- tau_h far outside [q_0.01, q_0.99] remains strictly in [0, 1] without polynomial overshoot."""
    dist = build_canonical_terminal_distribution(
        raw_quantiles=[-0.012, -0.008, -0.005, -0.002, 0.0, 0.002, 0.005, 0.008, 0.012],
    )
    # tau = 0.030 is 2.5x outside [-0.012, +0.012], and tau = 0.25 is > 20x outside
    summary_outer = dist.export_summary(neutral_band_tau=0.030, cost_rate_assumed=0.002)
    _assert_universal_cdf_invariants(summary_outer)
    assert 0.0 < summary_outer.down_probability < 0.01
    assert 0.0 < summary_outer.up_probability < 0.01
    assert 0.98 < summary_outer.flat_probability < 1.0

    summary_wide = dist.export_summary(neutral_band_tau=0.25, cost_rate_assumed=0.002)
    _assert_universal_cdf_invariants(summary_wide)
    assert 0.0 < summary_wide.down_probability < summary_outer.down_probability
    assert 0.0 < summary_wide.up_probability < summary_outer.up_probability
    assert 0.98 < summary_wide.flat_probability <= 1.0

    # With physical lower bound -1.0 and extreme tau = 1.5 > 1.0
    dist_bounded = build_canonical_terminal_distribution(
        raw_quantiles=[-0.30, -0.20, -0.12, -0.05, 0.01, 0.08, 0.16, 0.25, 0.40],
        lower_bound=-1.0,
    )
    assert dist_bounded.cdf(-1.2) == 0.0
    assert dist_bounded.cdf_left(-1.0) == 0.0
    summary_extreme = dist_bounded.export_summary(neutral_band_tau=1.5)
    _assert_universal_cdf_invariants(summary_extreme)
    assert summary_extreme.down_probability == 0.0


def test_post_conformal_rearrangement_and_pit_recalibrator_preserve_monotonicity() -> None:
    """DoD #3: Crossing raw quantiles + crossing conformal offsets + lower bound clip remain monotone."""
    rng = np.random.default_rng(20910)
    n_oof = 60
    base_grid = np.asarray([-0.06, -0.04, -0.025, -0.01, 0.0, 0.01, 0.025, 0.04, 0.06])
    raw_oof = np.tile(base_grid, (n_oof, 1))
    # Actual returns have wider dispersion than raw_oof -> positive conformal widening
    actual_y = rng.normal(loc=0.002, scale=0.045, size=n_oof)
    offsets = fit_symmetric_conformal_offsets(
        raw_oof_quantiles=raw_oof.tolist(),
        actual_returns=actual_y.tolist(),
    )
    assert len(offsets) == 9
    assert offsets[8] > 0.0 and offsets[0] == pytest.approx(-offsets[8])

    pit_vals = rng.beta(1.4, 1.1, size=80).tolist()
    recal = MonotonePitRecalibrator.fit(pit_vals, n_cal_eff=45.0)
    assert recal.is_identity is False
    assert recal(0.0) == 0.0 and recal(1.0) == 1.0
    recal_roundtrip = MonotonePitRecalibrator.from_payload(recal.to_payload())
    assert recal_roundtrip(0.37) == pytest.approx(recal(0.37))

    # Deliberately crossing raw quantiles and adversarial offsets crossing & breaching -1.0
    crossing_raw = [-0.85, -0.92, -0.40, -0.10, 0.05, -0.02, 0.12, 0.30, 0.22]
    adversarial_offsets = [-0.30, +0.20, -0.50, +0.25, -0.15, +0.10, -0.20, +0.05, -0.10]
    dist = build_canonical_terminal_distribution(
        raw_quantiles=crossing_raw,
        conformal_offsets=adversarial_offsets,
        pit_recalibrator=recal_roundtrip,
        lower_bound=-1.0,
    )
    probe_ys = np.linspace(-1.2, 0.8, 300)
    cdf_vals = [dist.cdf(float(y)) for y in probe_ys]
    assert all(0.0 <= v <= 1.0 for v in cdf_vals)
    assert all(cdf_vals[i] <= cdf_vals[i + 1] + 1e-15 for i in range(len(cdf_vals) - 1))
    summary = dist.export_summary(neutral_band_tau=0.02, cost_rate_assumed=0.005)
    _assert_universal_cdf_invariants(summary)
    assert summary.return_quantiles["p10"] >= -1.0


def test_net_return_crossing_cost_boundary_and_randomized_stress_invariants() -> None:
    """DoD #4: Positive gross median crossing cost boundary satisfies 0 <= p_up <= p_gross_up <= 1."""
    # Gross median is +30 bps (> 0), while round-trip transaction cost is 60 bps (net median = -30 bps < 0)
    vol = estimate_ewma_and_parkinson_daily_vol([0.004, -0.003, 0.005, -0.002, 0.003, -0.004])
    prior_q = project_volatility_cone_quantiles(
        daily_sigma=vol,
        effective_calendar_days=1.0,
        drift_per_day=0.003,
        lower_bound=-1.0,
    )
    cost_rt = 0.008
    tau_h = compute_neutral_band_tau(cost_rate_assumed=cost_rt, prior_horizon_sigma=vol, kappa=0.15)
    assert tau_h >= cost_rt

    dist = build_canonical_terminal_distribution(raw_quantiles=prior_q, lower_bound=-1.0)
    summary = dist.export_summary(
        neutral_band_tau=tau_h,
        cost_rate_assumed=cost_rt,
        base_reference_value=100.0,
    )
    _assert_universal_cdf_invariants(summary)
    assert summary.return_quantiles["p50"] > 0.0
    assert summary.gross_up_probability > 0.50
    assert summary.net_return_quantiles["p50"] < 0.0
    assert summary.up_probability < 0.50 < summary.gross_up_probability

    # Randomized stress across 200 arbitrary/tied/crossing vectors
    rng = np.random.default_rng(20942)
    for idx in range(200):
        raw = rng.normal(loc=0.0, scale=0.15, size=len(CANONICAL_PROBABILITY_GRID))
        if idx % 4 == 0:
            raw[: rng.integers(2, 9)] = -1.0
        if idx % 7 == 0:
            raw[3:6] = 0.0
        offsets = rng.normal(loc=0.0, scale=0.05, size=len(CANONICAL_PROBABILITY_GRID))
        d = build_canonical_terminal_distribution(
            raw_quantiles=raw.tolist(),
            conformal_offsets=offsets.tolist(),
            lower_bound=-1.0,
        )
        c_rt = float(rng.uniform(0.0, 0.03))
        tau = float(max(c_rt, rng.uniform(0.0, 0.08)))
        s = d.export_summary(
            neutral_band_tau=tau, cost_rate_assumed=c_rt, base_reference_value=50.0
        )
        _assert_universal_cdf_invariants(s)


def test_two_observations_five_years_apart_yield_neff_le_2_and_scenario_cone_only() -> None:
    """DoD #5: 2 matured samples 5 years apart count ONLY 2 non-empty buckets -> SCENARIO_CONE_ONLY."""
    t0 = datetime(2021, 1, 1, 0, 0, tzinfo=UTC)
    t1 = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)  # 1,826 calendar days later
    samples = [
        MaturedBucketSample(
            canonical_id="crypto:BINANCE:BTCUSDT:USDT", as_of_at=t0, effective_calendar_days=30.0
        ),
        MaturedBucketSample(
            canonical_id="crypto:BINANCE:BTCUSDT:USDT", as_of_at=t1, effective_calendar_days=30.0
        ),
    ]
    neff = compute_active_bucket_neff(samples)
    assert neff.active_bucket_count == 2
    assert neff.n_eff == pytest.approx(2.0)
    assert neff.n_eff <= 2.0

    dist = build_canonical_terminal_distribution(
        raw_quantiles=[-0.25, -0.15, -0.10, -0.04, 0.02, 0.08, 0.16, 0.24, 0.40],
        lower_bound=-1.0,
    )
    summary = dist.export_summary(
        neutral_band_tau=0.01, cost_rate_assumed=0.002, base_reference_value=60000.0
    )
    gated = gate_terminal_forecast_by_state_machine(
        distribution_summary=summary,
        neff_result=neff,
        asset_type="crypto",
        oof_evaluated=True,
        oof_interval_80_coverage=0.80,
    )
    assert gated.disclosure_tier == "SCENARIO_CONE_ONLY"
    assert gated.registry_status == "INELIGIBLE"
    assert gated.up_probability is None
    assert gated.flat_probability is None
    assert gated.down_probability is None
    assert gated.gross_up_probability is None
    assert set(gated.return_quantiles) == {"p10", "p25", "p50", "p75", "p90"}


def test_missing_cross_sectional_overlap_fallback_and_lt4_or_concentrated_coin_degradation() -> (
    None
):
    """DoD #6: Missing overlap uses conservative rho=0.70; <4 active coins or >0.25 share degrades automatically."""
    t_start = datetime(2024, 1, 1, tzinfo=UTC)

    # Case A: 4 equal-weighted coins across 6 buckets (<10 overlap buckets) -> conservative rho_ij = 0.70
    coins_4 = [f"crypto:BINANCE:{sym}USDT:USDT" for sym in ("BTC", "ETH", "SOL", "BNB")]
    samples_4_sparse_overlap = [
        MaturedBucketSample(
            canonical_id=coin,
            as_of_at=t_start + timedelta(days=30 * b),
            effective_calendar_days=30.0,
            residual=0.01 * (b + 1),
        )
        for b in range(6)
        for coin in coins_4
    ]
    neff_fallback = compute_active_bucket_neff(samples_4_sparse_overlap, pooled_mode=True)
    assert DEFAULT_MISSING_OVERLAP_CORRELATION == pytest.approx(0.70)
    assert neff_fallback.fallback_correlation_pairs == 6
    assert "FORECAST.CORRELATION_FALLBACK_070" in neff_fallback.reason_codes
    # Each bucket with 4 equal weights and off-diag rho=0.70 has M_eff = 1 / (0.25 + 0.75 * 0.70) = 1 / 0.775
    expected_m_eff = 1.0 / (0.25 + 0.75 * 0.70)
    assert neff_fallback.n_eff == pytest.approx(6 * expected_m_eff)
    assert neff_fallback.n_eff < 10.0  # 7.74 < 10 -> SCENARIO_CONE_ONLY!

    # Case B: Fewer than 4 active coins (3 coins across 8 buckets) -> auto-degrades to M_eff,b = 1.0
    coins_3 = coins_4[:3]
    samples_3 = [
        MaturedBucketSample(
            canonical_id=coin,
            as_of_at=t_start + timedelta(days=30 * b),
            effective_calendar_days=30.0,
            residual=float((-1) ** b) * 0.02,
        )
        for b in range(8)
        for coin in coins_3
    ]
    neff_lt4 = compute_active_bucket_neff(samples_3, pooled_mode=True)
    assert neff_lt4.degraded_to_single_instrument is True
    assert "FORECAST.POOLED_COHORT_DEGRADED_LT_4_INSTRUMENTS" in neff_lt4.reason_codes
    assert neff_lt4.n_eff == pytest.approx(8.0)

    # Case C: 4 active coins but 1 coin holds > 0.25 sample share (10 of 16 samples = 0.625 > 0.25)
    samples_concentrated = [
        MaturedBucketSample(
            canonical_id=coins_4[0],
            as_of_at=t_start + timedelta(days=30 * b),
            effective_calendar_days=30.0,
        )
        for b in range(10)
    ] + [
        MaturedBucketSample(
            canonical_id=coins_4[idx],
            as_of_at=t_start + timedelta(days=30 * b),
            effective_calendar_days=30.0,
        )
        for idx in (1, 2, 3)
        for b in range(2)
    ]
    neff_conc = compute_active_bucket_neff(samples_concentrated, pooled_mode=True)
    assert neff_conc.degraded_to_single_instrument is True
    assert neff_conc.max_eval_sample_share > 0.25
    assert "FORECAST.POOLED_EVAL_SHARE_EXCEEDS_025" in neff_conc.reason_codes
    assert neff_conc.n_eff == pytest.approx(10.0)
