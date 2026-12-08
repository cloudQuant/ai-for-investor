"""Pre-frozen experiment `TrialLedger`, BH-FDR multiple-testing control, and dual-baseline tests (`IT209-22`).

Implements PLAN.md §4.3 & WP10:
1. Records every evaluated `(coin, horizon, model_variant)` trial into an immutable
   `TrialManifest` (`evaluation.py`) with SHA-256 content hash.
2. Applies Benjamini-Hochberg False Discovery Rate (`benjamini_hochberg_fdr`)
   across the pre-frozen hypothesis family (`family_id`, `alpha=0.05`).
3. Challenges each candidate head simultaneously against **both** frozen baselines:
   - Empirical Climatology class-frequency baseline, and
   - Scale-matched Zero-Drift Volatility Random-Walk (`VolatilityRW`) baseline.
   Only heads whose paired block-bootstrap 95% lower Brier Skill Score beats BOTH
   baselines (`bss_dual_ci95_lower > 0`) AND whose BH-FDR adjusted `q_value <= alpha`
   pass the OOF skill challenge.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.services.asset_research.evaluation import TrialAttempt, TrialManifest


@dataclass(frozen=True, slots=True)
class HypothesisPValueRecord:
    """One pre-registered hypothesis test entry in a frozen BH-FDR family."""

    hypothesis_id: str
    raw_p_value: float
    effect_size_bss: float
    bss_ci95_lower: float


@dataclass(frozen=True, slots=True)
class BhFdrDecision:
    """Benjamini-Hochberg FDR adjusted result for one hypothesis."""

    hypothesis_id: str
    raw_p_value: float
    q_value: float
    rejected_null: bool
    effect_size_bss: float
    bss_ci95_lower: float


def benjamini_hochberg_fdr(
    records: Sequence[HypothesisPValueRecord],
    *,
    alpha: float = 0.05,
) -> dict[str, BhFdrDecision]:
    """Apply step-up Benjamini-Hochberg FDR adjustment across a pre-frozen family."""
    if not (0.0 < alpha < 1.0):
        raise ValueError("BH_FDR_ALPHA_OUT_OF_RANGE")
    if not records:
        return {}

    m = len(records)
    # Sort ascending by raw p-value, tie-breaking deterministically by hypothesis_id
    ordered = sorted(
        records,
        key=lambda r: (min(max(float(r.raw_p_value), 0.0), 1.0), r.hypothesis_id),
    )
    raw_q = [0.0] * m
    for idx, rec in enumerate(ordered):
        rank = idx + 1
        p_clamped = min(max(float(rec.raw_p_value), 0.0), 1.0)
        raw_q[idx] = min(1.0, p_clamped * float(m) / float(rank))

    # Enforce step-up monotonicity from largest rank down to 1
    adj_q = [0.0] * m
    running_min = 1.0
    for idx in range(m - 1, -1, -1):
        running_min = min(running_min, raw_q[idx])
        adj_q[idx] = running_min

    out: dict[str, BhFdrDecision] = {}
    for rec, q_val in zip(ordered, adj_q, strict=True):
        passes = (
            q_val <= alpha
            and math.isfinite(rec.bss_ci95_lower)
            and rec.bss_ci95_lower > 0.0
            and rec.effect_size_bss > 0.0
        )
        out[rec.hypothesis_id] = BhFdrDecision(
            hypothesis_id=rec.hypothesis_id,
            raw_p_value=min(max(float(rec.raw_p_value), 0.0), 1.0),
            q_value=float(q_val),
            rejected_null=passes,
            effect_size_bss=float(rec.effect_size_bss),
            bss_ci95_lower=float(rec.bss_ci95_lower),
        )
    return out


@dataclass(frozen=True, slots=True)
class DualBaselinePairedStats:
    """Paired OOF Brier challenge against Climatology AND Volatility Random-Walk."""

    model_mean_brier: float
    climatology_mean_brier: float
    vol_rw_mean_brier: float
    bss_vs_climatology: float
    bss_vs_vol_rw: float
    dual_bss_min: float
    bss_vs_climatology_ci95_lower: float
    bss_vs_vol_rw_ci95_lower: float
    dual_bss_ci95_lower: float
    one_sided_p_value: float


def evaluate_paired_dual_baseline_brier(
    *,
    model_brier_losses: Sequence[float],
    climatology_brier_losses: Sequence[float],
    vol_rw_brier_losses: Sequence[float],
    block_length: int = 3,
    n_bootstrap: int = 400,
    seed: int = 20922,
) -> DualBaselinePairedStats:
    """Compute paired block-bootstrap BSS CI95 and one-sided p-value against dual baselines."""
    m_vec = np.asarray(model_brier_losses, dtype=np.float64)
    c_vec = np.asarray(climatology_brier_losses, dtype=np.float64)
    v_vec = np.asarray(vol_rw_brier_losses, dtype=np.float64)
    n = m_vec.size
    if n == 0 or c_vec.size != n or v_vec.size != n:
        raise ValueError("DUAL_BASELINE_SAMPLE_LENGTH_MISMATCH")

    m_mean = float(np.mean(m_vec))
    c_mean = float(np.mean(c_vec))
    v_mean = float(np.mean(v_vec))

    def _bss(loss_m: float, loss_b: float) -> float:
        if loss_b <= 1e-12:
            return 0.0
        return 1.0 - (loss_m / loss_b)

    bss_c = _bss(m_mean, c_mean)
    bss_v = _bss(m_mean, v_mean)

    if n < 4 or c_mean <= 1e-12 or v_mean <= 1e-12:
        return DualBaselinePairedStats(
            model_mean_brier=m_mean,
            climatology_mean_brier=c_mean,
            vol_rw_mean_brier=v_mean,
            bss_vs_climatology=bss_c,
            bss_vs_vol_rw=bss_v,
            dual_bss_min=min(bss_c, bss_v),
            bss_vs_climatology_ci95_lower=-1.0,
            bss_vs_vol_rw_ci95_lower=-1.0,
            dual_bss_ci95_lower=-1.0,
            one_sided_p_value=1.0,
        )

    blk = max(1, min(int(block_length), n))
    n_blocks = int(math.ceil(n / float(blk)))
    rng = np.random.default_rng(seed)

    boot_bss_c = np.empty(n_bootstrap, dtype=np.float64)
    boot_bss_v = np.empty(n_bootstrap, dtype=np.float64)
    non_positive_count = 0

    max_start = max(1, n - blk + 1)
    starts_mat = rng.integers(0, max_start, size=(n_bootstrap, n_blocks))
    offsets = np.arange(blk)

    for b_idx in range(n_bootstrap):
        idx = (starts_mat[b_idx][:, None] + offsets[None, :]).ravel()[:n]
        bm = float(np.mean(m_vec[idx]))
        bc = float(np.mean(c_vec[idx]))
        bv = float(np.mean(v_vec[idx]))
        sc = _bss(bm, bc)
        sv = _bss(bm, bv)
        boot_bss_c[b_idx] = sc
        boot_bss_v[b_idx] = sv
        if min(sc, sv) <= 0.0:
            non_positive_count += 1

    # One-sided 95% lower confidence bound = 5th percentile of paired bootstrap BSS
    ci_c = float(np.quantile(boot_bss_c, 0.05))
    ci_v = float(np.quantile(boot_bss_v, 0.05))
    dual_ci = min(ci_c, ci_v)
    # Plus-one finite-sample smoothed bootstrap p-value for H0: min(BSS_clim, BSS_vol_rw) <= 0
    p_one_sided = float(non_positive_count + 1) / float(n_bootstrap + 1)

    return DualBaselinePairedStats(
        model_mean_brier=m_mean,
        climatology_mean_brier=c_mean,
        vol_rw_mean_brier=v_mean,
        bss_vs_climatology=bss_c,
        bss_vs_vol_rw=bss_v,
        dual_bss_min=min(bss_c, bss_v),
        bss_vs_climatology_ci95_lower=ci_c,
        bss_vs_vol_rw_ci95_lower=ci_v,
        dual_bss_ci95_lower=dual_ci,
        one_sided_p_value=p_one_sided,
    )


class TrialLedger:
    """Append-only pre-registered experiment trial ledger producing `TrialManifest` + SHA-256."""

    def __init__(
        self,
        *,
        experiment_id: str,
        fdr_method: str = "BH-FDR",
        fdr_alpha: float = 0.05,
    ) -> None:
        if not experiment_id.strip():
            raise ValueError("TRIAL_LEDGER_EXPERIMENT_ID_EMPTY")
        self.experiment_id = experiment_id.strip()
        self.fdr_method = fdr_method
        self.fdr_alpha = float(fdr_alpha)
        self._attempts: list[TrialAttempt] = []
        self._metadata_by_trial: dict[str, dict[str, Any]] = {}

    def register_trial(
        self,
        *,
        trial_id: str,
        params: Mapping[str, Any],
        oos_brier_score: float,
        oos_sharpe: float | None = None,
        extra_metadata: Mapping[str, Any] | None = None,
    ) -> TrialAttempt:
        tid = trial_id.strip()
        if not tid or tid in self._metadata_by_trial:
            raise ValueError(f"Duplicate or empty trial_id in TrialLedger: {trial_id!r}")
        params_json = json.dumps(dict(params), sort_keys=True, separators=(",", ":"))
        params_hash = hashlib.sha256(params_json.encode("utf-8")).hexdigest()
        attempt = TrialAttempt(
            trial_id=tid,
            params_hash=params_hash,
            oos_brier_score=float(oos_brier_score),
            oos_sharpe=float(oos_sharpe) if oos_sharpe is not None else None,
        )
        self._attempts.append(attempt)
        self._metadata_by_trial[tid] = {
            "params": dict(params),
            "params_hash": params_hash,
            **(dict(extra_metadata) if extra_metadata else {}),
        }
        return attempt

    def build_manifest(self) -> TrialManifest:
        manifest = TrialManifest(
            experiment_id=self.experiment_id,
            attempts=tuple(self._attempts),
            fdr_method=self.fdr_method,
            fdr_alpha=self.fdr_alpha,
        )
        manifest.validate()
        return manifest

    def manifest_sha256(self) -> str:
        manifest = self.build_manifest()
        payload = {
            "experiment_id": manifest.experiment_id,
            "fdr_method": manifest.fdr_method,
            "fdr_alpha": manifest.fdr_alpha,
            "attempts": [
                {
                    "trial_id": a.trial_id,
                    "params_hash": a.params_hash,
                    "oos_brier_score": round(a.oos_brier_score, 10),
                    "oos_sharpe": round(a.oos_sharpe, 10) if a.oos_sharpe is not None else None,
                }
                for a in manifest.attempts
            ],
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_payload(self) -> dict[str, Any]:
        manifest = self.build_manifest()
        return {
            "schema": "trial-manifest-v1",
            "experiment_id": manifest.experiment_id,
            "fdr_method": manifest.fdr_method,
            "fdr_alpha": manifest.fdr_alpha,
            "manifest_sha256": self.manifest_sha256(),
            "trial_count": len(manifest.attempts),
            "attempts": [
                {
                    "trial_id": a.trial_id,
                    "params_hash": a.params_hash,
                    "oos_brier_score": a.oos_brier_score,
                    "oos_sharpe": a.oos_sharpe,
                    "metadata": self._metadata_by_trial.get(a.trial_id, {}),
                }
                for a in manifest.attempts
            ],
        }
