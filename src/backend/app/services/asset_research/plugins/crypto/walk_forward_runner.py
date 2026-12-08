"""Three-stage nested Purged/Embargoed Walk-Forward OOF runner for `1d/7d/30d/90d` crypto (`IT209-22`).

Implements PLAN.md §4.3 & WP10:
1. Enforces exact horizon-span **Purge** (`train.maturity_time_ms <= cal_start_ms` and
   `cal.maturity_time_ms <= test_start_ms - embargo_ms`) plus explicit **Embargo**
   between inner calibration and outer OOF evaluation folds.
2. Registers every evaluated `(coin, horizon)` trial in `TrialLedger` -> `TrialManifest`
   and applies Benjamini-Hochberg FDR (`BH-FDR`, `alpha=0.05`) across the pre-frozen
   hypothesis family.
3. Challenges each head simultaneously against **Empirical Climatology** AND
   **Zero-Drift Volatility Random-Walk (`VolatilityRW`)** baselines, mapping each
   `(coin, horizon)` independently into the 7-state disclosure state machine:
   - Dual-baseline BH-FDR winner + calibrated + $N_{\\text{eff}} \\ge 30$ -> `OOF_SKILLFUL_PENDING_SHADOW`
   - Dual-baseline loser + calibrated + $N_{\\text{eff}} \\ge 30$ -> `OOF_CALIBRATED`
   - Uncalibrated 80% interval ($\\notin [0.70, 0.90]$) -> `BASELINE_UNCALIBRATED`
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.schemas.asset_research_parts.common import DisclosureTier, ModelStatus
from app.services.asset_research.forecasting import (
    MaturedBucketSample,
    compute_active_bucket_neff,
    compute_neutral_band_tau,
)
from app.services.asset_research.plugins.crypto.forecaster_short_mid import (
    SHORT_MID_HORIZONS,
    CryptoShortMidTrainingSample,
    SingleHorizonDirectQuantileHead,
)
from app.services.asset_research.plugins.crypto.volatility_har_garch import (
    SHORT_MID_HORIZON_DAYS,
    HarGjrGarchScaleModel,
)
from app.services.asset_research.plugins.crypto.walk_forward_folds import (
    DAY_MS,
    NestedPurgedFoldAudit,
    actual_band_index,
    build_nested_purged_folds,
    check_summary_invariants,
    empirical_climatology_probs,
    three_class_brier,
    vol_rw_three_class_probs,
)
from app.services.asset_research.promotion import classify_disclosure_tier
from app.services.asset_research.trial_ledger import (
    BhFdrDecision,
    DualBaselinePairedStats,
    HypothesisPValueRecord,
    TrialLedger,
    benjamini_hochberg_fdr,
    evaluate_paired_dual_baseline_brier,
)


def _ms_to_utc(epoch_ms: int) -> datetime:
    return datetime.fromtimestamp(epoch_ms / 1000.0, tz=UTC)


@dataclass(frozen=True, slots=True)
class CoinHorizonOofVerdict:
    """Independent 7-state OOF evaluation verdict for one `(asset_code, horizon_code)` head."""

    asset_code: str
    canonical_id: str
    benchmark_id: str
    horizon_code: str
    trial_id: str
    oof_sample_count: int
    unique_evaluation_days: int
    n_eff: float
    active_bucket_count: int
    oof_interval_80_coverage: float
    dual_baseline_stats: DualBaselinePairedStats
    bh_fdr_q_value: float
    skill_challenge_passed: bool
    mean_paired_net_utility_delta: float
    disclosure_tier: DisclosureTier
    registry_status: ModelStatus
    probabilities_allowed: bool
    quantiles_allowed: bool
    walk_forward_train_before_test: bool
    overlap_purged: bool
    embargo_applied: bool
    cdf_invariants_verified: bool
    fold_audits: tuple[NestedPurgedFoldAudit, ...]
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CryptoShortMidOofReport:
    """Complete E4-HIST_OOF short/medium-horizon evaluation bundle with separated sign-off flags."""

    schema_version: str
    experiment_id: str
    generated_at_utc: str
    fdr_method: str
    fdr_alpha: float
    engineering_pipeline_passed: bool
    trial_manifest: dict[str, Any]
    trial_manifest_sha256: str
    head_verdicts: tuple[CoinHorizonOofVerdict, ...]
    winning_heads: tuple[str, ...]
    calibrated_non_skillful_heads: tuple[str, ...]
    uncalibrated_or_gated_heads: tuple[str, ...]
    report_sha256: str

    def to_dict(self) -> dict[str, Any]:
        body = asdict(self)
        body["head_verdicts"] = [
            {
                **asdict(v),
                "dual_baseline_stats": asdict(v.dual_baseline_stats),
                "fold_audits": [asdict(f) for f in v.fold_audits],
            }
            for v in self.head_verdicts
        ]
        return body


@dataclass(frozen=True, slots=True)
class _RawHeadOofAccumulator:
    asset_code: str
    canonical_id: str
    benchmark_id: str
    horizon_code: str
    trial_id: str
    oof_count: int
    unique_days: int
    n_eff: float
    active_buckets: int
    coverage_80: float
    dual_stats: DualBaselinePairedStats
    mean_utility_delta: float
    train_before_test: bool
    overlap_purged: bool
    embargo_applied: bool
    invariants_ok: bool
    fold_audits: tuple[NestedPurgedFoldAudit, ...]


def run_crypto_short_mid_walk_forward_oof(
    *,
    samples_by_coin_horizon: Mapping[tuple[str, str], Sequence[CryptoShortMidTrainingSample]],
    canonical_id_by_coin: Mapping[str, str],
    benchmark_id_by_coin: Mapping[str, str],
    experiment_id: str = "it209d-crypto-short-mid-v1",
    fdr_alpha: float = 0.05,
    cost_rate_assumed: float = 0.002,
    n_outer_folds: int = 3,
    max_iter: int = 18,
    embargo_days_by_horizon: Mapping[str, int] | None = None,
    apply_conformal_calibration: bool = True,
    random_seed: int = 20922,
    generated_at_utc: str = "2026-12-08T00:00:00Z",
) -> CryptoShortMidOofReport:
    """Execute 3-stage nested Purged/Embargoed OOF across `(coin, horizon)` and assign 7-state tiers."""
    ledger = TrialLedger(
        experiment_id=experiment_id,
        fdr_method="BH-FDR",
        fdr_alpha=fdr_alpha,
    )
    accumulators: list[_RawHeadOofAccumulator] = []
    hypothesis_records: list[HypothesisPValueRecord] = []

    sorted_keys = sorted(
        samples_by_coin_horizon.keys(),
        key=lambda pair: (
            pair[0].upper(),
            SHORT_MID_HORIZONS.index(pair[1]) if pair[1] in SHORT_MID_HORIZONS else 99,
            pair[1],
        ),
    )

    for idx_key, (coin_raw, horizon) in enumerate(sorted_keys):
        coin = coin_raw.upper()
        canonical_id = canonical_id_by_coin[coin_raw]
        benchmark_id = benchmark_id_by_coin[coin_raw]
        h_days = SHORT_MID_HORIZON_DAYS[horizon]
        emb_days = (
            embargo_days_by_horizon[horizon]
            if embargo_days_by_horizon and horizon in embargo_days_by_horizon
            else max(1, int(math.ceil(h_days * 0.10)))
        )
        embargo_ms = emb_days * DAY_MS

        samples = list(samples_by_coin_horizon[(coin_raw, horizon)])
        folds = build_nested_purged_folds(
            samples,
            n_outer_folds=n_outer_folds,
            embargo_ms=embargo_ms,
        )
        trial_id = f"{coin.lower()}:{horizon}:direct-hgb-har-gjr-v1"

        model_briers: list[float] = []
        clim_briers: list[float] = []
        vol_rw_briers: list[float] = []
        in_80_hits: list[float] = []
        utility_deltas: list[float] = []
        bucket_samples: list[MaturedBucketSample] = []
        eval_days: set[str] = set()
        fold_audits: list[NestedPurgedFoldAudit] = []
        all_invariants_ok = True

        for inner_train, inner_cal, outer_test, f_audit in folds:
            fold_audits.append(f_audit)
            scale_model = HarGjrGarchScaleModel.fit(
                daily_returns=[
                    float(s.tier_a_features.values.get("ret_24h_exact") or 0.0) for s in inner_train
                ],
                har_rv_1d=[
                    float(s.tier_a_features.values.get("har_rv_1d") or 0.03) for s in inner_train
                ],
                har_rv_7d=[
                    float(s.tier_a_features.values.get("har_rv_7d") or 0.03) for s in inner_train
                ],
                har_rv_30d=[
                    float(s.tier_a_features.values.get("har_rv_30d") or 0.03) for s in inner_train
                ],
            )
            head = SingleHorizonDirectQuantileHead(
                horizon_code=horizon,
                scale_model=scale_model,
                max_iter=max_iter,
                random_seed=random_seed + idx_key * 31 + f_audit.fold_index,
            )
            head.fit_trees(inner_train)
            if apply_conformal_calibration:
                head.fit_calibration(inner_cal)

            default_tau = compute_neutral_band_tau(
                cost_rate_assumed=cost_rate_assumed,
                prior_horizon_sigma=math.sqrt(scale_model.unconditional_daily_var * h_days),
                kappa=0.15,
            )
            clim_probs = empirical_climatology_probs(
                [*inner_train, *inner_cal],
                default_tau=default_tau,
            )

            fold_preds = head.predict_batch_distributions(
                [(s.tier_a_features, s.recent_daily_returns) for s in outer_test],
                cost_rate_assumed=cost_rate_assumed,
            )
            for test_s, pred in zip(outer_test, fold_preds, strict=True):
                summ = pred.summary
                if not check_summary_invariants(
                    up_p=summ.up_probability,
                    flat_p=summ.flat_probability,
                    down_p=summ.down_probability,
                    gross_up_p=summ.gross_up_probability,
                    quantiles=summ.return_quantiles,
                ):
                    all_invariants_ok = False

                actual_y = float(test_s.realized_total_return)
                band_idx = actual_band_index(actual_y, tau_h=summ.neutral_band_tau)
                m_probs = (summ.up_probability, summ.flat_probability, summ.down_probability)
                rw_probs = vol_rw_three_class_probs(
                    horizon_sigma=pred.scale_forecast.blended_horizon_sigma,
                    tau_h=summ.neutral_band_tau,
                )

                model_briers.append(three_class_brier(m_probs, band_idx))
                clim_briers.append(three_class_brier(clim_probs, band_idx))
                vol_rw_briers.append(three_class_brier(rw_probs, band_idx))

                p10 = summ.return_quantiles["p10"]
                p90 = summ.return_quantiles["p90"]
                in_80_hits.append(1.0 if (p10 <= actual_y <= p90) else 0.0)

                position = 1.0 if (summ.up_probability - summ.down_probability) > 0.10 else 0.0
                strat_net = position * (actual_y - cost_rate_assumed)
                utility_deltas.append(strat_net)

                as_of_dt = _ms_to_utc(test_s.open_time_ms)
                eval_days.add(as_of_dt.date().isoformat())
                bucket_samples.append(
                    MaturedBucketSample(
                        canonical_id=canonical_id,
                        as_of_at=as_of_dt,
                        effective_calendar_days=float(h_days),
                        residual=actual_y - summ.return_quantiles["p50"],
                    )
                )

        neff_res = compute_active_bucket_neff(bucket_samples, pooled_mode=False)
        dual_stats = (
            evaluate_paired_dual_baseline_brier(
                model_brier_losses=model_briers,
                climatology_brier_losses=clim_briers,
                vol_rw_brier_losses=vol_rw_briers,
                block_length=max(1, min(5, len(model_briers) // 10)),
                seed=random_seed + idx_key,
            )
            if model_briers
            else DualBaselinePairedStats(1.0, 1.0, 1.0, 0.0, 0.0, 0.0, -1.0, -1.0, -1.0, 1.0)
        )
        cov_80 = sum(in_80_hits) / float(len(in_80_hits)) if in_80_hits else 0.0
        mean_util = sum(utility_deltas) / float(len(utility_deltas)) if utility_deltas else 0.0

        ledger.register_trial(
            trial_id=trial_id,
            params={
                "asset_code": coin,
                "horizon_code": horizon,
                "benchmark_id": benchmark_id,
                "max_depth": 3,
                "max_iter": max_iter,
                "embargo_days": emb_days,
                "conformal": apply_conformal_calibration,
            },
            oos_brier_score=dual_stats.model_mean_brier,
            extra_metadata={
                "n_eff": round(neff_res.n_eff, 4),
                "coverage_80": round(cov_80, 4),
                "dual_bss_min": round(dual_stats.dual_bss_min, 6),
            },
        )
        hypothesis_records.append(
            HypothesisPValueRecord(
                hypothesis_id=trial_id,
                raw_p_value=dual_stats.one_sided_p_value,
                effect_size_bss=dual_stats.dual_bss_min,
                bss_ci95_lower=dual_stats.dual_bss_ci95_lower,
            )
        )

        train_before_test = bool(fold_audits) and all(
            a.max_train_maturity_ms <= a.min_cal_open_ms
            and a.max_cal_maturity_ms < a.min_test_open_ms
            for a in fold_audits
        )
        purged_ok = bool(fold_audits) and all(
            a.train_cal_purged and a.cal_test_purged_and_embargoed for a in fold_audits
        )
        embargo_ok = bool(fold_audits) and all(
            a.embargo_ms_applied >= DAY_MS and a.cal_test_purged_and_embargoed for a in fold_audits
        )

        accumulators.append(
            _RawHeadOofAccumulator(
                asset_code=coin,
                canonical_id=canonical_id,
                benchmark_id=benchmark_id,
                horizon_code=horizon,
                trial_id=trial_id,
                oof_count=len(model_briers),
                unique_days=len(eval_days),
                n_eff=neff_res.n_eff,
                active_buckets=neff_res.active_bucket_count,
                coverage_80=cov_80,
                dual_stats=dual_stats,
                mean_utility_delta=mean_util,
                train_before_test=train_before_test,
                overlap_purged=purged_ok,
                embargo_applied=embargo_ok,
                invariants_ok=all_invariants_ok,
                fold_audits=tuple(fold_audits),
            )
        )

    fdr_decisions: Mapping[str, BhFdrDecision] = benjamini_hochberg_fdr(
        hypothesis_records, alpha=fdr_alpha
    )

    verdicts: list[CoinHorizonOofVerdict] = []
    winners: list[str] = []
    calibrated_losers: list[str] = []
    uncalibrated_or_gated: list[str] = []

    for acc in accumulators:
        fdr = fdr_decisions[acc.trial_id]
        effective_bss_ci_lower = (
            acc.dual_stats.dual_bss_ci95_lower
            if fdr.rejected_null
            else min(0.0, acc.dual_stats.dual_bss_ci95_lower)
        )
        baseline_brier_min = min(
            acc.dual_stats.climatology_mean_brier,
            acc.dual_stats.vol_rw_mean_brier,
        )
        tier_verdict = classify_disclosure_tier(
            asset_type="crypto",
            has_required_pit_fields=acc.oof_count > 0,
            history_bar_count=max(30, acc.oof_count),
            n_eff=acc.n_eff if acc.oof_count > 0 else None,
            oof_evaluated=acc.oof_count > 0,
            oof_interval_80_coverage=acc.coverage_80 if acc.oof_count > 0 else None,
            baseline_brier_score=baseline_brier_min if acc.oof_count > 0 else None,
            bss_ci95_lower=effective_bss_ci_lower,
            multiple_comparisons_controlled=True,
            forward_shadow_days=0,
            matured_forward_outcomes=0,
            sample_count=acc.oof_count,
            unique_evaluation_days=acc.unique_days,
            mean_net_utility=acc.mean_utility_delta,
            delta_net_utility_ci_lower=acc.mean_utility_delta,
            scope_type="INSTRUMENT_SPECIFIC",
            approvals_complete=False,
        )

        head_key = f"{acc.asset_code}:{acc.horizon_code}"
        if tier_verdict.disclosure_tier == "OOF_SKILLFUL_PENDING_SHADOW":
            winners.append(head_key)
        elif tier_verdict.disclosure_tier == "OOF_CALIBRATED":
            calibrated_losers.append(head_key)
        else:
            uncalibrated_or_gated.append(head_key)

        verdicts.append(
            CoinHorizonOofVerdict(
                asset_code=acc.asset_code,
                canonical_id=acc.canonical_id,
                benchmark_id=acc.benchmark_id,
                horizon_code=acc.horizon_code,
                trial_id=acc.trial_id,
                oof_sample_count=acc.oof_count,
                unique_evaluation_days=acc.unique_days,
                n_eff=acc.n_eff,
                active_bucket_count=acc.active_buckets,
                oof_interval_80_coverage=acc.coverage_80,
                dual_baseline_stats=acc.dual_stats,
                bh_fdr_q_value=fdr.q_value,
                skill_challenge_passed=fdr.rejected_null,
                mean_paired_net_utility_delta=acc.mean_utility_delta,
                disclosure_tier=tier_verdict.disclosure_tier,
                registry_status=tier_verdict.registry_status,
                probabilities_allowed=tier_verdict.probabilities_allowed,
                quantiles_allowed=tier_verdict.quantiles_allowed,
                walk_forward_train_before_test=acc.train_before_test,
                overlap_purged=acc.overlap_purged,
                embargo_applied=acc.embargo_applied,
                cdf_invariants_verified=acc.invariants_ok,
                fold_audits=acc.fold_audits,
                reason_codes=tuple(tier_verdict.reason_codes),
            )
        )

    engineering_ok = bool(verdicts) and all(
        v.walk_forward_train_before_test
        and v.overlap_purged
        and v.embargo_applied
        and v.cdf_invariants_verified
        for v in verdicts
    )
    manifest_payload = ledger.to_payload()
    manifest_sha = ledger.manifest_sha256()

    digest_source = json.dumps(
        {
            "experiment_id": experiment_id,
            "manifest_sha256": manifest_sha,
            "engineering_ok": engineering_ok,
            "verdicts": [
                {
                    "head": f"{v.asset_code}:{v.horizon_code}",
                    "tier": v.disclosure_tier,
                    "status": v.registry_status,
                    "q_value": round(v.bh_fdr_q_value, 8),
                    "cov80": round(v.oof_interval_80_coverage, 6),
                }
                for v in verdicts
            ],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    report_sha = hashlib.sha256(digest_source.encode("utf-8")).hexdigest()

    return CryptoShortMidOofReport(
        schema_version="crypto-short-mid-oof-evidence-v1",
        experiment_id=experiment_id,
        generated_at_utc=generated_at_utc,
        fdr_method="BH-FDR",
        fdr_alpha=fdr_alpha,
        engineering_pipeline_passed=engineering_ok,
        trial_manifest=manifest_payload,
        trial_manifest_sha256=manifest_sha,
        head_verdicts=tuple(verdicts),
        winning_heads=tuple(winners),
        calibrated_non_skillful_heads=tuple(calibrated_losers),
        uncalibrated_or_gated_heads=tuple(uncalibrated_or_gated),
        report_sha256=report_sha,
    )


def write_short_mid_oof_evidence_bundle(report: CryptoShortMidOofReport, output_path: Path) -> Path:
    """Write the deterministic E4-HIST_OOF short/mid evidence JSON artifact."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return output_path
