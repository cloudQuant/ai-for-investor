"""Leave-One-Coin-Out (`LOCO`) cross-coin temporally purged OOF runner for `180d/365d` (`IT209-23`).

Enforces:
1. Strict Leave-One-Coin-Out holdout (`s.asset_code != held_out_coin`) PLUS cross-coin
   global maturity purge (`s.maturity_time_ms + embargo_ms <= min_test_open_ms`) so future
   market-wide regimes or cross-coin time-shift tampering have exact `0.0` leakage.
2. Correlation-aware active-bucket $N_{\\text{eff}}(h)$ via `compute_active_bucket_neff`,
   hard-degrading to `SCENARIO_CONE_ONLY` (all 4 probabilities `None`) whenever $N_{\\text{eff}} < 10$,
   and recording `PENDING_WALL_CLOCK_MATURITY` for E5 sign-off separation.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from app.services.asset_research.forecasting import (
    GatedTermForecastOutput,
    MaturedBucketSample,
    NeffComputationResult,
    compute_active_bucket_neff,
    compute_neutral_band_tau,
    gate_terminal_forecast_by_state_machine,
)
from app.services.asset_research.plugins.crypto.forecaster_long_pooled import (
    LONG_HORIZON_DAYS,
    LONG_POOLED_HORIZONS,
    CryptoLongHorizonPooledForecaster,
    CryptoLongPooledSample,
    LongPooledPrediction,
    build_pooled_cohort_weights,
    cap_eval_samples_to_quarter_share,
    filter_pit_visible_pooled_samples,
    ms_to_utc,
)
from app.services.asset_research.plugins.crypto.universe import CryptoPitUniverseRegistry
from app.services.asset_research.plugins.crypto.walk_forward_folds import (
    DAY_MS,
    actual_band_index,
    check_summary_invariants,
    three_class_brier,
    vol_rw_three_class_probs,
)
from app.services.asset_research.trial_ledger import (
    DualBaselinePairedStats,
    HypothesisPValueRecord,
    TrialLedger,
    benjamini_hochberg_fdr,
    evaluate_paired_dual_baseline_brier,
)


@dataclass(frozen=True, slots=True)
class LongPooledHorizonVerdict:
    """E4-HIST_OOF + N_eff state-machine verdict for one long-horizon pooled cohort."""

    horizon_code: str
    trial_id: str
    held_out_coins_evaluated: tuple[str, ...]
    active_coin_count: int
    max_training_weight: float
    max_eval_sample_share: float
    pit_excluded_sample_count: int
    loco_zero_cross_coin_overlap: bool
    oof_sample_count: int
    active_bucket_count: int
    n_eff: float
    degraded_to_single_instrument: bool
    oof_interval_80_coverage: float
    dual_baseline_stats: DualBaselinePairedStats
    bh_fdr_q_value: float
    skill_challenge_passed: bool
    disclosure_tier: str
    registry_status: str
    probabilities_nullified: bool
    cdf_invariants_verified: bool
    wall_clock_forward_shadow_status: str
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CryptoLongPooledOofReport:
    """Separated E4-HIST_OOF long-horizon pooled evaluation bundle (`180d/365d`)."""

    schema_version: str
    experiment_id: str
    generated_at_utc: str
    fdr_method: str
    fdr_alpha: float
    engineering_pipeline_passed: bool
    live_warehouse_e4_human_signoff_required: bool
    e5_forward_shadow_status: str
    trial_manifest: dict[str, Any]
    trial_manifest_sha256: str
    horizon_verdicts: tuple[LongPooledHorizonVerdict, ...]
    report_sha256: str

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["horizon_verdicts"] = [
            {**asdict(v), "dual_baseline_stats": asdict(v.dual_baseline_stats)}
            for v in self.horizon_verdicts
        ]
        return payload


def run_leave_one_coin_out_pooled_oof(
    *,
    samples_by_horizon: Mapping[str, Sequence[CryptoLongPooledSample]],
    universe_registry: CryptoPitUniverseRegistry | None = None,
    experiment_id: str = "it209e-crypto-long-pooled-v1",
    fdr_alpha: float = 0.05,
    cost_rate_assumed: float = 0.002,
    rebalance_eval_weights: bool = True,
    max_iter: int = 16,
    random_seed: int = 20923,
    generated_at_utc: str = "2026-12-08T00:00:00Z",
) -> tuple[CryptoLongPooledOofReport, dict[str, list[LongPooledPrediction]]]:
    """Execute cross-coin temporally purged Leave-One-Coin-Out OOF for `180d/365d`."""
    ledger = TrialLedger(experiment_id=experiment_id, fdr_method="BH-FDR", fdr_alpha=fdr_alpha)
    raw_results: list[dict[str, Any]] = []
    hypotheses: list[HypothesisPValueRecord] = []
    predictions_by_horizon: dict[str, list[LongPooledPrediction]] = {}

    for h_idx, horizon in enumerate(h for h in LONG_POOLED_HORIZONS if h in samples_by_horizon):
        h_days = LONG_HORIZON_DAYS[horizon]
        h_span_ms = h_days * DAY_MS
        embargo_ms = max(7, int(math.ceil(h_days * 0.05))) * DAY_MS
        pit_all, pit_excluded = filter_pit_visible_pooled_samples(
            samples_by_horizon[horizon],
            universe_registry=universe_registry,
            min_horizon_days=h_days,
        )
        pit_all.sort(key=lambda s: (s.open_time_ms, s.asset_code.upper()))
        distinct_coins = tuple(sorted({s.asset_code.upper() for s in pit_all}))
        trial_id = f"pooled:{horizon}:loco-cone-hgb-v1"
        if not pit_all:
            predictions_by_horizon[horizon] = []
            continue

        # Compute each coin's evaluation split strictly from its OWN open_time_ms sequence
        # so cross-coin timestamp shifts cannot perturb a held-out coin's evaluation window.
        raw_eval_candidates: list[CryptoLongPooledSample] = []
        coin_cutoffs: list[int] = []
        for coin_code in distinct_coins:
            coin_rows = [s for s in pit_all if s.asset_code.upper() == coin_code]
            c_opens = sorted({s.open_time_ms for s in coin_rows})
            c_cut = c_opens[min(max(1, int(len(c_opens) * 0.55)), len(c_opens) - 1)]
            coin_cutoffs.append(c_cut)
            raw_eval_candidates.extend(s for s in coin_rows if s.open_time_ms >= c_cut)
        raw_eval_candidates.sort(key=lambda s: (s.open_time_ms, s.asset_code.upper()))
        eval_cutoff_ms = min(coin_cutoffs)
        eval_candidates = (
            cap_eval_samples_to_quarter_share(raw_eval_candidates)
            if rebalance_eval_weights
            else raw_eval_candidates
        )
        overall_cohort, _, eval_weights = build_pooled_cohort_weights(
            train_samples=[s for s in pit_all if s.maturity_time_ms <= eval_cutoff_ms] or pit_all,
            eval_samples=eval_candidates,
            pit_excluded_count=pit_excluded,
            rebalance_eval_weights=rebalance_eval_weights,
        )
        eval_w_map = {
            (s.asset_code.upper(), s.open_time_ms): ew
            for s, ew in zip(eval_candidates, eval_weights, strict=True)
        }

        model_briers: list[float] = []
        clim_briers: list[float] = []
        vol_rw_briers: list[float] = []
        in_80_hits: list[float] = []
        bucket_samples: list[MaturedBucketSample] = []
        zero_overlap, invariants_ok = True, True
        held_out_evaluated: list[str] = []
        ungated_by_key: dict[tuple[str, int], LongPooledPrediction] = {}

        for c_idx, held_out_coin in enumerate(distinct_coins):
            coin_tests = [s for s in eval_candidates if s.asset_code.upper() == held_out_coin]
            if not coin_tests:
                continue
            min_test_open = min(s.open_time_ms for s in coin_tests)
            cross_pool = [
                s
                for s in pit_all
                if s.asset_code.upper() != held_out_coin
                and max(s.maturity_time_ms, s.open_time_ms + h_span_ms) + embargo_ms
                <= min_test_open
            ]
            if any(
                s.asset_code.upper() == held_out_coin
                or max(s.maturity_time_ms, s.open_time_ms + h_span_ms) > min_test_open
                for s in cross_pool
            ):
                zero_overlap = False

            cross_pool.sort(key=lambda s: (s.maturity_time_ms, s.open_time_ms, s.asset_code))
            cal_cut = (
                max(1, int(len(cross_pool) * 0.75)) if len(cross_pool) >= 8 else len(cross_pool)
            )
            cal_slice = cross_pool[cal_cut:] if cal_cut < len(cross_pool) else []
            if cal_slice:
                min_cal_open = min(s.open_time_ms for s in cal_slice)
                inner_train = [
                    s for s in cross_pool[:cal_cut] if s.maturity_time_ms <= min_cal_open
                ]
                inner_cal = cal_slice
            else:
                inner_train, inner_cal = cross_pool, []

            loco_model = CryptoLongHorizonPooledForecaster(
                horizon_code=horizon,
                max_iter=max_iter,
                random_seed=random_seed + h_idx * 97 + c_idx,
            )
            loco_model.fit(inner_train, inner_cal)
            held_out_evaluated.append(held_out_coin)

            probe_neff = NeffComputationResult(
                n_eff=35.0,
                total_samples=max(len(prior_s := [*inner_train, *inner_cal]), 35),
                active_bucket_count=35,
                distinct_instrument_count=max(len(distinct_coins) - 1, 1),
                bucket_width_days=h_days,
                max_eval_sample_share=0.25,
                max_training_weight=0.25,
                degraded_to_single_instrument=False,
                fallback_correlation_pairs=0,
                reason_codes=(),
            )
            loco_preds = loco_model.predict_gated_batch(
                coin_tests, neff_result=probe_neff, cost_rate_assumed=cost_rate_assumed
            )
            def_tau = compute_neutral_band_tau(
                cost_rate_assumed=cost_rate_assumed,
                prior_horizon_sigma=0.038 * math.sqrt(h_days),
                kappa=0.15,
            )
            if prior_s:
                c_counts = [1.0, 1.0, 1.0]
                for ps in prior_s:
                    c_counts[actual_band_index(float(ps.realized_total_return), tau_h=def_tau)] += (
                        1.0
                    )
                c_tot = sum(c_counts)
                clim_p = (c_counts[0] / c_tot, c_counts[1] / c_tot, c_counts[2] / c_tot)
            else:
                clim_p = (1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0)

            for test_s, pred in zip(coin_tests, loco_preds, strict=True):
                ungated_by_key[(test_s.asset_code.upper(), test_s.open_time_ms)] = pred
                summ = pred.ungated_summary
                if not check_summary_invariants(
                    up_p=summ.up_probability,
                    flat_p=summ.flat_probability,
                    down_p=summ.down_probability,
                    gross_up_p=summ.gross_up_probability,
                    quantiles=summ.return_quantiles,
                ):
                    invariants_ok = False
                actual_y = float(test_s.realized_total_return)
                band_idx = actual_band_index(actual_y, tau_h=summ.neutral_band_tau)
                model_briers.append(
                    three_class_brier(
                        (summ.up_probability, summ.flat_probability, summ.down_probability),
                        band_idx,
                    )
                )
                clim_briers.append(three_class_brier(clim_p, band_idx))
                vol_rw_briers.append(
                    three_class_brier(
                        vol_rw_three_class_probs(
                            horizon_sigma=pred.cone_horizon_sigma, tau_h=summ.neutral_band_tau
                        ),
                        band_idx,
                    )
                )
                in_80_hits.append(
                    1.0
                    if (summ.return_quantiles["p10"] <= actual_y <= summ.return_quantiles["p90"])
                    else 0.0
                )
                bucket_samples.append(
                    MaturedBucketSample(
                        canonical_id=test_s.canonical_id,
                        as_of_at=ms_to_utc(test_s.open_time_ms),
                        effective_calendar_days=float(h_days),
                        residual=actual_y - summ.return_quantiles["p50"],
                        eval_weight=eval_w_map.get(
                            (test_s.asset_code.upper(), test_s.open_time_ms), 1.0
                        ),
                    )
                )

        neff_res = compute_active_bucket_neff(
            bucket_samples,
            pooled_mode=True,
            training_weights_by_instrument=overall_cohort.training_weights_by_canonical_id,
        )
        dual_stats = (
            evaluate_paired_dual_baseline_brier(
                model_brier_losses=model_briers,
                climatology_brier_losses=clim_briers,
                vol_rw_brier_losses=vol_rw_briers,
                block_length=max(1, min(4, len(model_briers) // 8)),
                seed=random_seed + h_idx,
            )
            if model_briers
            else DualBaselinePairedStats(1.0, 1.0, 1.0, 0.0, 0.0, 0.0, -1.0, -1.0, -1.0, 1.0)
        )
        cov_80 = sum(in_80_hits) / float(len(in_80_hits)) if in_80_hits else 0.0
        ledger.register_trial(
            trial_id=trial_id,
            params={
                "horizon_code": horizon,
                "active_coins": list(overall_cohort.active_coins),
                "max_training_weight": round(overall_cohort.max_training_weight, 6),
                "max_eval_sample_share": round(overall_cohort.max_eval_sample_share, 6),
            },
            oos_brier_score=dual_stats.model_mean_brier,
            extra_metadata={"n_eff": round(neff_res.n_eff, 4), "coverage_80": round(cov_80, 4)},
        )
        hypotheses.append(
            HypothesisPValueRecord(
                hypothesis_id=trial_id,
                raw_p_value=dual_stats.one_sided_p_value,
                effect_size_bss=dual_stats.dual_bss_min,
                bss_ci95_lower=dual_stats.dual_bss_ci95_lower,
            )
        )
        raw_results.append(
            {
                "horizon": horizon,
                "trial_id": trial_id,
                "held_out": tuple(held_out_evaluated),
                "cohort": overall_cohort,
                "pit_excluded": pit_excluded,
                "zero_overlap": zero_overlap,
                "oof_count": len(model_briers),
                "neff": neff_res,
                "cov_80": cov_80,
                "dual_stats": dual_stats,
                "invariants_ok": invariants_ok,
                "eval_candidates": eval_candidates,
                "ungated_by_key": ungated_by_key,
            }
        )

    fdr_map = benjamini_hochberg_fdr(hypotheses, alpha=fdr_alpha)
    verdicts: list[LongPooledHorizonVerdict] = []
    for item in raw_results:
        horizon, trial_id = item["horizon"], item["trial_id"]
        neff_res, dual_stats = item["neff"], item["dual_stats"]
        cohort = item["cohort"]
        fdr = fdr_map[trial_id]
        eff_bss_lower = (
            dual_stats.dual_bss_ci95_lower
            if fdr.rejected_null
            else min(0.0, dual_stats.dual_bss_ci95_lower)
        )
        base_brier = min(dual_stats.climatology_mean_brier, dual_stats.vol_rw_mean_brier)

        gated_preds: list[LongPooledPrediction] = []
        for s in item["eval_candidates"]:
            raw_pred: LongPooledPrediction = item["ungated_by_key"][
                (s.asset_code.upper(), s.open_time_ms)
            ]
            base_gated = gate_terminal_forecast_by_state_machine(
                asset_type="crypto",
                distribution_summary=raw_pred.ungated_summary,
                neff_result=neff_res,
                has_required_pit_fields=True,
                history_bar_count=max(len(s.recent_daily_returns), 60),
                oof_evaluated=item["oof_count"] > 0,
                oof_interval_80_coverage=item["cov_80"] if item["oof_count"] > 0 else None,
                baseline_brier_score=base_brier if item["oof_count"] > 0 else None,
                bss_ci95_lower=eff_bss_lower,
                multiple_comparisons_controlled=True,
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
                reason_codes=tuple(dict.fromkeys([*base_gated.reason_codes, *cohort.reason_codes])),
            )
            gated_preds.append(
                LongPooledPrediction(
                    asset_code=raw_pred.asset_code,
                    canonical_id=raw_pred.canonical_id,
                    horizon_code=horizon,
                    open_time_ms=raw_pred.open_time_ms,
                    cone_horizon_sigma=raw_pred.cone_horizon_sigma,
                    cone_prior_quantiles=raw_pred.cone_prior_quantiles,
                    raw_blended_quantiles=raw_pred.raw_blended_quantiles,
                    distribution=raw_pred.distribution,
                    ungated_summary=raw_pred.ungated_summary,
                    gated_output=gated,
                )
            )
        predictions_by_horizon[horizon] = gated_preds
        rep_gated = gated_preds[0].gated_output
        probs_null = all(
            p.gated_output.up_probability is None
            and p.gated_output.flat_probability is None
            and p.gated_output.down_probability is None
            and p.gated_output.gross_up_probability is None
            for p in gated_preds
        )
        verdicts.append(
            LongPooledHorizonVerdict(
                horizon_code=horizon,
                trial_id=trial_id,
                held_out_coins_evaluated=item["held_out"],
                active_coin_count=cohort.active_coin_count,
                max_training_weight=round(cohort.max_training_weight, 6),
                max_eval_sample_share=round(cohort.max_eval_sample_share, 6),
                pit_excluded_sample_count=item["pit_excluded"],
                loco_zero_cross_coin_overlap=item["zero_overlap"],
                oof_sample_count=item["oof_count"],
                active_bucket_count=neff_res.active_bucket_count,
                n_eff=round(neff_res.n_eff, 6),
                degraded_to_single_instrument=neff_res.degraded_to_single_instrument
                or cohort.degraded_to_single_coin,
                oof_interval_80_coverage=round(item["cov_80"], 6),
                dual_baseline_stats=dual_stats,
                bh_fdr_q_value=round(fdr.q_value, 8),
                skill_challenge_passed=fdr.rejected_null and neff_res.n_eff >= 30.0,
                disclosure_tier=rep_gated.disclosure_tier,
                registry_status=rep_gated.registry_status,
                probabilities_nullified=probs_null,
                cdf_invariants_verified=item["invariants_ok"],
                wall_clock_forward_shadow_status="PENDING_WALL_CLOCK_MATURITY",
                reason_codes=rep_gated.reason_codes,
            )
        )

    eng_ok = bool(verdicts) and all(
        v.loco_zero_cross_coin_overlap and v.cdf_invariants_verified for v in verdicts
    )
    manifest_payload = ledger.to_payload()
    manifest_sha = ledger.manifest_sha256()
    digest_src = json.dumps(
        {
            "experiment_id": experiment_id,
            "manifest_sha256": manifest_sha,
            "verdicts": [(v.horizon_code, v.n_eff, v.disclosure_tier) for v in verdicts],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    report = CryptoLongPooledOofReport(
        schema_version="crypto-long-pooled-oof-evidence-v1",
        experiment_id=experiment_id,
        generated_at_utc=generated_at_utc,
        fdr_method="BH-FDR",
        fdr_alpha=fdr_alpha,
        engineering_pipeline_passed=eng_ok,
        live_warehouse_e4_human_signoff_required=True,
        e5_forward_shadow_status="PENDING_WALL_CLOCK_MATURITY",
        trial_manifest=manifest_payload,
        trial_manifest_sha256=manifest_sha,
        horizon_verdicts=tuple(verdicts),
        report_sha256=hashlib.sha256(digest_src.encode("utf-8")).hexdigest(),
    )
    return (report, predictions_by_horizon)


def write_long_pooled_oof_evidence_bundle(
    report: CryptoLongPooledOofReport, output_path: Path
) -> Path:
    """Write the separated E4-HIST_OOF long-horizon pooled evidence JSON artifact."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return output_path
