"""Reusable model evaluation contracts for asset-research promotion gates.

The implementation delegates temporal split construction to ``purgedcv`` and
numeric scoring/bootstrap helpers to ``evaluation_metrics`` so every module
stays compact (<= 600 lines) while producing machine-verified audit receipts
compatible with ``PromotionEvidenceMetrics``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from purgedcv import WalkForwardSplit

from app.services.asset_research.evaluation_metrics import (
    PROBABILITY_SUM_ATOL,
    as_utc,
    baseline_brier,
    canonical_sha256,
    classwise_expected_calibration_error,
    cluster_block_bootstrap_ci_lower,
    max_instrument_share,
    max_overlap_days,
    resolve_baseline_vector,
    sample_brier,
    top_label_expected_calibration_error,
)
from app.services.research.statistics import calculate_deflated_sharpe


@dataclass(frozen=True, slots=True)
class EvaluationSample:
    """One immutable point-in-time row used to challenge a prediction head."""

    prediction_time: datetime
    evaluation_time: datetime
    labels: tuple[str, ...]
    probabilities: tuple[float, ...]
    actual_label: str
    net_utility: float = 0.0
    baseline_net_utility: float = 0.0
    asset_identifier: str = ""
    market_regime: str = "UNKNOWN"
    vintage_available_at: datetime | None = None

    def validate(self) -> None:
        if len(self.labels) < 2 or len(set(self.labels)) != len(self.labels):
            raise ValueError("EVALUATION_LABELS_INVALID")
        if len(self.labels) != len(self.probabilities):
            raise ValueError("EVALUATION_LABEL_PROBABILITY_MISMATCH")
        if self.actual_label not in self.labels:
            raise ValueError("EVALUATION_ACTUAL_LABEL_UNKNOWN")
        if as_utc(self.evaluation_time) < as_utc(self.prediction_time):
            raise ValueError("EVALUATION_HORIZON_NEGATIVE")
        if not (math.isfinite(self.net_utility) and math.isfinite(self.baseline_net_utility)):
            raise ValueError("EVALUATION_UTILITY_NON_FINITE")
        for prob in self.probabilities:
            if (
                not math.isfinite(prob)
                or prob < -PROBABILITY_SUM_ATOL
                or prob > 1.0 + PROBABILITY_SUM_ATOL
            ):
                raise ValueError("EVALUATION_PROBABILITY_OUT_OF_RANGE")
        total = float(sum(self.probabilities))
        if abs(total - 1.0) > PROBABILITY_SUM_ATOL:
            raise ValueError("EVALUATION_PROBABILITIES_NOT_NORMALIZED")


@dataclass(frozen=True, slots=True)
class EvaluationFold:
    """A temporal train/test split over the sorted evaluation sample sequence."""

    train_indices: tuple[int, ...]
    test_indices: tuple[int, ...]
    fold_index: int


@dataclass(frozen=True, slots=True)
class WalkForwardFoldReceipt:
    """Auditable receipt capturing constructed folds and required embargo."""

    folds: tuple[EvaluationFold, ...]
    required_embargo: timedelta = timedelta(0)


@dataclass(frozen=True, slots=True)
class TrialAttempt:
    """One recorded modeling attempt in a pre-registered experiment family."""

    trial_id: str
    params_hash: str
    oos_brier_score: float
    oos_sharpe: float | None = None


@dataclass(frozen=True, slots=True)
class TrialManifest:
    """Complete ledger of all evaluated trials for multiple-testing control."""

    experiment_id: str
    attempts: tuple[TrialAttempt, ...]
    fdr_method: str | None = None
    fdr_alpha: float | None = None

    def validate(self) -> None:
        if not self.experiment_id.strip():
            raise ValueError("EVALUATION_TRIAL_EXPERIMENT_ID_EMPTY")
        if not self.attempts:
            raise ValueError("EVALUATION_TRIAL_MANIFEST_EMPTY")
        trial_ids = [attempt.trial_id.strip() for attempt in self.attempts]
        if any(not item for item in trial_ids) or len(trial_ids) != len(set(trial_ids)):
            raise ValueError("EVALUATION_TRIAL_IDS_INVALID")
        for attempt in self.attempts:
            if len(attempt.params_hash) != 64 or not math.isfinite(attempt.oos_brier_score):
                raise ValueError("EVALUATION_TRIAL_ATTEMPT_INVALID")

    def manifest_hash(self) -> str:
        self.validate()
        return canonical_sha256(
            {
                "experiment_id": self.experiment_id.strip(),
                "fdr_method": self.fdr_method,
                "fdr_alpha": self.fdr_alpha,
                "attempts": [
                    {
                        "trial_id": item.trial_id.strip(),
                        "params_hash": item.params_hash,
                        "oos_brier_score": round(float(item.oos_brier_score), 12),
                        "oos_sharpe": (
                            round(float(item.oos_sharpe), 12)
                            if item.oos_sharpe is not None and math.isfinite(item.oos_sharpe)
                            else None
                        ),
                    }
                    for item in self.attempts
                ],
            }
        )

    def controls_multiple_comparisons(self) -> bool:
        self.validate()
        if len(self.attempts) == 1:
            return True
        allowed_methods = {"BH_FDR", "BY_FDR", "BONFERRONI", "DSR_SPA", "HOLM"}
        return (
            self.fdr_method in allowed_methods
            and self.fdr_alpha is not None
            and 0.0 < self.fdr_alpha <= 0.10
        )


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    """Machine-readable result satisfying ``PromotionEvidenceMetrics``."""

    head_spec_hash: str
    sample_count: int
    unique_evaluation_days: int
    market_regime_count: int
    walk_forward_train_before_test: bool
    overlap_purged: bool
    embargo_applied: bool
    vintage_data_enforced: bool
    block_length_covers_max_overlap: bool
    brier_score: float
    baseline_brier_score: float
    brier_skill_score: float
    expected_calibration_error: float
    classwise_calibration_error: float
    reliability_reviewed: bool
    mean_net_utility: float
    mean_baseline_net_utility: float
    mean_delta_net_utility: float
    delta_net_utility_ci_lower: float
    tail_risk_approved: bool
    maximum_drawdown_approved: bool
    coverage_approved: bool
    data_failure_rate_approved: bool
    multiple_comparisons_controlled: bool
    forward_shadow_days: int
    all_attempts_manifest_hash: str
    evaluation_artifact_hash: str
    model_card_hash: str
    drift_report_hash: str
    max_instrument_share: float | None
    cross_instrument_extrapolation_reviewed: bool | None
    futures_contract_month_count: int | None
    option_expiry_count: int | None
    option_strike_count: int | None

    def to_promotion_metrics_dict(self) -> dict[str, object]:
        return asdict(self)


def build_walk_forward_receipt(
    samples: Sequence[EvaluationSample],
    *,
    n_splits: int = 3,
    test_size: int = 10,
    purge_horizon: str = "0D",
    embargo: str = "0D",
) -> WalkForwardFoldReceipt:
    """Construct purged/embargoed walk-forward folds and wrap an audit receipt."""
    folds = walk_forward_folds(
        samples,
        n_splits=n_splits,
        test_size=test_size,
        purge_horizon=purge_horizon,
        embargo=embargo,
    )
    embargo_td = pd.Timedelta(embargo).to_pytimedelta()
    return WalkForwardFoldReceipt(folds=tuple(folds), required_embargo=embargo_td)


def walk_forward_folds(
    samples: Sequence[EvaluationSample],
    *,
    n_splits: int = 3,
    test_size: int = 10,
    purge_horizon: str = "0D",
    embargo: str = "0D",
) -> list[EvaluationFold]:
    """Build expanding walk-forward folds with purgedcv leakage controls."""
    for sample in samples:
        sample.validate()
    ordered = sorted(
        samples,
        key=lambda item: (as_utc(item.prediction_time), as_utc(item.evaluation_time)),
    )
    prediction_times = pd.Series(
        pd.to_datetime([as_utc(item.prediction_time) for item in ordered], utc=True)
    )
    evaluation_times = pd.Series(
        pd.to_datetime([as_utc(item.evaluation_time) for item in ordered], utc=True)
    )
    splitter = WalkForwardSplit(
        n_splits=n_splits,
        test_size=test_size,
        window="expanding",
        prediction_times=prediction_times,
        evaluation_times=evaluation_times,
        purge_horizon=purge_horizon,
        embargo=embargo,
    )
    return [
        EvaluationFold(
            train_indices=tuple(int(index) for index in train_index),
            test_indices=tuple(int(index) for index in test_index),
            fold_index=fold_index,
        )
        for fold_index, (train_index, test_index) in enumerate(
            splitter.split(np.zeros(len(ordered)))
        )
    ]


def verify_walk_forward_receipt(
    samples: Sequence[EvaluationSample],
    receipt: WalkForwardFoldReceipt | None,
) -> tuple[bool, bool, bool]:
    """Independently verify temporal ordering, label overlap purge, and embargo."""
    if receipt is None or not receipt.folds:
        return False, False, False

    ordered = sorted(
        samples,
        key=lambda item: (as_utc(item.prediction_time), as_utc(item.evaluation_time)),
    )
    n_samples = len(ordered)
    train_before_test = True
    overlap_purged = True
    embargo_required = max(receipt.required_embargo, timedelta(0))
    embargo_applied = embargo_required > timedelta(0)

    for fold in receipt.folds:
        if not fold.train_indices or not fold.test_indices:
            return False, False, False
        if any(idx < 0 or idx >= n_samples for idx in (*fold.train_indices, *fold.test_indices)):
            return False, False, False
        if set(fold.train_indices) & set(fold.test_indices):
            return False, False, False

        max_train_pred = max(as_utc(ordered[idx].prediction_time) for idx in fold.train_indices)
        max_train_eval = max(as_utc(ordered[idx].evaluation_time) for idx in fold.train_indices)
        min_test_pred = min(as_utc(ordered[idx].prediction_time) for idx in fold.test_indices)

        if max_train_pred >= min_test_pred:
            train_before_test = False
        if max_train_eval > min_test_pred:
            overlap_purged = False
        if embargo_required > timedelta(0):
            if (min_test_pred - max_train_eval) < timedelta(0) or (
                min_test_pred - max_train_pred
            ) < embargo_required:
                embargo_applied = False

    return train_before_test, overlap_purged, embargo_applied


def evaluate_samples(
    samples: Sequence[EvaluationSample],
    *,
    head_spec_hash: str,
    baseline_probability: float | None = None,
    baseline_probabilities: Sequence[float] | Mapping[str, float] | None = None,
    fold_receipt: WalkForwardFoldReceipt | None = None,
    trial_manifest: TrialManifest | None = None,
    bootstrap_block_days: int | None = None,
    n_bootstrap: int = 1_000,
    random_seed: int = 42,
    n_bins: int = 10,
    multiple_comparisons_controlled: bool | None = None,
    model_card_hash: str | None = None,
    drift_report_hash: str | None = None,
) -> EvaluationResult:
    """Compute promotion-grade metrics and machine-verified audit flags."""
    if not samples:
        raise ValueError("EVALUATION_SAMPLES_EMPTY")
    if n_bootstrap < 1:
        raise ValueError("EVALUATION_BOOTSTRAP_COUNT_INVALID")
    if n_bins < 2:
        raise ValueError("EVALUATION_BIN_COUNT_INVALID")

    canonical_labels = samples[0].labels
    for sample in samples:
        sample.validate()
        if sample.labels != canonical_labels:
            raise ValueError("EVALUATION_LABELS_INCONSISTENT")

    baseline_vector = resolve_baseline_vector(
        samples=samples,
        labels=canonical_labels,
        baseline_probability=baseline_probability,
        baseline_probabilities=baseline_probabilities,
    )
    brier_score = float(np.mean([sample_brier(sample) for sample in samples]))
    baseline_brier_score = float(
        np.mean([baseline_brier(sample, baseline_vector) for sample in samples])
    )
    if baseline_brier_score <= 0.0:
        raise ValueError("EVALUATION_BASELINE_BRIER_NON_POSITIVE")
    brier_skill_score = 1.0 - (brier_score / baseline_brier_score)

    strategy_utilities = np.array([sample.net_utility for sample in samples], dtype=float)
    baseline_utilities = np.array([sample.baseline_net_utility for sample in samples], dtype=float)
    delta_utilities = strategy_utilities - baseline_utilities
    mean_net_utility = float(np.mean(strategy_utilities))
    mean_baseline_net_utility = float(np.mean(baseline_utilities))
    mean_delta_net_utility = float(np.mean(delta_utilities))

    overlap_days = max_overlap_days(samples)
    effective_block_days = (
        overlap_days if bootstrap_block_days is None else int(bootstrap_block_days)
    )
    if effective_block_days < 1:
        raise ValueError("EVALUATION_BOOTSTRAP_BLOCK_DAYS_INVALID")
    block_length_covers_max_overlap = effective_block_days >= overlap_days

    lower_bound = cluster_block_bootstrap_ci_lower(
        samples=samples,
        delta_utilities=delta_utilities,
        block_days=effective_block_days,
        n_bootstrap=n_bootstrap,
        random_seed=random_seed,
    )
    top_ece = top_label_expected_calibration_error(samples, n_bins=n_bins)
    classwise_ece = classwise_expected_calibration_error(samples, n_bins=n_bins)

    train_before_test, overlap_purged, embargo_applied = verify_walk_forward_receipt(
        samples, fold_receipt
    )
    vintage_data_enforced = all(
        sample.vintage_available_at is not None
        and as_utc(sample.vintage_available_at) <= as_utc(sample.prediction_time)
        for sample in samples
    )

    if trial_manifest is not None:
        manifest_hash = trial_manifest.manifest_hash()
        mc_controlled = (
            trial_manifest.controls_multiple_comparisons()
            if multiple_comparisons_controlled is None
            else bool(
                multiple_comparisons_controlled and trial_manifest.controls_multiple_comparisons()
            )
        )
    else:
        manifest_hash = canonical_sha256(
            {
                "unregistered_single_evaluation": True,
                "head_spec_hash": head_spec_hash,
                "sample_count": len(samples),
                "first_prediction_time": min(
                    as_utc(sample.prediction_time) for sample in samples
                ).isoformat(),
                "last_evaluation_time": max(
                    as_utc(sample.evaluation_time) for sample in samples
                ).isoformat(),
            }
        )
        mc_controlled = False

    unique_days = len({as_utc(sample.evaluation_time).date() for sample in samples})
    regime_count = len({sample.market_regime for sample in samples})
    evaluation_artifact_hash = canonical_sha256(
        {
            "head_spec_hash": head_spec_hash,
            "sample_count": len(samples),
            "unique_evaluation_days": unique_days,
            "market_regime_count": regime_count,
            "walk_forward_train_before_test": train_before_test,
            "overlap_purged": overlap_purged,
            "embargo_applied": embargo_applied,
            "vintage_data_enforced": vintage_data_enforced,
            "block_length_covers_max_overlap": block_length_covers_max_overlap,
            "brier_score": round(brier_score, 12),
            "baseline_brier_score": round(baseline_brier_score, 12),
            "brier_skill_score": round(brier_skill_score, 12),
            "expected_calibration_error": round(top_ece, 12),
            "classwise_calibration_error": round(classwise_ece, 12),
            "mean_net_utility": round(mean_net_utility, 12),
            "mean_delta_net_utility": round(mean_delta_net_utility, 12),
            "delta_net_utility_ci_lower": round(lower_bound, 12),
            "all_attempts_manifest_hash": manifest_hash,
        }
    )
    resolved_model_card_hash = model_card_hash or canonical_sha256(
        {
            "kind": "model_card_unreviewed_projection",
            "head_spec_hash": head_spec_hash,
            "evaluation_artifact_hash": evaluation_artifact_hash,
            "sample_count": len(samples),
        }
    )
    resolved_drift_report_hash = drift_report_hash or canonical_sha256(
        {
            "kind": "drift_report_snapshot",
            "head_spec_hash": head_spec_hash,
            "unique_evaluation_days": unique_days,
            "market_regime_count": regime_count,
            "expected_calibration_error": round(top_ece, 12),
        }
    )

    return EvaluationResult(
        head_spec_hash=head_spec_hash,
        sample_count=len(samples),
        unique_evaluation_days=unique_days,
        market_regime_count=regime_count,
        walk_forward_train_before_test=train_before_test,
        overlap_purged=overlap_purged,
        embargo_applied=embargo_applied,
        vintage_data_enforced=vintage_data_enforced,
        block_length_covers_max_overlap=block_length_covers_max_overlap,
        brier_score=brier_score,
        baseline_brier_score=baseline_brier_score,
        brier_skill_score=brier_skill_score,
        expected_calibration_error=top_ece,
        classwise_calibration_error=classwise_ece,
        reliability_reviewed=False,
        mean_net_utility=mean_net_utility,
        mean_baseline_net_utility=mean_baseline_net_utility,
        mean_delta_net_utility=mean_delta_net_utility,
        delta_net_utility_ci_lower=lower_bound,
        tail_risk_approved=False,
        maximum_drawdown_approved=False,
        coverage_approved=False,
        data_failure_rate_approved=False,
        multiple_comparisons_controlled=mc_controlled,
        forward_shadow_days=0,
        all_attempts_manifest_hash=manifest_hash,
        evaluation_artifact_hash=evaluation_artifact_hash,
        model_card_hash=resolved_model_card_hash,
        drift_report_hash=resolved_drift_report_hash,
        max_instrument_share=max_instrument_share(samples),
        cross_instrument_extrapolation_reviewed=None,
        futures_contract_month_count=None,
        option_expiry_count=None,
        option_strike_count=None,
    )


def deflated_sharpe(
    returns: Sequence[float],
    *,
    n_trials: int,
    trial_sharpes: Sequence[float] | None = None,
    bars_per_year: int = 252,
) -> float:
    """Return DSR from the recorded Sharpe values of all market trials."""
    if n_trials < 1:
        raise ValueError("EVALUATION_TRIAL_COUNT_INVALID")
    if not trial_sharpes:
        raise ValueError("EVALUATION_TRIAL_SHARPES_REQUIRED")
    if len(trial_sharpes) != n_trials:
        raise ValueError("EVALUATION_TRIAL_SHARPES_INCOMPLETE")
    return calculate_deflated_sharpe(
        returns,
        trial_sharpes=trial_sharpes,
        bars_per_year=bars_per_year,
    )
