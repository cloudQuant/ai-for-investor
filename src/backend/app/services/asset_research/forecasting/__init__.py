"""Canonical terminal conditional distribution F*_{t,h}(y) and N_eff(h) gating engine (IT209-10)."""

from app.services.asset_research.forecasting.canonical_cdf import (
    TIE_TOLERANCE,
    CanonicalTerminalDistribution,
    MergedCdfNode,
    TerminalDistributionSummary,
    build_canonical_terminal_distribution,
)
from app.services.asset_research.forecasting.neff_state_machine import (
    DEFAULT_MIN_CORRELATION_OVERLAP_BUCKETS,
    DEFAULT_MISSING_OVERLAP_CORRELATION,
    GatedTermForecastOutput,
    MaturedBucketSample,
    NeffComputationResult,
    compute_active_bucket_neff,
    gate_terminal_forecast_by_state_machine,
)
from app.services.asset_research.forecasting.pit_calibrator import (
    MonotonePitRecalibrator,
    fit_symmetric_conformal_offsets,
)
from app.services.asset_research.forecasting.volatility_cone import (
    CANONICAL_PROBABILITY_GRID,
    compute_neutral_band_tau,
    compute_shrunk_horizon_sigma,
    estimate_ewma_and_parkinson_daily_vol,
    project_volatility_cone_quantiles,
)

__all__ = [
    "CANONICAL_PROBABILITY_GRID",
    "CanonicalTerminalDistribution",
    "DEFAULT_MIN_CORRELATION_OVERLAP_BUCKETS",
    "DEFAULT_MISSING_OVERLAP_CORRELATION",
    "GatedTermForecastOutput",
    "MaturedBucketSample",
    "MergedCdfNode",
    "MonotonePitRecalibrator",
    "NeffComputationResult",
    "TIE_TOLERANCE",
    "TerminalDistributionSummary",
    "build_canonical_terminal_distribution",
    "compute_active_bucket_neff",
    "compute_neutral_band_tau",
    "compute_shrunk_horizon_sigma",
    "estimate_ewma_and_parkinson_daily_vol",
    "fit_symmetric_conformal_offsets",
    "gate_terminal_forecast_by_state_machine",
    "project_volatility_cone_quantiles",
]
