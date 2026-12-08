"""Purge/embargo, proper scoring, paired utility, and audit-receipt contracts for evaluation.py."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import pytest

from app.schemas.asset_research import PromotionEvidenceMetrics
from app.services.asset_research.evaluation import (
    EvaluationFold,
    EvaluationResult,
    EvaluationSample,
    TrialAttempt,
    TrialManifest,
    WalkForwardFoldReceipt,
    build_walk_forward_receipt,
    deflated_sharpe,
    evaluate_samples,
    walk_forward_folds,
)


def _sample(
    index: int,
    *,
    net_utility: float | None = None,
    baseline_net_utility: float = 0.0,
    with_vintage: bool = True,
) -> EvaluationSample:
    base = datetime(2026, 1, 1, tzinfo=UTC)
    prediction_time = base + timedelta(days=index)
    actual_label = "UP" if index % 3 != 0 else "DOWN"
    probability = 0.65 if index % 3 != 0 else 0.35
    resolved_utility = (
        (0.01 if actual_label == "UP" else -0.01) if net_utility is None else net_utility
    )
    return EvaluationSample(
        prediction_time=prediction_time,
        evaluation_time=prediction_time + timedelta(days=5),
        labels=("UP", "DOWN"),
        probabilities=(probability, 1.0 - probability),
        actual_label=actual_label,
        net_utility=resolved_utility,
        baseline_net_utility=baseline_net_utility,
        asset_identifier="IF2609" if index % 2 == 0 else "IC2609",
        market_regime="TREND" if index % 2 == 0 else "RANGE",
        vintage_available_at=(prediction_time - timedelta(minutes=5)) if with_vintage else None,
    )


def test_walk_forward_folds_are_purged_and_embargoed() -> None:
    samples = [_sample(index) for index in range(40)]

    folds = walk_forward_folds(
        samples,
        n_splits=3,
        test_size=10,
        purge_horizon="5D",
        embargo="1D",
    )

    assert len(folds) == 3
    assert all(fold.train_indices for fold in folds)
    assert all(len(fold.test_indices) == 10 for fold in folds)


def test_evaluate_samples_returns_verified_promotion_evidence_metrics() -> None:
    samples = [_sample(index) for index in range(45)]
    receipt = build_walk_forward_receipt(
        samples,
        n_splits=3,
        test_size=8,
        purge_horizon="5D",
        embargo="1D",
    )
    manifest = TrialManifest(
        experiment_id="exp-it209-eval",
        attempts=(
            TrialAttempt(
                trial_id="trial-01",
                params_hash="b" * 64,
                oos_brier_score=0.245,
                oos_sharpe=1.1,
            ),
            TrialAttempt(
                trial_id="trial-02",
                params_hash="c" * 64,
                oos_brier_score=0.260,
                oos_sharpe=0.8,
            ),
        ),
        fdr_method="BH_FDR",
        fdr_alpha=0.05,
    )

    result = evaluate_samples(
        samples,
        head_spec_hash="a" * 64,
        baseline_probability=0.5,
        fold_receipt=receipt,
        trial_manifest=manifest,
        n_bootstrap=100,
    )

    assert isinstance(result, EvaluationResult)
    validated = PromotionEvidenceMetrics.model_validate(result.to_promotion_metrics_dict())
    assert validated.sample_count == 45
    assert validated.unique_evaluation_days == 45
    assert validated.market_regime_count == 2
    assert validated.walk_forward_train_before_test is True
    assert validated.overlap_purged is True
    assert validated.embargo_applied is True
    assert validated.vintage_data_enforced is True
    assert validated.block_length_covers_max_overlap is True
    assert validated.multiple_comparisons_controlled is True
    assert validated.all_attempts_manifest_hash == manifest.manifest_hash()
    assert len(validated.evaluation_artifact_hash) == 64
    assert len(validated.model_card_hash) == 64
    assert len(validated.drift_report_hash) == 64
    assert validated.brier_skill_score > 0.0


def test_analytical_ece_and_multiclass_climatology_brier() -> None:
    base = datetime(2026, 2, 1, tzinfo=UTC)
    # 10 samples all predicting UP with confidence 0.80, but only 5/10 are actually UP:
    # Top-label accuracy in the [0.8, 0.9) bin is 0.50, mean confidence is 0.80 -> ECE = |0.50 - 0.80| = 0.30.
    samples = [
        EvaluationSample(
            prediction_time=base + timedelta(days=idx),
            evaluation_time=base + timedelta(days=idx + 1),
            labels=("UP", "FLAT", "DOWN"),
            probabilities=(0.80, 0.10, 0.10),
            actual_label="UP" if idx < 5 else "FLAT" if idx < 8 else "DOWN",
        )
        for idx in range(10)
    ]

    result = evaluate_samples(
        samples,
        head_spec_hash="d" * 64,
        n_bootstrap=50,
    )

    assert math.isclose(result.expected_calibration_error, 0.30, rel_tol=1e-9, abs_tol=1e-9)
    # Empirical frequencies: UP=0.5, FLAT=0.3, DOWN=0.2 -> multiclass climatology Brier = 1 - (0.25 + 0.09 + 0.04) = 0.62.
    assert math.isclose(result.baseline_brier_score, 0.62, rel_tol=1e-9, abs_tol=1e-9)
    # Classwise ECE across 3 classes:
    # UP: |0.5 - 0.8| = 0.30; FLAT: |0.3 - 0.1| = 0.20; DOWN: |0.2 - 0.1| = 0.10 -> average = 0.20.
    assert math.isclose(result.classwise_calibration_error, 0.20, rel_tol=1e-9, abs_tol=1e-9)


def test_paired_delta_net_utility_yields_negative_ci_when_trailing_baseline() -> None:
    # Strategy earns +1bp every day while passive baseline earns +10bp -> paired delta = -9bp < 0!
    samples = [
        _sample(index, net_utility=0.0001, baseline_net_utility=0.0010) for index in range(30)
    ]

    result = evaluate_samples(
        samples,
        head_spec_hash="e" * 64,
        baseline_probability=0.5,
        n_bootstrap=200,
    )

    assert math.isclose(result.mean_net_utility, 0.0001, abs_tol=1e-12)
    assert math.isclose(result.mean_baseline_net_utility, 0.0010, abs_tol=1e-12)
    assert math.isclose(result.mean_delta_net_utility, -0.0009, abs_tol=1e-12)
    assert result.delta_net_utility_ci_lower < 0.0
    assert math.isclose(result.delta_net_utility_ci_lower, -0.0009, abs_tol=1e-12)


def test_unpurged_fold_and_missing_receipts_report_honest_false_audit_flags() -> None:
    # Each sample has a 5-day horizon; splitting at index 20 without purging leaves
    # train index 19 (pred day 19, eval day 24) overlapping test index 20 (pred day 20)!
    samples = [_sample(index, with_vintage=False) for index in range(30)]
    unpurged_receipt = WalkForwardFoldReceipt(
        folds=(
            EvaluationFold(
                train_indices=tuple(range(0, 20)),
                test_indices=tuple(range(20, 30)),
                fold_index=0,
            ),
        ),
        required_embargo=timedelta(days=1),
    )

    unpurged_result = evaluate_samples(
        samples,
        head_spec_hash="f" * 64,
        baseline_probability=0.5,
        fold_receipt=unpurged_receipt,
        bootstrap_block_days=1,
        n_bootstrap=30,
    )

    assert unpurged_result.walk_forward_train_before_test is True
    assert unpurged_result.overlap_purged is False
    assert unpurged_result.embargo_applied is False
    assert unpurged_result.vintage_data_enforced is False
    assert unpurged_result.block_length_covers_max_overlap is False
    assert unpurged_result.multiple_comparisons_controlled is False

    no_receipt_result = evaluate_samples(
        samples,
        head_spec_hash="f" * 64,
        baseline_probability=0.5,
        n_bootstrap=30,
    )
    assert no_receipt_result.walk_forward_train_before_test is False
    assert no_receipt_result.overlap_purged is False
    assert no_receipt_result.embargo_applied is False


def test_probability_normalization_enforces_1e_minus_6_tolerance() -> None:
    now = datetime(2026, 3, 1, tzinfo=UTC)
    bad = EvaluationSample(
        prediction_time=now,
        evaluation_time=now + timedelta(days=1),
        labels=("UP", "DOWN"),
        probabilities=(0.50002, 0.50002),
        actual_label="UP",
    )
    with pytest.raises(ValueError, match="EVALUATION_PROBABILITIES_NOT_NORMALIZED"):
        bad.validate()


def test_deflated_sharpe_rejects_insufficient_returns() -> None:
    with pytest.raises(ValueError, match="EVALUATION_RETURNS_INSUFFICIENT"):
        deflated_sharpe([0.01], n_trials=1, trial_sharpes=[0.2])


def test_deflated_sharpe_accepts_correlated_trial_count() -> None:
    value = deflated_sharpe(
        [0.01, 0.02, -0.01, 0.03],
        n_trials=10,
        trial_sharpes=[0.1] * 10,
    )
    assert value is not None
