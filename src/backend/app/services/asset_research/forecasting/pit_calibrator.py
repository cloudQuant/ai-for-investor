"""Nested OOF conformal quantile offsets and monotone PIT probability recalibrator (IT209-10)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.isotonic import IsotonicRegression

from app.services.asset_research.forecasting.volatility_cone import CANONICAL_PROBABILITY_GRID

_STRICT_SLOPE_EPS = 1e-6


def _weighted_quantile(values: np.ndarray, weights: np.ndarray, q: float) -> float:
    if values.size == 0:
        return 0.0
    if values.size == 1:
        return float(values[0])
    order = np.argsort(values, kind="mergesort")
    sorted_vals = values[order]
    sorted_w = np.maximum(weights[order], 0.0)
    total_w = float(np.sum(sorted_w))
    if total_w <= 0.0:
        return float(np.quantile(sorted_vals, min(max(q, 0.0), 1.0)))
    cdf = np.cumsum(sorted_w) / total_w
    target = min(max(float(q), 0.0), 1.0)
    idx = int(np.searchsorted(cdf, target, side="left"))
    idx = min(max(idx, 0), sorted_vals.size - 1)
    return float(sorted_vals[idx])


def fit_symmetric_conformal_offsets(
    *,
    raw_oof_quantiles: Sequence[Sequence[float]],
    actual_returns: Sequence[float],
    probability_grid: Sequence[float] = CANONICAL_PROBABILITY_GRID,
    sample_weights: Sequence[float] | None = None,
    min_effective_samples: float = 20.0,
) -> tuple[float, ...]:
    """Fit symmetric conformal offsets ``Delta c_u`` on matured OOF calibration folds.

    Pairs ``(u_k, u_{K-1-k})`` receive symmetric interval-widening/narrowing adjustments so
    empirical OOF coverage matches ``u_{K-1-k} - u_k``, while the median node receives the
    weighted median residual offset.  Returns zeros when effective sample count is below
    ``min_effective_samples``.
    """
    grid = tuple(float(u) for u in probability_grid)
    k_len = len(grid)
    n_rows = len(actual_returns)
    if n_rows != len(raw_oof_quantiles) or n_rows == 0:
        return (0.0,) * k_len

    q_mat = np.asarray(raw_oof_quantiles, dtype=np.float64)
    y_vec = np.asarray(actual_returns, dtype=np.float64)
    if q_mat.ndim != 2 or q_mat.shape[1] != k_len:
        raise ValueError("CONFORMAL_GRID_DIMENSION_MISMATCH")

    valid_mask = np.isfinite(y_vec) & np.all(np.isfinite(q_mat), axis=1)
    if not np.any(valid_mask):
        return (0.0,) * k_len

    q_clean = np.maximum.accumulate(q_mat[valid_mask], axis=1)
    y_clean = y_vec[valid_mask]
    if sample_weights is not None:
        w_raw = np.asarray(sample_weights, dtype=np.float64)[valid_mask]
        w_clean = np.where(np.isfinite(w_raw) & (w_raw > 0.0), w_raw, 0.0)
    else:
        w_clean = np.ones(y_clean.size, dtype=np.float64)

    w_sum = float(np.sum(w_clean))
    w_sq_sum = float(np.sum(w_clean * w_clean))
    n_eff = (w_sum * w_sum / w_sq_sum) if w_sq_sum > 0.0 else 0.0
    if n_eff < float(min_effective_samples):
        return (0.0,) * k_len

    offsets = [0.0] * k_len
    mid = k_len // 2
    if k_len % 2 == 1:
        median_residuals = y_clean - q_clean[:, mid]
        offsets[mid] = _weighted_quantile(median_residuals, w_clean, 0.50)

    finite_bonus = min(1.0 / max(n_eff, 1.0), 0.05)
    for left_idx in range(mid):
        right_idx = k_len - 1 - left_idx
        target_coverage = min(
            1.0 - 1e-6, max(1e-6, grid[right_idx] - grid[left_idx] + finite_bonus)
        )
        scores = np.maximum(q_clean[:, left_idx] - y_clean, y_clean - q_clean[:, right_idx])
        delta = _weighted_quantile(scores, w_clean, target_coverage)
        offsets[left_idx] = -float(delta)
        offsets[right_idx] = +float(delta)

    return tuple(offsets)


@dataclass(frozen=True, slots=True)
class MonotonePitRecalibrator:
    """Boundary-preserving strictly monotone PIT probability recalibrator ``g_theta: [0, 1] -> [0, 1]``."""

    knots_x: tuple[float, ...]
    knots_y: tuple[float, ...]
    n_cal_eff: float
    is_identity: bool

    @classmethod
    def identity(cls, *, n_cal_eff: float = 0.0) -> MonotonePitRecalibrator:
        return cls(
            knots_x=(0.0, 1.0),
            knots_y=(0.0, 1.0),
            n_cal_eff=float(max(n_cal_eff, 0.0)),
            is_identity=True,
        )

    @classmethod
    def fit(
        cls,
        pit_values: Sequence[float],
        *,
        n_cal_eff: float | None = None,
        sample_weights: Sequence[float] | None = None,
        min_cal_eff: float = 30.0,
        prior_strength: float = 5.0,
    ) -> MonotonePitRecalibrator:
        """Fit ``g_theta`` on OOF PIT values ``v_i = F_0(y_i) in [0, 1]`` when ``N_cal,eff >= 30``."""
        clean_pairs: list[tuple[float, float]] = []
        weights_seq = sample_weights if sample_weights is not None else [1.0] * len(pit_values)
        for v_raw, w_raw in zip(pit_values, weights_seq, strict=False):
            if (
                isinstance(v_raw, (int, float))
                and isinstance(w_raw, (int, float))
                and not isinstance(v_raw, bool)
                and not isinstance(w_raw, bool)
                and math.isfinite(v_raw)
                and math.isfinite(w_raw)
                and w_raw > 0.0
            ):
                clean_pairs.append((min(max(float(v_raw), 0.0), 1.0), float(w_raw)))

        if not clean_pairs:
            return cls.identity(n_cal_eff=0.0)

        vals = np.asarray([p[0] for p in clean_pairs], dtype=np.float64)
        ws = np.asarray([p[1] for p in clean_pairs], dtype=np.float64)
        w_sum = float(np.sum(ws))
        w_sq = float(np.sum(ws * ws))
        inferred_eff = (w_sum * w_sum / w_sq) if w_sq > 0.0 else 0.0
        effective_n = float(n_cal_eff) if n_cal_eff is not None else inferred_eff
        if effective_n < float(min_cal_eff) or vals.size < 2:
            return cls.identity(n_cal_eff=effective_n)

        eval_grid = np.linspace(0.0, 1.0, 41, dtype=np.float64)
        order = np.argsort(vals, kind="mergesort")
        sorted_v = vals[order]
        sorted_w = ws[order]
        cum_w = np.cumsum(sorted_w)

        emp_cdf = np.zeros_like(eval_grid)
        for idx, u_pt in enumerate(eval_grid):
            if u_pt <= 0.0:
                emp_cdf[idx] = 0.0
            elif u_pt >= 1.0:
                emp_cdf[idx] = 1.0
            else:
                pos = int(np.searchsorted(sorted_v, u_pt, side="right"))
                raw_emp = float(cum_w[pos - 1]) / w_sum if pos > 0 else 0.0
                # Shrink slightly toward identity with prior_strength pseudo-observations
                shrink = effective_n / (effective_n + max(float(prior_strength), 0.0))
                emp_cdf[idx] = shrink * raw_emp + (1.0 - shrink) * float(u_pt)

        iso = IsotonicRegression(y_min=0.0, y_max=1.0, increasing=True, out_of_bounds="clip")
        fitted = np.asarray(iso.fit_transform(eval_grid, emp_cdf), dtype=np.float64)
        # Preserve exact endpoints g(0)=0, g(1)=1 and strict interior slope > 0
        blended = (1.0 - _STRICT_SLOPE_EPS) * fitted + _STRICT_SLOPE_EPS * eval_grid
        blended[0] = 0.0
        blended[-1] = 1.0
        blended = np.maximum.accumulate(blended)
        return cls(
            knots_x=tuple(float(x) for x in eval_grid.tolist()),
            knots_y=tuple(float(y) for y in blended.tolist()),
            n_cal_eff=effective_n,
            is_identity=False,
        )

    def __call__(self, u: float) -> float:
        u_clamped = min(max(float(u), 0.0), 1.0)
        if u_clamped <= 0.0:
            return 0.0
        if u_clamped >= 1.0:
            return 1.0
        if self.is_identity:
            return u_clamped
        mapped = float(np.interp(u_clamped, self.knots_x, self.knots_y))
        return min(max(mapped, 0.0), 1.0)

    def map_grid(self, probability_grid: Sequence[float]) -> tuple[float, ...]:
        mapped = [self(float(u)) for u in probability_grid]
        # Ensure strict increasing interior levels when input grid is strictly increasing in (0, 1)
        for idx in range(1, len(mapped)):
            if mapped[idx] <= mapped[idx - 1]:
                mapped[idx] = min(1.0 - 1e-12 * (len(mapped) - idx), mapped[idx - 1] + 1e-12)
        return tuple(mapped)

    def to_payload(self) -> dict[str, Any]:
        return {
            "schema": "monotone-pit-recalibrator-v1",
            "knots_x": list(self.knots_x),
            "knots_y": list(self.knots_y),
            "n_cal_eff": self.n_cal_eff,
            "is_identity": self.is_identity,
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> MonotonePitRecalibrator:
        if payload.get("schema") != "monotone-pit-recalibrator-v1":
            raise ValueError("PIT_RECALIBRATOR_SCHEMA_INVALID")
        knots_x = tuple(float(x) for x in payload.get("knots_x", []))
        knots_y = tuple(float(y) for y in payload.get("knots_y", []))
        if (
            len(knots_x) < 2
            or len(knots_x) != len(knots_y)
            or abs(knots_x[0]) > 1e-12
            or abs(knots_x[-1] - 1.0) > 1e-12
            or abs(knots_y[0]) > 1e-12
            or abs(knots_y[-1] - 1.0) > 1e-12
        ):
            raise ValueError("PIT_RECALIBRATOR_KNOTS_INVALID")
        if any(knots_x[i] >= knots_x[i + 1] for i in range(len(knots_x) - 1)):
            raise ValueError("PIT_RECALIBRATOR_X_NON_MONOTONE")
        if any(knots_y[i] > knots_y[i + 1] for i in range(len(knots_y) - 1)):
            raise ValueError("PIT_RECALIBRATOR_Y_NON_MONOTONE")
        return cls(
            knots_x=knots_x,
            knots_y=knots_y,
            n_cal_eff=float(payload.get("n_cal_eff", 0.0)),
            is_identity=bool(payload.get("is_identity", False)),
        )
