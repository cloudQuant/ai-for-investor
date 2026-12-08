"""Long-horizon (`180d/365d`) unequal-weight correlation-aware pooled crypto forecaster (`IT209-23`)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from app.services.asset_research.forecasting import (
    CANONICAL_PROBABILITY_GRID,
    CanonicalTerminalDistribution,
    GatedTermForecastOutput,
    MonotonePitRecalibrator,
    NeffComputationResult,
    TerminalDistributionSummary,
    build_canonical_terminal_distribution,
    compute_neutral_band_tau,
    compute_shrunk_horizon_sigma,
    fit_symmetric_conformal_offsets,
    gate_terminal_forecast_by_state_machine,
    project_volatility_cone_quantiles,
)
from app.services.asset_research.plugins.crypto.features_tier_a import CryptoTierAFeatureVector
from app.services.asset_research.plugins.crypto.forecaster_short_mid import (
    NUMERIC_FEATURE_KEYS,
    _single_thread_limit,
)
from app.services.asset_research.plugins.crypto.universe import (
    CryptoPitUniverseRegistry,
    PitTurnoverObservation,
)

LONG_POOLED_HORIZONS: Final[tuple[str, ...]] = ("180d", "365d")
LONG_HORIZON_DAYS: Final[dict[str, int]] = {"180d": 180, "365d": 365}
MAX_COIN_POOL_SHARE: Final[float] = 0.25
MIN_POOLED_COINS: Final[int] = 4
DEFAULT_CONE_SHRINKAGE_BY_HORIZON: Final[dict[str, float]] = {"180d": 0.45, "365d": 0.55}
POOLED_CATEGORICAL_INDICES: Final[tuple[int, ...]] = (13, 14, 15)


def ms_to_utc(epoch_ms: int) -> datetime:
    return datetime.fromtimestamp(epoch_ms / 1000.0, tz=UTC)


@dataclass(frozen=True, slots=True)
class CryptoLongPooledSample:
    """One historical PIT observation for cross-coin long-horizon (`180d/365d`) modeling."""

    asset_code: str
    canonical_id: str
    benchmark_id: str
    open_time_ms: int
    maturity_time_ms: int
    tier_a_features: CryptoTierAFeatureVector
    recent_daily_returns: tuple[float, ...]
    realized_total_return: float
    rolling_30d_usd_turnover: float = 50_000_000.0
    turnover_observation: PitTurnoverObservation | None = None


@dataclass(frozen=True, slots=True)
class PooledCohortWeightSummary:
    """Water-filling weight audit enforcing `<= 0.25` training/eval cap and `>= 4` coins."""

    active_coins: tuple[str, ...]
    active_coin_count: int
    training_weights_by_coin: dict[str, float]
    training_weights_by_canonical_id: dict[str, float]
    max_training_weight: float
    eval_share_by_coin: dict[str, float]
    max_eval_sample_share: float
    pooled_eligible: bool
    degraded_to_single_coin: bool
    pit_excluded_sample_count: int
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class LongPooledPrediction:
    """Ungated and state-machine-gated terminal forecast for one `(coin, cutoff, horizon)`."""

    asset_code: str
    canonical_id: str
    horizon_code: str
    open_time_ms: int
    cone_horizon_sigma: float
    cone_prior_quantiles: tuple[float, ...]
    raw_blended_quantiles: tuple[float, ...]
    distribution: CanonicalTerminalDistribution
    ungated_summary: TerminalDistributionSummary
    gated_output: GatedTermForecastOutput


def waterfill_capped_simplex_weights(
    raw_masses: Mapping[str, float],
    *,
    cap: float = MAX_COIN_POOL_SHARE,
) -> dict[str, float]:
    """Project positive coin masses onto `{w >= 0 : sum(w) == 1, w_i <= cap}` when feasible."""
    positive = {k: max(float(v), 1e-12) for k, v in sorted(raw_masses.items()) if float(v) > 0.0}
    if not positive:
        return {}
    if len(positive) * cap < 1.0 - 1e-12:
        uniform = 1.0 / float(len(positive))
        return dict.fromkeys(positive, uniform)

    locked: dict[str, float] = {}
    free = dict(positive)
    remaining = 1.0
    while free:
        tot = sum(free.values())
        tentative = {k: remaining * (val / tot) for k, val in free.items()}
        over = [k for k, w in tentative.items() if w > cap + 1e-12]
        if not over:
            locked.update(tentative)
            break
        for k in over:
            locked[k] = cap
            del free[k]
        remaining = max(0.0, 1.0 - sum(locked.values()))
        if remaining <= 1e-12 and free:
            for k in free:
                locked[k] = 0.0
            break
    norm_sum = sum(locked.values())
    return {k: locked[k] / norm_sum for k in sorted(locked)}


def filter_pit_visible_pooled_samples(
    samples: Sequence[CryptoLongPooledSample],
    *,
    universe_registry: CryptoPitUniverseRegistry | None,
    min_horizon_days: int = 0,
) -> tuple[list[CryptoLongPooledSample], int]:
    """Filter pooled samples by PIT universe membership and reject premature maturity spoofing."""
    min_span_ms = max(0, int(min_horizon_days)) * 86_400_000
    accepted: list[CryptoLongPooledSample] = []
    excluded = 0
    cache: dict[tuple[int, str | None], frozenset[str]] = {}
    for sample in samples:
        if (
            sample.maturity_time_ms <= sample.open_time_ms
            or (min_span_ms > 0 and sample.maturity_time_ms - sample.open_time_ms < min_span_ms)
            or not math.isfinite(sample.realized_total_return)
        ):
            excluded += 1
            continue
        if universe_registry is None:
            accepted.append(sample)
            continue
        snap_id = sample.turnover_observation.snapshot_id if sample.turnover_observation else None
        key = (sample.open_time_ms, snap_id)
        if key not in cache:
            members = universe_registry.visible_members_at(
                ms_to_utc(sample.open_time_ms),
                turnover_observation=sample.turnover_observation,
            )
            cache[key] = frozenset(m.asset_code.upper() for m in members)
        if sample.asset_code.upper() in cache[key]:
            accepted.append(sample)
        else:
            excluded += 1
    return (accepted, excluded)


def cap_eval_samples_to_quarter_share(
    eval_samples: Sequence[CryptoLongPooledSample],
    *,
    cap: float = MAX_COIN_POOL_SHARE,
) -> list[CryptoLongPooledSample]:
    """Deterministically cap per-coin evaluation row count so `max_eval_sample_share <= 0.25`."""
    by_coin: dict[str, list[CryptoLongPooledSample]] = {}
    for sample in sorted(eval_samples, key=lambda s: (s.open_time_ms, s.asset_code.upper())):
        by_coin.setdefault(sample.asset_code.upper(), []).append(sample)
    if len(by_coin) < MIN_POOLED_COINS:
        return list(eval_samples)
    counts = {c: len(rows) for c, rows in by_coin.items()}
    while True:
        total = sum(counts.values())
        if total == 0:
            break
        max_allowed = max(1, int(math.floor(total * cap + 1e-9)))
        trimmed = False
        for c in sorted(counts):
            if counts[c] > max_allowed:
                counts[c] = max_allowed
                trimmed = True
        if not trimmed:
            break
    balanced = [s for code, rows in sorted(by_coin.items()) for s in rows[-counts[code] :]]
    balanced.sort(key=lambda s: (s.open_time_ms, s.asset_code.upper()))
    return balanced


def build_pooled_cohort_weights(
    *,
    train_samples: Sequence[CryptoLongPooledSample],
    eval_samples: Sequence[CryptoLongPooledSample] = (),
    pit_excluded_count: int = 0,
    rebalance_eval_weights: bool = True,
) -> tuple[PooledCohortWeightSummary, np.ndarray, list[float]]:
    """Compute per-sample training & evaluation weights enforcing `<= 0.25` cap and `>= 4` coins."""
    by_coin_train: dict[str, list[int]] = {}
    canonical_by_coin: dict[str, str] = {}
    raw_mass: dict[str, float] = {}
    for idx, sample in enumerate(train_samples):
        code = sample.asset_code.upper()
        by_coin_train.setdefault(code, []).append(idx)
        canonical_by_coin[code] = sample.canonical_id
        raw_mass[code] = raw_mass.get(code, 0.0) + math.sqrt(
            max(sample.rolling_30d_usd_turnover, 1.0)
        )

    coin_train_w = waterfill_capped_simplex_weights(raw_mass, cap=MAX_COIN_POOL_SHARE)
    sample_train_w = np.zeros(len(train_samples), dtype=np.float64)
    for code, indices in by_coin_train.items():
        sample_train_w[indices] = coin_train_w[code] / float(len(indices))

    by_coin_eval: dict[str, list[int]] = {}
    for idx, sample in enumerate(eval_samples):
        code = sample.asset_code.upper()
        by_coin_eval.setdefault(code, []).append(idx)
        canonical_by_coin.setdefault(code, sample.canonical_id)

    eval_weights = [1.0] * len(eval_samples)
    eval_shares: dict[str, float] = {}
    if eval_samples:
        tot_eval = float(len(eval_samples))
        eval_shares = {c: len(ix) / tot_eval for c, ix in sorted(by_coin_eval.items())}
        if rebalance_eval_weights and len(by_coin_eval) >= MIN_POOLED_COINS:
            capped_w = waterfill_capped_simplex_weights(
                {c: float(len(ix)) for c, ix in by_coin_eval.items()},
                cap=MAX_COIN_POOL_SHARE,
            )
            for code, indices in by_coin_eval.items():
                per_eval = capped_w[code] / float(len(indices))
                for idx in indices:
                    eval_weights[idx] = per_eval

    active_coins = tuple(sorted(set(by_coin_train) | set(by_coin_eval)))
    eff_count = (
        min(len(by_coin_train), len(by_coin_eval))
        if (train_samples and eval_samples)
        else (len(by_coin_train) or len(by_coin_eval))
    )
    max_tw = max(coin_train_w.values(), default=0.0)
    max_es = max(eval_shares.values(), default=0.0)

    reasons: list[str] = []
    if pit_excluded_count > 0:
        reasons.append("CRYPTO.PIT_UNIVERSE_EXCLUDED_NONVISIBLE_SAMPLES")
    if eff_count < MIN_POOLED_COINS:
        reasons.append("FORECAST.POOLED_COHORT_DEGRADED_LT_4_INSTRUMENTS")
    if max_tw > MAX_COIN_POOL_SHARE + 1e-9:
        reasons.append("FORECAST.POOLED_TRAINING_WEIGHT_EXCEEDS_025")
    if max_es > MAX_COIN_POOL_SHARE + 1e-9:
        reasons.append("FORECAST.POOLED_EVAL_SHARE_EXCEEDS_025")

    pooled_ok = (
        eff_count >= MIN_POOLED_COINS
        and max_tw <= MAX_COIN_POOL_SHARE + 1e-9
        and max_es <= MAX_COIN_POOL_SHARE + 1e-9
    )
    summary = PooledCohortWeightSummary(
        active_coins=active_coins,
        active_coin_count=eff_count,
        training_weights_by_coin=coin_train_w,
        training_weights_by_canonical_id={canonical_by_coin[c]: w for c, w in coin_train_w.items()},
        max_training_weight=max_tw,
        eval_share_by_coin=eval_shares,
        max_eval_sample_share=max_es,
        pooled_eligible=pooled_ok,
        degraded_to_single_coin=not pooled_ok,
        pit_excluded_sample_count=pit_excluded_count,
        reason_codes=tuple(reasons),
    )
    return (summary, sample_train_w, eval_weights)


def _estimate_short_daily_vol(
    feat: CryptoTierAFeatureVector,
    recent_daily_returns: Sequence[float],
) -> float:
    vals = feat.values
    cands = [
        float(v)
        for v in (vals.get("har_rv_30d"), vals.get("har_rv_7d"), vals.get("parkinson_vol_7d"))
        if v is not None and math.isfinite(float(v)) and float(v) > 0.0
    ]
    clean = [float(r) for r in recent_daily_returns if math.isfinite(float(r))]
    if len(clean) >= 5:
        cands.append(float(np.std(np.asarray(clean, dtype=np.float64), ddof=1)))
    return max(float(np.median(cands)) if cands else 0.035, 1e-4)


def _estimate_cone_sigma(
    feat: CryptoTierAFeatureVector,
    recent_daily_returns: Sequence[float],
    horizon_days: int,
) -> float:
    return compute_shrunk_horizon_sigma(
        short_term_daily_sigma=_estimate_short_daily_vol(feat, recent_daily_returns),
        effective_calendar_days=float(horizon_days),
        long_run_daily_sigma=0.038,
    )


def _design_row(feat: CryptoTierAFeatureVector, cone_sigma: float) -> list[float]:
    vals = feat.values
    row: list[float] = []
    for k in NUMERIC_FEATURE_KEYS:
        raw_v = vals.get(k)
        row.append(float(raw_v) if raw_v is not None and math.isfinite(raw_v) else float("nan"))
    row.extend(
        (
            float(cone_sigma),
            1.0 if (vals.get("has_gap_24h_flag") or 0.0) >= 0.5 else 0.0,
            1.0 if (vals.get("composite_degraded_single_venue_flag") or 0.0) >= 0.5 else 0.0,
            1.0 if (vals.get("stablecoin_depeg_active_flag") or 0.0) >= 0.5 else 0.0,
        )
    )
    return row


class CryptoLongHorizonPooledForecaster:
    """Cross-coin pooled regularized quantile + volatility-cone shrinkage model (`180d/365d`)."""

    def __init__(
        self,
        *,
        horizon_code: str,
        universe_registry: CryptoPitUniverseRegistry | None = None,
        probability_grid: Sequence[float] = CANONICAL_PROBABILITY_GRID,
        cone_shrinkage_weight: float | None = None,
        random_seed: int = 20923,
        max_iter: int = 18,
        min_samples_leaf: int = 8,
        l2_regularization: float = 4.0,
        neutral_band_kappa: float = 0.15,
    ) -> None:
        if horizon_code not in LONG_HORIZON_DAYS:
            raise ValueError(f"Unsupported long pooled horizon: {horizon_code}")
        self.horizon_code = horizon_code
        self.horizon_days = LONG_HORIZON_DAYS[horizon_code]
        self.universe_registry = universe_registry
        self.probability_grid = tuple(float(u) for u in probability_grid)
        self.cone_shrinkage_weight = (
            float(cone_shrinkage_weight)
            if cone_shrinkage_weight is not None
            else DEFAULT_CONE_SHRINKAGE_BY_HORIZON[horizon_code]
        )
        self.random_seed = int(random_seed)
        self.max_iter = int(max_iter)
        self.min_samples_leaf = int(min_samples_leaf)
        self.l2_regularization = float(l2_regularization)
        self.neutral_band_kappa = float(neutral_band_kappa)
        self._models: dict[float, HistGradientBoostingRegressor] = {}
        self._conformal_offsets: tuple[float, ...] = (0.0,) * len(self.probability_grid)
        self._pit_recalibrator: MonotonePitRecalibrator = MonotonePitRecalibrator.identity()
        self._cohort_summary: PooledCohortWeightSummary | None = None
        self._is_tree_fitted = False

    @property
    def cohort_summary(self) -> PooledCohortWeightSummary | None:
        return self._cohort_summary

    def fit(
        self,
        train_samples: Sequence[CryptoLongPooledSample],
        calibration_samples: Sequence[CryptoLongPooledSample] = (),
        *,
        min_conformal_samples: float = 15.0,
        min_pit_samples: float = 30.0,
    ) -> PooledCohortWeightSummary:
        """Fit pooled quantile trees over PIT-visible coins with `max_training_weight <= 0.25`."""
        pit_train, exc_tr = filter_pit_visible_pooled_samples(
            train_samples, universe_registry=self.universe_registry
        )
        pit_cal, exc_cal = filter_pit_visible_pooled_samples(
            calibration_samples, universe_registry=self.universe_registry
        )
        cohort, sample_weights, _ = build_pooled_cohort_weights(
            train_samples=pit_train, pit_excluded_count=exc_tr + exc_cal
        )
        self._cohort_summary = cohort
        if len(pit_train) < max(16, 2 * self.min_samples_leaf):
            self._models = {}
            self._is_tree_fitted = False
            self._conformal_offsets = (0.0,) * len(self.probability_grid)
            self._pit_recalibrator = MonotonePitRecalibrator.identity()
            return cohort

        sigmas = [
            _estimate_cone_sigma(s.tier_a_features, s.recent_daily_returns, self.horizon_days)
            for s in pit_train
        ]
        x_mat = np.asarray(
            [_design_row(s.tier_a_features, sig) for s, sig in zip(pit_train, sigmas, strict=True)],
            dtype=np.float64,
        )
        y_vec = np.asarray(
            [
                max(-1.0, float(s.realized_total_return)) / max(sig, 1e-6)
                for s, sig in zip(pit_train, sigmas, strict=True)
            ],
            dtype=np.float64,
        )
        models: dict[float, HistGradientBoostingRegressor] = {}
        with _single_thread_limit():
            for idx, q_level in enumerate(self.probability_grid):
                est = HistGradientBoostingRegressor(
                    loss="quantile",
                    quantile=q_level,
                    max_depth=2,
                    max_leaf_nodes=5,
                    min_samples_leaf=self.min_samples_leaf,
                    l2_regularization=self.l2_regularization,
                    learning_rate=0.06,
                    max_iter=self.max_iter,
                    categorical_features=list(POOLED_CATEGORICAL_INDICES),
                    early_stopping=False,
                    random_state=self.random_seed + idx * 19,
                )
                est.fit(x_mat, y_vec, sample_weight=sample_weights)
                models[q_level] = est
        self._models = models
        self._is_tree_fitted = True

        if pit_cal:
            _, _, raw_rows = self._predict_raw_batch(pit_cal)
            y_cal = [max(-1.0, float(s.realized_total_return)) for s in pit_cal]
            self._conformal_offsets = fit_symmetric_conformal_offsets(
                raw_oof_quantiles=raw_rows,
                actual_returns=y_cal,
                probability_grid=self.probability_grid,
                min_effective_samples=min_conformal_samples,
            )
            pit_u = [
                build_canonical_terminal_distribution(
                    raw_quantiles=rq,
                    probability_grid=self.probability_grid,
                    conformal_offsets=self._conformal_offsets,
                    lower_bound=-1.0,
                ).cdf(yv)
                for rq, yv in zip(raw_rows, y_cal, strict=True)
            ]
            self._pit_recalibrator = MonotonePitRecalibrator.fit(pit_u, min_cal_eff=min_pit_samples)
        else:
            self._conformal_offsets = (0.0,) * len(self.probability_grid)
            self._pit_recalibrator = MonotonePitRecalibrator.identity()
        return cohort

    def _predict_raw_batch(
        self, samples: Sequence[CryptoLongPooledSample]
    ) -> tuple[list[float], list[tuple[float, ...]], list[tuple[float, ...]]]:
        if not samples:
            return ([], [], [])
        daily_vols = [
            _estimate_short_daily_vol(s.tier_a_features, s.recent_daily_returns) for s in samples
        ]
        sigmas = [
            compute_shrunk_horizon_sigma(
                short_term_daily_sigma=dv,
                effective_calendar_days=float(self.horizon_days),
                long_run_daily_sigma=0.038,
            )
            for dv in daily_vols
        ]
        priors = [
            project_volatility_cone_quantiles(
                daily_sigma=dv,
                effective_calendar_days=float(self.horizon_days),
                long_run_daily_sigma=0.038,
                probability_grid=self.probability_grid,
                fat_tail_df=5.0,
                lower_bound=-1.0,
            )
            for dv in daily_vols
        ]
        if not self._is_tree_fitted or not self._models:
            return (sigmas, priors, list(priors))

        x_mat = np.asarray(
            [_design_row(s.tier_a_features, sig) for s, sig in zip(samples, sigmas, strict=True)],
            dtype=np.float64,
        )
        sig_arr = np.asarray(sigmas, dtype=np.float64)
        cone_mat = np.asarray(priors, dtype=np.float64)
        blended = np.empty((x_mat.shape[0], len(self.probability_grid)), dtype=np.float64)
        alpha = self.cone_shrinkage_weight
        if self._cohort_summary is not None and self._cohort_summary.degraded_to_single_coin:
            alpha = max(alpha, 0.75)

        with _single_thread_limit():
            for idx, q_level in enumerate(self.probability_grid):
                z_hat = np.asarray(self._models[q_level].predict(x_mat), dtype=np.float64)
                blended[:, idx] = np.maximum(
                    -1.0, (1.0 - alpha) * (sig_arr * z_hat) + alpha * cone_mat[:, idx]
                )
        return (
            sigmas,
            priors,
            [tuple(float(v) for v in blended[r]) for r in range(x_mat.shape[0])],
        )

    def predict_gated_batch(
        self,
        samples: Sequence[CryptoLongPooledSample],
        *,
        neff_result: NeffComputationResult,
        oof_evaluated: bool = True,
        oof_interval_80_coverage: float | None = None,
        baseline_brier_score: float | None = None,
        bss_ci95_lower: float | None = None,
        multiple_comparisons_controlled: bool = True,
        cost_rate_assumed: float = 0.002,
        extra_reason_codes: Sequence[str] = (),
    ) -> list[LongPooledPrediction]:
        """Predict canonical distributions and enforce `N_eff < 10 -> SCENARIO_CONE_ONLY` gating."""
        sigmas, cone_priors, raw_rows = self._predict_raw_batch(samples)
        cohort_reasons = list(self._cohort_summary.reason_codes) if self._cohort_summary else []
        merged_reasons = tuple(dict.fromkeys([*cohort_reasons, *extra_reason_codes]))
        outputs: list[LongPooledPrediction] = []
        for sample, sig, cone_q, raw_q in zip(samples, sigmas, cone_priors, raw_rows, strict=True):
            dist = build_canonical_terminal_distribution(
                raw_quantiles=raw_q,
                probability_grid=self.probability_grid,
                conformal_offsets=self._conformal_offsets,
                pit_recalibrator=self._pit_recalibrator,
                lower_bound=-1.0,
            )
            tau_h = compute_neutral_band_tau(
                cost_rate_assumed=cost_rate_assumed,
                prior_horizon_sigma=sig,
                kappa=self.neutral_band_kappa,
            )
            summary = dist.export_summary(
                neutral_band_tau=tau_h,
                cost_rate_assumed=cost_rate_assumed,
                base_reference_value=sample.tier_a_features.values.get("close_price"),
            )
            base_gated = gate_terminal_forecast_by_state_machine(
                asset_type="crypto",
                distribution_summary=summary,
                neff_result=neff_result,
                has_required_pit_fields=True,
                history_bar_count=max(len(sample.recent_daily_returns), 60),
                oof_evaluated=oof_evaluated,
                oof_interval_80_coverage=oof_interval_80_coverage,
                baseline_brier_score=baseline_brier_score,
                bss_ci95_lower=bss_ci95_lower,
                multiple_comparisons_controlled=multiple_comparisons_controlled,
                is_pooled=True,
            )
            gated = GatedTermForecastOutput(
                disclosure_tier=base_gated.disclosure_tier,
                registry_status=base_gated.registry_status,
                n_eff=base_gated.n_eff,
                up_probability=base_gated.up_probability,
                flat_probability=base_gated.flat_probability,
                down_probability=base_gated.down_probability,
                gross_up_probability=base_gated.gross_up_probability,
                return_quantiles=base_gated.return_quantiles,
                price_quantiles=base_gated.price_quantiles,
                reason_codes=tuple(dict.fromkeys([*base_gated.reason_codes, *merged_reasons])),
            )
            outputs.append(
                LongPooledPrediction(
                    asset_code=sample.asset_code.upper(),
                    canonical_id=sample.canonical_id,
                    horizon_code=self.horizon_code,
                    open_time_ms=sample.open_time_ms,
                    cone_horizon_sigma=sig,
                    cone_prior_quantiles=cone_q,
                    raw_blended_quantiles=raw_q,
                    distribution=dist,
                    ungated_summary=summary,
                    gated_output=gated,
                )
            )
        return outputs
