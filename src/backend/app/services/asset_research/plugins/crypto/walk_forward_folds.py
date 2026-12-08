"""Nested Purged/Embargoed Walk-Forward fold splitter and dual-baseline probability helpers (`IT209-22`)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from scipy.stats import norm

from app.services.asset_research.plugins.crypto.forecaster_short_mid import (
    CryptoShortMidTrainingSample,
)

DAY_MS: Final[int] = 86_400_000


def three_class_brier(
    probs: tuple[float, float, float],
    actual_idx: int,
) -> float:
    """Compute 3-class Brier loss $\\sum_{c \\in \\{UP, FLAT, DOWN\\}} (p_c - y_c)^2$."""
    total = 0.0
    for idx, p_val in enumerate(probs):
        target = 1.0 if idx == actual_idx else 0.0
        diff = float(p_val) - target
        total += diff * diff
    return total


def actual_band_index(
    realized_return: float,
    *,
    tau_h: float,
) -> int:
    """Return 0 for UP (`Y > +tau_h`), 1 for FLAT (`|Y| <= tau_h`), 2 for DOWN (`Y < -tau_h`)."""
    thr = max(0.0, float(tau_h))
    if realized_return > thr:
        return 0
    if realized_return < -thr:
        return 2
    return 1


def vol_rw_three_class_probs(
    *,
    horizon_sigma: float,
    tau_h: float,
) -> tuple[float, float, float]:
    """Zero-drift Gaussian Volatility Random-Walk baseline evaluated on `[ -tau_h, +tau_h ]`."""
    sig = max(float(horizon_sigma), 1e-6)
    thr = max(0.0, float(tau_h))
    p_up = float(1.0 - norm.cdf(thr / sig))
    p_down = float(norm.cdf(-thr / sig))
    p_flat = max(0.0, 1.0 - p_up - p_down)
    s = p_up + p_flat + p_down
    return (p_up / s, p_flat / s, p_down / s)


def empirical_climatology_probs(
    samples: Sequence[CryptoShortMidTrainingSample],
    *,
    default_tau: float,
) -> tuple[float, float, float]:
    """Laplace-smoothed historical base rates strictly from matured inner-fold labels."""
    counts = [1e-3, 1e-3, 1e-3]
    for s in samples:
        idx = actual_band_index(s.realized_total_return, tau_h=default_tau)
        counts[idx] += 1.0
    tot = sum(counts)
    return (counts[0] / tot, counts[1] / tot, counts[2] / tot)


def check_summary_invariants(
    *,
    up_p: float,
    flat_p: float,
    down_p: float,
    gross_up_p: float,
    quantiles: Mapping[str, float],
) -> bool:
    """Verify PLAN §4.1 terminal distribution probability & quantile invariants."""
    for val in (up_p, flat_p, down_p, gross_up_p):
        if not math.isfinite(val) or val < -1e-7 or val > 1.0 + 1e-7:
            return False
    if abs((up_p + flat_p + down_p) - 1.0) > 1e-6:
        return False
    if up_p > gross_up_p + 1e-6:
        return False
    ordered_keys = [k for k in ("p10", "p25", "p50", "p75", "p90") if k in quantiles]
    q_vals = [quantiles[k] for k in ordered_keys]
    if any(not math.isfinite(q) or q < -1.0 - 1e-7 for q in q_vals):
        return False
    return all(q_vals[i] <= q_vals[i + 1] + 1e-7 for i in range(len(q_vals) - 1))


@dataclass(frozen=True, slots=True)
class NestedPurgedFoldAudit:
    """Audit receipt proving strict temporal order, label purge, and embargo for one outer fold."""

    fold_index: int
    inner_train_count: int
    inner_cal_count: int
    outer_test_count: int
    max_train_maturity_ms: int
    min_cal_open_ms: int
    max_cal_maturity_ms: int
    min_test_open_ms: int
    embargo_ms_applied: int
    train_cal_purged: bool
    cal_test_purged_and_embargoed: bool


def build_nested_purged_folds(
    samples: Sequence[CryptoShortMidTrainingSample],
    *,
    n_outer_folds: int = 3,
    embargo_ms: int = DAY_MS,
    min_inner_train: int = 24,
    min_inner_cal: int = 16,
    min_outer_test: int = 12,
) -> list[
    tuple[
        list[CryptoShortMidTrainingSample],
        list[CryptoShortMidTrainingSample],
        list[CryptoShortMidTrainingSample],
        NestedPurgedFoldAudit,
    ]
]:
    """Construct expanding 3-stage nested folds `(inner_train, inner_cal, outer_test)` with purge+embargo."""
    ordered = sorted(samples, key=lambda s: (s.open_time_ms, s.maturity_time_ms))
    n_total = len(ordered)
    if n_total < (min_inner_train + min_inner_cal + min_outer_test):
        return []

    test_pool_start = max(min_inner_train + min_inner_cal, int(n_total * 0.52))
    remaining = n_total - test_pool_start
    fold_width = max(min_outer_test, remaining // max(1, n_outer_folds))

    built: list[
        tuple[
            list[CryptoShortMidTrainingSample],
            list[CryptoShortMidTrainingSample],
            list[CryptoShortMidTrainingSample],
            NestedPurgedFoldAudit,
        ]
    ] = []

    for f_idx in range(n_outer_folds):
        t_start_idx = test_pool_start + f_idx * fold_width
        t_end_idx = (
            n_total if f_idx == n_outer_folds - 1 else min(n_total, t_start_idx + fold_width)
        )
        outer_test = ordered[t_start_idx:t_end_idx]
        if len(outer_test) < min_outer_test:
            continue

        min_test_open = outer_test[0].open_time_ms
        cal_cutoff_maturity = min_test_open - max(0, int(embargo_ms))
        eligible_pre_test = [
            s for s in ordered[:t_start_idx] if s.maturity_time_ms <= cal_cutoff_maturity
        ]
        if len(eligible_pre_test) < (min_inner_train + min_inner_cal):
            continue

        cal_size = max(min_inner_cal, int(len(eligible_pre_test) * 0.30))
        inner_cal = eligible_pre_test[-cal_size:]
        min_cal_open = inner_cal[0].open_time_ms
        inner_train = [
            s for s in eligible_pre_test[:-cal_size] if s.maturity_time_ms <= min_cal_open
        ]
        if len(inner_train) < min_inner_train:
            continue

        max_train_mat = max(s.maturity_time_ms for s in inner_train)
        max_cal_mat = max(s.maturity_time_ms for s in inner_cal)
        train_cal_ok = max_train_mat <= min_cal_open
        cal_test_ok = (max_cal_mat + embargo_ms) <= min_test_open

        audit = NestedPurgedFoldAudit(
            fold_index=len(built),
            inner_train_count=len(inner_train),
            inner_cal_count=len(inner_cal),
            outer_test_count=len(outer_test),
            max_train_maturity_ms=max_train_mat,
            min_cal_open_ms=min_cal_open,
            max_cal_maturity_ms=max_cal_mat,
            min_test_open_ms=min_test_open,
            embargo_ms_applied=int(embargo_ms),
            train_cal_purged=train_cal_ok,
            cal_test_purged_and_embargoed=cal_test_ok,
        )
        built.append((inner_train, inner_cal, outer_test, audit))

    return built
