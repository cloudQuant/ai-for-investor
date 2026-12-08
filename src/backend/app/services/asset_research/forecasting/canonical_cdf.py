"""Single canonical terminal conditional distribution F*_{t,h}(y) with tied-quantile point masses and bounded tails (IT209-10)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq

from app.services.asset_research.forecasting.pit_calibrator import MonotonePitRecalibrator
from app.services.asset_research.forecasting.volatility_cone import CANONICAL_PROBABILITY_GRID

TIE_TOLERANCE = 1e-12


@dataclass(frozen=True, slots=True)
class MergedCdfNode:
    """One strictly ordered quantile node with left-limit and right-continuous CDF probabilities."""

    y: float
    u_left: float
    u_right: float

    @property
    def point_mass(self) -> float:
        return max(0.0, self.u_right - self.u_left)


@dataclass(frozen=True, slots=True)
class TerminalDistributionSummary:
    """All public/scored probabilities and quantiles exported exclusively from a single F*_{t,h}."""

    neutral_band_tau: float
    cost_rate_assumed: float
    up_probability: float
    flat_probability: float
    down_probability: float
    gross_up_probability: float
    prob_geq_zero: float
    return_quantiles: dict[str, float]
    net_return_quantiles: dict[str, float]
    price_quantiles: dict[str, float]
    merged_node_count: int
    has_point_mass: bool


class CanonicalTerminalDistribution:
    """Right-continuous canonical CDF ``F*_{t,h}(y)`` with analytical left limits and generalized inverse."""

    def __init__(
        self,
        *,
        nodes: tuple[MergedCdfNode, ...],
        lower_bound: float | None = None,
        upper_bound: float | None = None,
        lambda_left: float = 0.01,
        lambda_right: float = 0.01,
        pchip: PchipInterpolator | None = None,
    ) -> None:
        if not nodes:
            raise ValueError("CANONICAL_CDF_NODES_EMPTY")
        self.nodes = nodes
        self.lower_bound = lower_bound
        self.upper_bound = upper_bound
        self.lambda_left = max(float(lambda_left), 1e-8)
        self.lambda_right = max(float(lambda_right), 1e-8)
        self._pchip = pchip
        self.has_point_mass = any(node.u_right - node.u_left > 1e-15 for node in nodes)

    @property
    def node_count(self) -> int:
        return len(self.nodes)

    def _interior_eval(self, y: float, left_idx: int) -> float:
        n0 = self.nodes[left_idx]
        n1 = self.nodes[left_idx + 1]
        if self._pchip is not None:
            val = float(self._pchip(y))
            return min(max(val, n0.u_right), n1.u_left)
        frac = (y - n0.y) / (n1.y - n0.y)
        return float(n0.u_right + frac * (n1.u_left - n0.u_right))

    def cdf(self, y: float) -> float:
        """Right-continuous cumulative probability ``P(Y <= y) = F*_{t,h}(y)``."""
        y_val = float(y)
        if not math.isfinite(y_val):
            return 0.0 if y_val < 0 else 1.0
        if self.lower_bound is not None and y_val < self.lower_bound:
            return 0.0
        if self.upper_bound is not None and y_val >= self.upper_bound:
            return 1.0

        if len(self.nodes) == 1:
            return 0.0 if y_val < self.nodes[0].y else 1.0

        first = self.nodes[0]
        if y_val < first.y:
            if first.u_left <= 0.0:
                return 0.0
            if self.lower_bound is not None:
                if y_val <= self.lower_bound:
                    return 0.0
                return float(
                    first.u_left * (y_val - self.lower_bound) / (first.y - self.lower_bound)
                )
            return float(first.u_left * math.exp((y_val - first.y) / self.lambda_left))

        last = self.nodes[-1]
        if y_val >= last.y:
            if y_val == last.y or last.u_right >= 1.0:
                return float(last.u_right if y_val == last.y else 1.0)
            if self.upper_bound is not None:
                return float(
                    last.u_right
                    + (1.0 - last.u_right) * (y_val - last.y) / (self.upper_bound - last.y)
                )
            return float(
                1.0 - (1.0 - last.u_right) * math.exp(-(y_val - last.y) / self.lambda_right)
            )

        # Locate exact node or open interval (y_j, y_{j+1})
        for idx, node in enumerate(self.nodes):
            if y_val == node.y:
                return float(node.u_right)
            next_node = self.nodes[idx + 1]
            if node.y < y_val < next_node.y:
                return self._interior_eval(y_val, idx)
        return float(last.u_right)

    def cdf_left(self, y: float) -> float:
        """Exact analytical left limit ``P(Y < y) = lim_{x -> y^-} F*_{t,h}(x)``."""
        y_val = float(y)
        if not math.isfinite(y_val):
            return 0.0 if y_val < 0 else 1.0
        if self.lower_bound is not None and y_val <= self.lower_bound:
            return 0.0
        if self.upper_bound is not None and y_val > self.upper_bound:
            return 1.0

        if len(self.nodes) == 1:
            return 0.0 if y_val <= self.nodes[0].y else 1.0

        for node in self.nodes:
            if y_val == node.y:
                return float(node.u_left)
        if self.upper_bound is not None and y_val == self.upper_bound:
            return 1.0
        # Away from jump nodes, F* is continuous so left limit equals cdf(y)
        return self.cdf(y_val)

    def quantile(self, q: float) -> float:
        """Generalized inverse ``P_q = inf{y : F*_{t,h}(y) >= q}``."""
        q_val = float(q)
        if not math.isfinite(q_val) or not (0.0 <= q_val <= 1.0):
            raise ValueError("QUANTILE_LEVEL_OUT_OF_RANGE")
        if len(self.nodes) == 1:
            return float(self.nodes[0].y)
        if q_val <= 0.0:
            return float(self.lower_bound if self.lower_bound is not None else -math.inf)
        if q_val >= 1.0:
            if self.upper_bound is not None:
                return float(self.upper_bound)
            return float(self.nodes[-1].y if self.nodes[-1].u_right >= 1.0 else math.inf)

        first = self.nodes[0]
        if q_val <= first.u_left:
            if first.u_left <= 0.0:
                return float(first.y)
            if self.lower_bound is not None:
                return float(
                    self.lower_bound + (q_val / first.u_left) * (first.y - self.lower_bound)
                )
            ratio = max(q_val / first.u_left, 1e-300)
            return float(first.y + self.lambda_left * math.log(ratio))

        for idx, node in enumerate(self.nodes):
            if q_val <= node.u_right:
                return float(node.y)
            if idx < len(self.nodes) - 1:
                next_node = self.nodes[idx + 1]
                if q_val <= next_node.u_left:
                    if q_val == next_node.u_left or next_node.u_left <= node.u_right:
                        return float(next_node.y)
                    if self._pchip is not None:
                        return float(
                            brentq(
                                lambda x: float(self._pchip(x)) - q_val,
                                node.y,
                                next_node.y,
                                xtol=1e-13,
                            )
                        )
                    frac = (q_val - node.u_right) / (next_node.u_left - node.u_right)
                    return float(node.y + frac * (next_node.y - node.y))

        last = self.nodes[-1]
        if last.u_right >= 1.0:
            return float(last.y)
        if self.upper_bound is not None:
            return float(
                last.y
                + ((q_val - last.u_right) / (1.0 - last.u_right)) * (self.upper_bound - last.y)
            )
        tail_ratio = max((1.0 - q_val) / (1.0 - last.u_right), 1e-300)
        return float(last.y - self.lambda_right * math.log(tail_ratio))

    def survival(self, y: float) -> float:
        """Cancellation-free right tail probability ``P(Y > y) = 1 - F*_{t,h}(y)``."""
        y_val = float(y)
        if not math.isfinite(y_val):
            return 1.0 if y_val < 0 else 0.0
        if self.upper_bound is not None and y_val >= self.upper_bound:
            return 0.0
        if self.lower_bound is not None and y_val < self.lower_bound:
            return 1.0
        if len(self.nodes) > 1:
            last = self.nodes[-1]
            if y_val > last.y and last.u_right < 1.0 and self.upper_bound is None:
                return float((1.0 - last.u_right) * math.exp(-(y_val - last.y) / self.lambda_right))
        return float(min(max(1.0 - self.cdf(y_val), 0.0), 1.0))

    def export_summary(
        self,
        *,
        neutral_band_tau: float,
        cost_rate_assumed: float = 0.0,
        base_reference_value: float | None = None,
    ) -> TerminalDistributionSummary:
        """Export probabilities and quantiles from this single canonical CDF."""
        tau = max(0.0, float(neutral_band_tau))
        cost = max(0.0, float(cost_rate_assumed))

        p_down = min(max(self.cdf_left(-tau), 0.0), 1.0)
        p_up = min(max(self.survival(+tau), 0.0), max(0.0, 1.0 - p_down))
        p_flat = max(0.0, 1.0 - p_down - p_up)

        # Since tau >= 0 and F* is non-decreasing, P(Y > 0) >= P(Y > +tau)
        p_gross_up = min(max(self.survival(0.0), p_up), 1.0)
        prob_geq_zero = min(max(1.0 - self.cdf_left(0.0), p_gross_up), 1.0)

        levels = {"p10": 0.10, "p25": 0.25, "p50": 0.50, "p75": 0.75, "p90": 0.90}
        ret_q = {name: self.quantile(level) for name, level in levels.items()}
        net_q = {name: float(val - cost) for name, val in ret_q.items()}

        price_q: dict[str, float] = {}
        if (
            base_reference_value is not None
            and math.isfinite(base_reference_value)
            and base_reference_value > 0
        ):
            base = float(base_reference_value)
            for name, val in ret_q.items():
                projected = base * (1.0 + val)
                if self.lower_bound is not None and abs(self.lower_bound + 1.0) <= 1e-12:
                    projected = max(0.0, projected)
                price_q[name] = float(projected)

        return TerminalDistributionSummary(
            neutral_band_tau=tau,
            cost_rate_assumed=cost,
            up_probability=float(p_up),
            flat_probability=float(p_flat),
            down_probability=float(p_down),
            gross_up_probability=float(p_gross_up),
            prob_geq_zero=float(prob_geq_zero),
            return_quantiles=ret_q,
            net_return_quantiles=net_q,
            price_quantiles=price_q,
            merged_node_count=len(self.nodes),
            has_point_mass=self.has_point_mass,
        )


def build_canonical_terminal_distribution(
    *,
    raw_quantiles: Sequence[float],
    probability_grid: Sequence[float] = CANONICAL_PROBABILITY_GRID,
    conformal_offsets: Sequence[float] | None = None,
    pit_recalibrator: MonotonePitRecalibrator | None = None,
    lower_bound: float | None = None,
    upper_bound: float | None = None,
    tie_tolerance: float = TIE_TOLERANCE,
) -> CanonicalTerminalDistribution:
    """Construct the unique terminal distribution ``F*_{t,h}(y)`` per PLAN §4.1."""
    grid = [float(u) for u in probability_grid]
    raw = [float(y) for y in raw_quantiles]
    if len(grid) < 3 or len(raw) != len(grid):
        raise ValueError("CANONICAL_CDF_GRID_MISMATCH")
    if any(not math.isfinite(u) or not (0.0 < u < 1.0) for u in grid):
        raise ValueError("CANONICAL_CDF_GRID_INVALID")
    if any(grid[i] >= grid[i + 1] for i in range(len(grid) - 1)):
        raise ValueError("CANONICAL_CDF_GRID_NON_INCREASING")
    if any(not math.isfinite(y) for y in raw):
        raise ValueError("CANONICAL_CDF_RAW_QUANTILE_NON_FINITE")
    if lower_bound is not None and upper_bound is not None and lower_bound > upper_bound:
        raise ValueError("CANONICAL_CDF_BOUNDS_INVALID")

    offsets = (
        [float(c) for c in conformal_offsets]
        if conformal_offsets is not None
        else [0.0] * len(grid)
    )
    if len(offsets) != len(grid) or any(not math.isfinite(c) for c in offsets):
        raise ValueError("CANONICAL_CDF_OFFSETS_INVALID")

    # Step 1: First monotone non-decreasing projection -> conformal offset -> physical clip -> second projection
    first_proj = np.maximum.accumulate(np.asarray(raw, dtype=np.float64))
    shifted = first_proj + np.asarray(offsets, dtype=np.float64)
    if lower_bound is not None:
        shifted = np.maximum(shifted, float(lower_bound))
    if upper_bound is not None:
        shifted = np.minimum(shifted, float(upper_bound))
    q_rearranged = np.maximum.accumulate(shifted)

    # Step 2: Apply monotone PIT mapping g_theta(u_k)
    recal = pit_recalibrator if pit_recalibrator is not None else MonotonePitRecalibrator.identity()
    u_starred = recal.map_grid(grid)

    # Step 3: Merge tied quantiles within tie_tolerance into strictly increasing nodes
    tol = max(float(tie_tolerance), 1e-15)
    groups: list[tuple[float, list[int]]] = []
    for idx, q_val in enumerate(q_rearranged.tolist()):
        snapped = float(q_val)
        if lower_bound is not None and abs(snapped - float(lower_bound)) <= tol:
            snapped = float(lower_bound)
        if upper_bound is not None and abs(snapped - float(upper_bound)) <= tol:
            snapped = float(upper_bound)

        if not groups or (snapped - groups[-1][0]) > tol:
            groups.append((snapped, [idx]))
        else:
            groups[-1][1].append(idx)

    if len(groups) == 1:
        only_y = groups[0][0]
        return CanonicalTerminalDistribution(
            nodes=(MergedCdfNode(y=only_y, u_left=0.0, u_right=1.0),),
            lower_bound=lower_bound,
            upper_bound=upper_bound,
        )

    nodes_list: list[MergedCdfNode] = []
    for g_idx, (y_coord, member_indices) in enumerate(groups):
        u_min = min(u_starred[k] for k in member_indices)
        u_max = max(u_starred[k] for k in member_indices)
        if g_idx == 0 and lower_bound is not None and abs(y_coord - float(lower_bound)) <= tol:
            u_left = 0.0
        else:
            u_left = float(u_min)
        if (
            g_idx == len(groups) - 1
            and upper_bound is not None
            and abs(y_coord - float(upper_bound)) <= tol
        ):
            u_right = 1.0
        else:
            u_right = float(u_max)
        nodes_list.append(MergedCdfNode(y=y_coord, u_left=u_left, u_right=u_right))

    # Tail decay scales lambda_left & lambda_right matched via log-probability/survival spacing
    n0, n1 = nodes_list[0], nodes_list[1]
    log_ratio_left = math.log(max(n1.u_left, 1e-6) / max(n0.u_right, 1e-12))
    lambda_left = max(1e-8, (n1.y - n0.y) / max(log_ratio_left, 1e-6))

    nm2, nm1 = nodes_list[-2], nodes_list[-1]
    log_ratio_right = math.log(max(1.0 - nm2.u_right, 1e-6) / max(1.0 - nm1.u_left, 1e-12))
    lambda_right = max(1e-8, (nm1.y - nm2.y) / max(log_ratio_right, 1e-6))

    has_jumps = any(node.u_right - node.u_left > 1e-15 for node in nodes_list)
    pchip: PchipInterpolator | None = None
    if not has_jumps and len(nodes_list) >= 3:
        xs = np.asarray([n.y for n in nodes_list], dtype=np.float64)
        ys = np.asarray([n.u_right for n in nodes_list], dtype=np.float64)
        if np.all(np.diff(xs) > 0) and np.all(np.diff(ys) > 0):
            pchip = PchipInterpolator(xs, ys, extrapolate=False)

    return CanonicalTerminalDistribution(
        nodes=tuple(nodes_list),
        lower_bound=lower_bound,
        upper_bound=upper_bound,
        lambda_left=lambda_left,
        lambda_right=lambda_right,
        pchip=pchip,
    )
