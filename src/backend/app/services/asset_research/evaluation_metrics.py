"""Proper scoring rules, ECE calibration, and date-clustered block bootstrap helpers."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Protocol

import numpy as np

PROBABILITY_SUM_ATOL = 1e-6


class _SampleProtocol(Protocol):
    @property
    def prediction_time(self) -> datetime: ...

    @property
    def evaluation_time(self) -> datetime: ...

    @property
    def labels(self) -> tuple[str, ...]: ...

    @property
    def probabilities(self) -> tuple[float, ...]: ...

    @property
    def actual_label(self) -> str: ...

    @property
    def asset_identifier(self) -> str: ...


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def canonical_sha256(payload: object) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def resolve_baseline_vector(
    *,
    samples: Sequence[_SampleProtocol],
    labels: tuple[str, ...],
    baseline_probability: float | None,
    baseline_probabilities: Sequence[float] | Mapping[str, float] | None,
) -> np.ndarray:
    n_classes = len(labels)
    if baseline_probability is not None and baseline_probabilities is not None:
        raise ValueError("EVALUATION_BASELINE_AMBIGUOUS")

    if baseline_probabilities is not None:
        if isinstance(baseline_probabilities, Mapping):
            if set(baseline_probabilities.keys()) != set(labels):
                raise ValueError("EVALUATION_BASELINE_LABELS_MISMATCH")
            vec = np.array([float(baseline_probabilities[label]) for label in labels], dtype=float)
        else:
            if len(baseline_probabilities) != n_classes:
                raise ValueError("EVALUATION_BASELINE_LENGTH_MISMATCH")
            vec = np.array([float(val) for val in baseline_probabilities], dtype=float)
        if (
            not np.all(np.isfinite(vec))
            or np.any(vec < 0.0)
            or np.any(vec > 1.0)
            or abs(float(np.sum(vec)) - 1.0) > PROBABILITY_SUM_ATOL
        ):
            raise ValueError("EVALUATION_BASELINE_PROBABILITY_INVALID")
        return vec

    if baseline_probability is not None:
        if not math.isfinite(baseline_probability) or not (0.0 < baseline_probability < 1.0):
            raise ValueError("EVALUATION_BASELINE_PROBABILITY_INVALID")
        remainder = (1.0 - float(baseline_probability)) / float(n_classes - 1)
        return np.array(
            [float(baseline_probability), *([remainder] * (n_classes - 1))],
            dtype=float,
        )

    counts = np.zeros(n_classes, dtype=float)
    label_to_idx = {label: idx for idx, label in enumerate(labels)}
    for sample in samples:
        counts[label_to_idx[sample.actual_label]] += 1.0
    return counts / float(len(samples))


def sample_brier(sample: _SampleProtocol) -> float:
    one_hot = np.array(
        [1.0 if label == sample.actual_label else 0.0 for label in sample.labels],
        dtype=float,
    )
    probabilities = np.asarray(sample.probabilities, dtype=float)
    return float(np.sum((probabilities - one_hot) ** 2))


def baseline_brier(sample: _SampleProtocol, baseline_vector: np.ndarray) -> float:
    one_hot = np.array(
        [1.0 if label == sample.actual_label else 0.0 for label in sample.labels],
        dtype=float,
    )
    return float(np.sum((baseline_vector - one_hot) ** 2))


def max_overlap_days(samples: Sequence[_SampleProtocol]) -> int:
    max_seconds = max(
        max(
            0.0,
            (as_utc(sample.evaluation_time) - as_utc(sample.prediction_time)).total_seconds(),
        )
        for sample in samples
    )
    return max(1, int(math.ceil(max_seconds / 86400.0)))


def cluster_block_bootstrap_ci_lower(
    *,
    samples: Sequence[_SampleProtocol],
    delta_utilities: np.ndarray,
    block_days: int,
    n_bootstrap: int,
    random_seed: int,
) -> float:
    """Date-clustered moving-block bootstrap 2.5% lower confidence bound."""
    date_to_indices: dict[date, list[int]] = {}
    for index, sample in enumerate(samples):
        eval_date = as_utc(sample.evaluation_time).date()
        date_to_indices.setdefault(eval_date, []).append(index)

    sorted_dates = sorted(date_to_indices.keys())
    n_dates = len(sorted_dates)
    cluster_sums = np.array(
        [float(np.sum(delta_utilities[date_to_indices[day]])) for day in sorted_dates],
        dtype=float,
    )
    cluster_counts = np.array(
        [float(len(date_to_indices[day])) for day in sorted_dates],
        dtype=float,
    )

    if n_dates == 1 or float(np.max(delta_utilities) - np.min(delta_utilities)) == 0.0:
        return float(np.mean(delta_utilities))

    eff_block = min(max(1, block_days), n_dates)
    n_blocks = int(math.ceil(n_dates / float(eff_block)))
    max_start = n_dates - eff_block

    rng = np.random.default_rng(random_seed)
    boot_means = np.empty(n_bootstrap, dtype=float)
    offsets = np.arange(eff_block, dtype=int)
    for b_idx in range(n_bootstrap):
        starts = (
            np.zeros(n_blocks, dtype=int)
            if max_start == 0
            else rng.integers(0, max_start + 1, size=n_blocks)
        )
        drawn_clusters = (starts[:, None] + offsets[None, :]).ravel()[:n_dates]
        total_delta = float(np.sum(cluster_sums[drawn_clusters]))
        total_weight = float(np.sum(cluster_counts[drawn_clusters]))
        boot_means[b_idx] = total_delta / total_weight

    return float(np.quantile(boot_means, 0.025))


def top_label_expected_calibration_error(
    samples: Sequence[_SampleProtocol],
    *,
    n_bins: int = 10,
) -> float:
    """Standard Top-Label ECE: sum_b (|B_b| / N) * |acc(B_b) - conf(B_b)|."""
    bin_conf_sums = np.zeros(n_bins, dtype=float)
    bin_acc_sums = np.zeros(n_bins, dtype=float)
    bin_counts = np.zeros(n_bins, dtype=float)

    for sample in samples:
        probs = sample.probabilities
        best_idx = int(np.argmax(probs))
        confidence = float(probs[best_idx])
        predicted_label = sample.labels[best_idx]
        correct = 1.0 if predicted_label == sample.actual_label else 0.0
        bin_idx = min(n_bins - 1, max(0, int(confidence * n_bins)))
        bin_conf_sums[bin_idx] += confidence
        bin_acc_sums[bin_idx] += correct
        bin_counts[bin_idx] += 1.0

    total = float(len(samples))
    ece = 0.0
    for bin_idx in range(n_bins):
        count = bin_counts[bin_idx]
        if count == 0.0:
            continue
        ece += (count / total) * abs(
            (bin_acc_sums[bin_idx] / count) - (bin_conf_sums[bin_idx] / count)
        )
    return float(ece)


def classwise_expected_calibration_error(
    samples: Sequence[_SampleProtocol],
    *,
    n_bins: int = 10,
) -> float:
    """Multiclass Classwise ECE: (1 / K) sum_k sum_b (|B_{k,b}| / N) |freq_k - p_k|."""
    labels = samples[0].labels
    n_classes = len(labels)
    total = float(len(samples))
    class_eces = 0.0

    for class_idx, label in enumerate(labels):
        bin_prob_sums = np.zeros(n_bins, dtype=float)
        bin_obs_sums = np.zeros(n_bins, dtype=float)
        bin_counts = np.zeros(n_bins, dtype=float)
        for sample in samples:
            prob = float(sample.probabilities[class_idx])
            observed = 1.0 if sample.actual_label == label else 0.0
            bin_idx = min(n_bins - 1, max(0, int(prob * n_bins)))
            bin_prob_sums[bin_idx] += prob
            bin_obs_sums[bin_idx] += observed
            bin_counts[bin_idx] += 1.0
        class_ece = 0.0
        for bin_idx in range(n_bins):
            count = bin_counts[bin_idx]
            if count == 0.0:
                continue
            class_ece += (count / total) * abs(
                (bin_obs_sums[bin_idx] / count) - (bin_prob_sums[bin_idx] / count)
            )
        class_eces += class_ece

    return float(class_eces / float(n_classes))


def max_instrument_share(samples: Sequence[_SampleProtocol]) -> float | None:
    identifiers = [
        sample.asset_identifier.strip() for sample in samples if sample.asset_identifier.strip()
    ]
    if not identifiers:
        return None
    counts: dict[str, int] = {}
    for item in identifiers:
        counts[item] = counts.get(item, 0) + 1
    return float(max(counts.values())) / float(len(samples))
