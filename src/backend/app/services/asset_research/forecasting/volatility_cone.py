"""Horizon-scaled volatility cones and neutral-band priors for multi-horizon distributions (IT209-10)."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
from scipy.stats import norm
from scipy.stats import t as student_t

CANONICAL_PROBABILITY_GRID: tuple[float, ...] = (
    0.01,
    0.05,
    0.10,
    0.25,
    0.50,
    0.75,
    0.90,
    0.95,
    0.99,
)


def estimate_ewma_and_parkinson_daily_vol(
    returns: Sequence[float],
    *,
    highs: Sequence[float] | None = None,
    lows: Sequence[float] | None = None,
    ewma_span: int = 30,
    parkinson_weight: float = 0.35,
    floor_sigma: float = 1e-6,
    cap_sigma: float = 5.0,
) -> float:
    """Estimate daily log/simple return volatility combining EWMA and optional Parkinson range."""
    clean_ret = np.asarray(
        [
            float(r)
            for r in returns
            if isinstance(r, (int, float)) and not isinstance(r, bool) and math.isfinite(r)
        ],
        dtype=np.float64,
    )
    if clean_ret.size == 0:
        return float(floor_sigma)
    if clean_ret.size == 1:
        base_vol = abs(float(clean_ret[0]))
        return float(min(max(base_vol, floor_sigma), cap_sigma))

    alpha = 2.0 / (max(2, int(ewma_span)) + 1.0)
    centered = clean_ret - float(np.median(clean_ret))
    var = float(np.var(centered, ddof=1))
    for val in centered:
        var = (1.0 - alpha) * var + alpha * float(val * val)
    ewma_vol = math.sqrt(max(var, 0.0))

    combined = ewma_vol
    if highs is not None and lows is not None and len(highs) == len(lows) and len(highs) >= 2:
        hl_logs: list[float] = []
        for h_val, l_val in zip(highs, lows, strict=False):
            if (
                isinstance(h_val, (int, float))
                and isinstance(l_val, (int, float))
                and not isinstance(h_val, bool)
                and not isinstance(l_val, bool)
                and math.isfinite(h_val)
                and math.isfinite(l_val)
                and h_val >= l_val > 0
            ):
                hl_logs.append(math.log(float(h_val) / float(l_val)) ** 2)
        if hl_logs:
            parkinson_var = float(np.mean(hl_logs)) / (4.0 * math.log(2.0))
            parkinson_vol = math.sqrt(max(parkinson_var, 0.0))
            w = min(max(float(parkinson_weight), 0.0), 1.0)
            combined = (1.0 - w) * ewma_vol + w * parkinson_vol

    return float(min(max(combined, floor_sigma), cap_sigma))


def compute_shrunk_horizon_sigma(
    *,
    short_term_daily_sigma: float,
    effective_calendar_days: float,
    calendar_days_per_session_day: float = 1.0,
    long_run_daily_sigma: float | None = None,
    mean_reversion_half_life_days: float = 45.0,
    floor_sigma: float = 1e-6,
) -> float:
    """Compute horizon volatility with exponential shrinkage from short-term toward long-run sigma."""
    eff_days = max(float(effective_calendar_days), 1e-6)
    ratio = max(float(calendar_days_per_session_day), 1e-6)
    effective_sessions = eff_days / ratio

    sigma_short = max(float(short_term_daily_sigma), floor_sigma)
    sigma_long = max(
        float(long_run_daily_sigma) if long_run_daily_sigma is not None else sigma_short,
        floor_sigma,
    )
    half_life = max(float(mean_reversion_half_life_days), 1.0)
    decay_rate = math.log(2.0) / half_life
    # Average variance over [0, H] under exponential variance mean reversion
    horizon_decay = (1.0 - math.exp(-decay_rate * eff_days)) / (decay_rate * eff_days)
    blended_var_per_session = horizon_decay * (sigma_short**2) + (1.0 - horizon_decay) * (
        sigma_long**2
    )
    return float(
        max(math.sqrt(max(blended_var_per_session, 0.0) * effective_sessions), floor_sigma)
    )


def project_volatility_cone_quantiles(
    *,
    daily_sigma: float,
    effective_calendar_days: float,
    probability_grid: Sequence[float] = CANONICAL_PROBABILITY_GRID,
    calendar_days_per_session_day: float = 1.0,
    drift_per_day: float = 0.0,
    long_run_daily_sigma: float | None = None,
    mean_reversion_half_life_days: float = 45.0,
    fat_tail_df: float | None = 6.0,
    lower_bound: float | None = -1.0,
    upper_bound: float | None = None,
) -> tuple[float, ...]:
    """Project prior return quantiles on ``probability_grid`` from a shrunk volatility cone."""
    sigma_h = compute_shrunk_horizon_sigma(
        short_term_daily_sigma=daily_sigma,
        effective_calendar_days=effective_calendar_days,
        calendar_days_per_session_day=calendar_days_per_session_day,
        long_run_daily_sigma=long_run_daily_sigma,
        mean_reversion_half_life_days=mean_reversion_half_life_days,
    )
    mu_h = float(drift_per_day) * max(float(effective_calendar_days), 0.0)

    if fat_tail_df is not None and fat_tail_df > 2.05:
        df = float(fat_tail_df)
        unit_scale = math.sqrt((df - 2.0) / df)
        z_scores = [float(student_t.ppf(float(u), df=df)) * unit_scale for u in probability_grid]
    else:
        z_scores = [float(norm.ppf(float(u))) for u in probability_grid]

    quantiles: list[float] = []
    for z_val in z_scores:
        if lower_bound is not None and abs(lower_bound + 1.0) <= 1e-12:
            # Log-return cone mapped to simple holding return >= -1.0 (convexity-corrected median)
            log_q = (mu_h - 0.5 * sigma_h * sigma_h) + sigma_h * z_val
            val = math.expm1(min(log_q, 20.0))
        else:
            val = mu_h + sigma_h * z_val
        if lower_bound is not None:
            val = max(val, float(lower_bound))
        if upper_bound is not None:
            val = min(val, float(upper_bound))
        quantiles.append(float(val))

    return tuple(np.maximum.accumulate(np.asarray(quantiles, dtype=np.float64)).tolist())


def compute_neutral_band_tau(
    *,
    cost_rate_assumed: float,
    prior_horizon_sigma: float,
    kappa: float = 0.15,
) -> float:
    """Compute neutral band threshold ``tau_h = max(c_rt, kappa * sigma_prior_h) >= 0``."""
    cost = max(0.0, float(cost_rate_assumed))
    sigma = max(0.0, float(prior_horizon_sigma))
    scale = max(0.0, float(kappa))
    return float(max(cost, scale * sigma))
