"""Direct Multi-Horizon (`1d/7d/30d/90d`) crypto heterogeneous quantile forecaster (`IT209-21`).

Each horizon $h \\in \\{\\text{1d}, \\text{7d}, \\text{30d}, \\text{90d}\\}$ is modeled independently:
1. `HarGjrGarchScaleModel` produces positive horizon volatility scale $\\hat{\\sigma}_{t,h}$
   plus downside-asymmetry and categorical volatility regime covariates.
2. Shallow L2-regularized `HistGradientBoostingRegressor(loss="quantile", max_depth=3)`
   predicts scale-normalized quantiles $\\hat{z}_{t,h}(u_k) = Y_{t,h} / \\hat{\\sigma}_{t,h}$
   with fixed random seed and cached single-thread deterministic execution.
3. Raw horizon return quantiles $\\hat{q}_{t,h}(u_k) = \\max(-1.0, \\hat{\\sigma}_{t,h} \\hat{z}_{t,h}(u_k))$
   feed directly into `build_canonical_terminal_distribution` (`IT209-10` $\\hat{F}^*_{t,h}(y)$)
   to export guaranteed monotone quantiles and calibrated probabilities.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Final

import numpy as np
from scipy.stats import norm
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import ThreadpoolController

from app.services.asset_research.forecasting import (
    CanonicalTerminalDistribution,
    MonotonePitRecalibrator,
    TerminalDistributionSummary,
    build_canonical_terminal_distribution,
    compute_neutral_band_tau,
    fit_symmetric_conformal_offsets,
)
from app.services.asset_research.plugins.crypto.features_tier_a import CryptoTierAFeatureVector
from app.services.asset_research.plugins.crypto.volatility_har_garch import (
    SHORT_MID_HORIZON_DAYS,
    HarGjrGarchScaleForecast,
    HarGjrGarchScaleModel,
)

SHORT_MID_HORIZONS: Final[tuple[str, ...]] = ("1d", "7d", "30d", "90d")
SHORT_MID_DEFAULT_GRID: Final[tuple[float, ...]] = (
    0.05,
    0.10,
    0.25,
    0.50,
    0.75,
    0.90,
    0.95,
)

NUMERIC_FEATURE_KEYS: Final[tuple[str, ...]] = (
    "ret_1h_exact",
    "ret_24h_exact",
    "ret_168h_exact",
    "ret_720h_exact",
    "har_rv_1d",
    "har_rv_7d",
    "har_rv_30d",
    "parkinson_vol_7d",
    "taker_buy_imbalance_24h",
    "avg_trade_quote_size_24h",
    "observed_hour_coverage_24h",
    "stablecoin_depeg_bps",
)
# Total columns in X: 12 numeric + 2 scale/asymmetry + 4 categorical = 18 columns
CATEGORICAL_COLUMN_INDICES: Final[tuple[int, ...]] = (14, 15, 16, 17)

_CACHED_CONTROLLER: ThreadpoolController | None = None


@contextmanager
def _single_thread_limit() -> Iterator[None]:
    """Reuse one cached `ThreadpoolController` so macOS `dyld` is scanned only once."""
    global _CACHED_CONTROLLER
    if _CACHED_CONTROLLER is None:
        _CACHED_CONTROLLER = ThreadpoolController()
    with _CACHED_CONTROLLER.limit(limits=1):
        yield


@dataclass(frozen=True, slots=True)
class CryptoShortMidTrainingSample:
    """One PIT historical training/calibration observation for a specific horizon $h$."""

    open_time_ms: int
    maturity_time_ms: int
    tier_a_features: CryptoTierAFeatureVector
    recent_daily_returns: tuple[float, ...]
    realized_total_return: float  # Y_{t,h} in [-1.0, +inf)


@dataclass(frozen=True, slots=True)
class DirectHorizonPrediction:
    """Calibrated terminal distribution output for one `(coin, cutoff, horizon)`."""

    horizon_code: str
    scale_forecast: HarGjrGarchScaleForecast
    raw_return_quantiles: tuple[float, ...]
    conformal_offsets: tuple[float, ...]
    distribution: CanonicalTerminalDistribution
    summary: TerminalDistributionSummary


def _extract_design_row(
    feat: CryptoTierAFeatureVector,
    scale: HarGjrGarchScaleForecast,
) -> list[float]:
    vals = feat.values
    row: list[float] = []
    for key in NUMERIC_FEATURE_KEYS:
        raw = vals.get(key)
        row.append(float(raw) if raw is not None and math.isfinite(raw) else float("nan"))
    row.append(float(scale.blended_horizon_sigma))
    row.append(float(scale.downside_asymmetry_ratio))
    row.append(1.0 if (vals.get("has_gap_24h_flag") or 0.0) >= 0.5 else 0.0)
    row.append(1.0 if (vals.get("composite_degraded_single_venue_flag") or 0.0) >= 0.5 else 0.0)
    row.append(1.0 if (vals.get("stablecoin_depeg_active_flag") or 0.0) >= 0.5 else 0.0)
    row.append(float(scale.volatility_regime_cat))
    return row


class SingleHorizonDirectQuantileHead:
    """Independent Direct Multi-Horizon quantile head for a single $h \\in \\{1d,7d,30d,90d\\}$."""

    def __init__(
        self,
        *,
        horizon_code: str,
        scale_model: HarGjrGarchScaleModel,
        probability_grid: Sequence[float] = SHORT_MID_DEFAULT_GRID,
        random_seed: int = 20921,
        max_iter: int = 20,
        min_samples_leaf: int = 8,
        l2_regularization: float = 1.5,
        neutral_band_kappa: float = 0.15,
    ) -> None:
        if horizon_code not in SHORT_MID_HORIZON_DAYS:
            raise ValueError(f"Unsupported short/mid horizon: {horizon_code}")
        self.horizon_code = horizon_code
        self.scale_model = scale_model
        self.probability_grid = tuple(float(u) for u in probability_grid)
        self.random_seed = int(random_seed)
        self.max_iter = int(max_iter)
        self.min_samples_leaf = int(min_samples_leaf)
        self.l2_regularization = float(l2_regularization)
        self.neutral_band_kappa = float(neutral_band_kappa)

        self._models: dict[float, HistGradientBoostingRegressor] = {}
        self._prior_z_quantiles: tuple[float, ...] = tuple(
            float(norm.ppf(u)) for u in self.probability_grid
        )
        self._conformal_offsets: tuple[float, ...] = (0.0,) * len(self.probability_grid)
        self._pit_recalibrator: MonotonePitRecalibrator = MonotonePitRecalibrator.identity()
        self._is_tree_fitted = False

    @property
    def conformal_offsets(self) -> tuple[float, ...]:
        return self._conformal_offsets

    @property
    def pit_recalibrator(self) -> MonotonePitRecalibrator:
        return self._pit_recalibrator

    def _forecast_sample_scale(
        self,
        feat: CryptoTierAFeatureVector,
        recent_daily_returns: Sequence[float],
    ) -> HarGjrGarchScaleForecast:
        v = feat.values
        return self.scale_model.forecast_scale(
            horizon_code=self.horizon_code,
            rv_1d=v.get("har_rv_1d"),
            rv_7d=v.get("har_rv_7d"),
            rv_30d=v.get("har_rv_30d"),
            recent_daily_returns=recent_daily_returns,
        )

    def fit_trees(self, train_samples: Sequence[CryptoShortMidTrainingSample]) -> None:
        """Fit per-quantile shallow regularized HGB trees in deterministic single-thread mode."""
        if not train_samples:
            self._models = {}
            self._is_tree_fitted = False
            return

        rows: list[list[float]] = []
        z_targets: list[float] = []
        for sample in train_samples:
            if not math.isfinite(sample.realized_total_return):
                continue
            y_ret = max(-1.0, float(sample.realized_total_return))
            sc = self._forecast_sample_scale(sample.tier_a_features, sample.recent_daily_returns)
            rows.append(_extract_design_row(sample.tier_a_features, sc))
            z_targets.append(y_ret / max(sc.blended_horizon_sigma, 1e-6))

        if len(z_targets) < max(16, 2 * self.min_samples_leaf):
            if z_targets:
                arr = np.asarray(z_targets, dtype=np.float64)
                self._prior_z_quantiles = tuple(
                    float(np.quantile(arr, u)) for u in self.probability_grid
                )
            self._models = {}
            self._is_tree_fitted = False
            return

        x_mat = np.asarray(rows, dtype=np.float64)
        y_vec = np.asarray(z_targets, dtype=np.float64)
        self._prior_z_quantiles = tuple(float(np.quantile(y_vec, u)) for u in self.probability_grid)

        models: dict[float, HistGradientBoostingRegressor] = {}
        with _single_thread_limit():
            for idx, q_level in enumerate(self.probability_grid):
                est = HistGradientBoostingRegressor(
                    loss="quantile",
                    quantile=q_level,
                    max_depth=3,
                    max_leaf_nodes=7,
                    min_samples_leaf=self.min_samples_leaf,
                    l2_regularization=self.l2_regularization,
                    learning_rate=0.08,
                    max_iter=self.max_iter,
                    categorical_features=list(CATEGORICAL_COLUMN_INDICES),
                    early_stopping=False,
                    random_state=self.random_seed + idx * 17,
                )
                est.fit(x_mat, y_vec)
                models[q_level] = est
        self._models = models
        self._is_tree_fitted = True

    def _predict_batch_raw(
        self,
        features_and_returns: Sequence[tuple[CryptoTierAFeatureVector, Sequence[float]]],
    ) -> tuple[list[HarGjrGarchScaleForecast], list[tuple[float, ...]]]:
        if not features_and_returns:
            return ([], [])
        scales = [self._forecast_sample_scale(feat, rets) for feat, rets in features_and_returns]
        if not self._is_tree_fitted or not self._models:
            raw_list = [
                tuple(max(-1.0, sc.blended_horizon_sigma * z_q) for z_q in self._prior_z_quantiles)
                for sc in scales
            ]
            return (scales, raw_list)

        x_mat = np.asarray(
            [
                _extract_design_row(feat, sc)
                for (feat, _), sc in zip(features_and_returns, scales, strict=True)
            ],
            dtype=np.float64,
        )
        sig_vec = np.asarray([sc.blended_horizon_sigma for sc in scales], dtype=np.float64)
        n_rows = x_mat.shape[0]
        k_cols = len(self.probability_grid)
        q_mat = np.empty((n_rows, k_cols), dtype=np.float64)

        with _single_thread_limit():
            for idx, q_level in enumerate(self.probability_grid):
                z_hat = np.asarray(self._models[q_level].predict(x_mat), dtype=np.float64)
                z_shrunk = 0.85 * z_hat + 0.15 * self._prior_z_quantiles[idx]
                q_mat[:, idx] = np.maximum(-1.0, sig_vec * z_shrunk)

        return (scales, [tuple(float(v) for v in q_mat[r]) for r in range(n_rows)])

    def predict_raw_quantiles(
        self,
        *,
        tier_a_features: CryptoTierAFeatureVector,
        recent_daily_returns: Sequence[float] = (),
    ) -> tuple[HarGjrGarchScaleForecast, tuple[float, ...]]:
        """Predict pre-conformal horizon return quantiles in $[-1.0, +\\infty)$."""
        scales, raws = self._predict_batch_raw([(tier_a_features, recent_daily_returns)])
        return (scales[0], raws[0])

    def fit_calibration(
        self,
        calibration_samples: Sequence[CryptoShortMidTrainingSample],
        *,
        min_conformal_samples: float = 15.0,
        min_pit_samples: float = 30.0,
    ) -> None:
        """Fit symmetric conformal quantile offsets and monotone PIT recalibrator on purged cal fold."""
        valid_cal = [s for s in calibration_samples if math.isfinite(s.realized_total_return)]
        if not valid_cal:
            self._conformal_offsets = (0.0,) * len(self.probability_grid)
            self._pit_recalibrator = MonotonePitRecalibrator.identity()
            return

        _, raw_q_rows = self._predict_batch_raw(
            [(s.tier_a_features, s.recent_daily_returns) for s in valid_cal]
        )
        y_true = [max(-1.0, float(s.realized_total_return)) for s in valid_cal]

        self._conformal_offsets = fit_symmetric_conformal_offsets(
            raw_oof_quantiles=raw_q_rows,
            actual_returns=y_true,
            probability_grid=self.probability_grid,
            min_effective_samples=min_conformal_samples,
        )

        pit_vals: list[float] = []
        for rq, y_val in zip(raw_q_rows, y_true, strict=True):
            pre_cdf = build_canonical_terminal_distribution(
                raw_quantiles=rq,
                probability_grid=self.probability_grid,
                conformal_offsets=self._conformal_offsets,
                lower_bound=-1.0,
            )
            pit_vals.append(pre_cdf.cdf(y_val))

        self._pit_recalibrator = MonotonePitRecalibrator.fit(
            pit_vals,
            min_cal_eff=min_pit_samples,
        )

    def predict_batch_distributions(
        self,
        samples: Sequence[tuple[CryptoTierAFeatureVector, Sequence[float]]],
        *,
        cost_rate_assumed: float = 0.002,
        reference_price: float | None = None,
    ) -> list[DirectHorizonPrediction]:
        """Vectorized batch terminal distribution prediction across an OOF test fold."""
        scales, raw_rows = self._predict_batch_raw(samples)
        out: list[DirectHorizonPrediction] = []
        for (feat, _), scale, raw_q in zip(samples, scales, raw_rows, strict=True):
            dist = build_canonical_terminal_distribution(
                raw_quantiles=raw_q,
                probability_grid=self.probability_grid,
                conformal_offsets=self._conformal_offsets,
                pit_recalibrator=self._pit_recalibrator,
                lower_bound=-1.0,
            )
            tau_h = compute_neutral_band_tau(
                cost_rate_assumed=cost_rate_assumed,
                prior_horizon_sigma=scale.blended_horizon_sigma,
                kappa=self.neutral_band_kappa,
            )
            ref_px = (
                reference_price if reference_price is not None else feat.values.get("close_price")
            )
            summary = dist.export_summary(
                neutral_band_tau=tau_h,
                cost_rate_assumed=cost_rate_assumed,
                base_reference_value=ref_px,
            )
            out.append(
                DirectHorizonPrediction(
                    horizon_code=self.horizon_code,
                    scale_forecast=scale,
                    raw_return_quantiles=raw_q,
                    conformal_offsets=self._conformal_offsets,
                    distribution=dist,
                    summary=summary,
                )
            )
        return out

    def predict_distribution(
        self,
        *,
        tier_a_features: CryptoTierAFeatureVector,
        recent_daily_returns: Sequence[float] = (),
        cost_rate_assumed: float = 0.002,
        reference_price: float | None = None,
    ) -> DirectHorizonPrediction:
        """Predict unique terminal distribution $\\hat{F}^*_{t,h}(y)$ and coherent probabilities."""
        return self.predict_batch_distributions(
            [(tier_a_features, recent_daily_returns)],
            cost_rate_assumed=cost_rate_assumed,
            reference_price=reference_price,
        )[0]


class CryptoShortMidDirectForecaster:
    """4-horizon (`1d/7d/30d/90d`) Direct Multi-Horizon crypto forecaster ensemble."""

    def __init__(
        self,
        *,
        scale_model: HarGjrGarchScaleModel,
        horizons: Sequence[str] = SHORT_MID_HORIZONS,
        random_seed: int = 20921,
        max_iter: int = 20,
        min_samples_leaf: int = 8,
    ) -> None:
        self.scale_model = scale_model
        self.horizons = tuple(horizons)
        self.heads: dict[str, SingleHorizonDirectQuantileHead] = {
            h: SingleHorizonDirectQuantileHead(
                horizon_code=h,
                scale_model=scale_model,
                random_seed=random_seed + idx * 101,
                max_iter=max_iter,
                min_samples_leaf=min_samples_leaf,
            )
            for idx, h in enumerate(self.horizons)
        }

    def fit_horizon(
        self,
        *,
        horizon_code: str,
        train_samples: Sequence[CryptoShortMidTrainingSample],
        calibration_samples: Sequence[CryptoShortMidTrainingSample] = (),
    ) -> SingleHorizonDirectQuantileHead:
        head = self.heads[horizon_code]
        head.fit_trees(train_samples)
        head.fit_calibration(calibration_samples)
        return head

    def predict_all_horizons(
        self,
        *,
        tier_a_features: CryptoTierAFeatureVector,
        recent_daily_returns: Sequence[float] = (),
        cost_rate_assumed: float = 0.002,
        reference_price: float | None = None,
    ) -> Mapping[str, DirectHorizonPrediction]:
        return {
            h: self.heads[h].predict_distribution(
                tier_a_features=tier_a_features,
                recent_daily_returns=recent_daily_returns,
                cost_rate_assumed=cost_rate_assumed,
                reference_price=reference_price,
            )
            for h in self.horizons
        }
