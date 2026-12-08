"""Primary ratio-unit term forecast and auxiliary metric projection schemas (IT209-08)."""

from __future__ import annotations

import math
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from app.schemas.asset_research_parts.common import (
    AssetType,
    DisclosureTier,
    HeadLineage,
    HorizonCode,
    MaturityReason,
    ModelStatus,
    PublicDisclosureTier,
    StrictModel,
)


class TermMetricProjectionRecord(StrictModel):
    """Typed auxiliary metric projection physically separated from primary ratio returns."""

    metric_code: str = Field(min_length=1, max_length=128)
    unit: str = Field(min_length=1, max_length=32)
    base_value: Decimal | None = None
    point_estimate: float | None = None
    quantiles: dict[str, float] = Field(default_factory=dict)
    outcome_kind: str | None = Field(default=None, min_length=1, max_length=128)
    reason_codes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def verify_finite_projections(self) -> TermMetricProjectionRecord:
        if self.point_estimate is not None and not math.isfinite(self.point_estimate):
            raise ValueError("auxiliary point_estimate must be finite")
        for key, value in self.quantiles.items():
            if not key.strip() or not math.isfinite(value):
                raise ValueError("auxiliary quantiles must have non-empty keys and finite values")
        return self


class TermForecastRecord(StrictModel):
    """Primary economic return forecast for one (prediction_id, horizon_code), strictly in ratio units."""

    horizon_code: HorizonCode
    requested_horizon_code: HorizonCode
    effective_horizon_code: str = Field(min_length=1, max_length=64)
    primary_metric_code: str = Field(min_length=1, max_length=128)
    unit: Literal["ratio"] = "ratio"
    return_basis: str = Field(min_length=1, max_length=64)
    price_basis: str | None = Field(default=None, min_length=1, max_length=64)
    currency: str | None = Field(default=None, min_length=1, max_length=32)
    base_reference_value: Decimal | None = None
    neutral_band_tau: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    cost_rate_assumed: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    up_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    flat_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    down_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    gross_up_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    return_quantiles: dict[str, float] = Field(default_factory=dict)
    price_quantiles: dict[str, float] = Field(default_factory=dict)
    n_eff: float | None = Field(default=None, ge=0.0)
    disclosure_tier: DisclosureTier
    maturity_at: datetime | None = None
    maturity_reason: MaturityReason | None = None
    calendar_code: str | None = Field(default=None, min_length=1, max_length=64)
    calendar_version: str | None = Field(default=None, min_length=1, max_length=128)
    head_spec_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    head_lineage: HeadLineage = "v2_stable"
    model_version: str = Field(min_length=1, max_length=64)
    calibration_version: str = Field(min_length=1, max_length=64)
    probability_artifact_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    calibration_artifact_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    reason_codes: list[str] = Field(default_factory=list)
    auxiliary_projections: list[TermMetricProjectionRecord] = Field(default_factory=list)

    @model_validator(mode="after")
    def verify_probability_and_tier_invariants(self) -> TermForecastRecord:
        probs = (
            self.up_probability,
            self.flat_probability,
            self.down_probability,
            self.gross_up_probability,
        )
        if self.n_eff is not None and not math.isfinite(self.n_eff):
            raise ValueError("n_eff must be finite")
        for q_map in (self.return_quantiles, self.price_quantiles):
            for val in q_map.values():
                if not math.isfinite(val):
                    raise ValueError("forecast quantiles must be finite")

        if self.disclosure_tier in ("INSUFFICIENT_DATA", "SCENARIO_CONE_ONLY"):
            if any(p is not None for p in probs):
                raise ValueError(
                    f"{self.disclosure_tier} requires all four probability fields to be null"
                )
            if self.disclosure_tier == "INSUFFICIENT_DATA" and (
                self.return_quantiles or self.price_quantiles or self.auxiliary_projections
            ):
                raise ValueError("INSUFFICIENT_DATA requires empty quantile/auxiliary projections")
            return self

        non_null_count = sum(1 for p in probs if p is not None)
        if non_null_count == 0:
            # Allowed when redacted by jurisdiction disclosure rules (e.g., REGION_RESTRICTED)
            return self
        if non_null_count != 4:
            raise ValueError("probability fields must be either all null or all populated")

        assert self.up_probability is not None
        assert self.flat_probability is not None
        assert self.down_probability is not None
        assert self.gross_up_probability is not None
        if not all(math.isfinite(p) for p in probs if p is not None):
            raise ValueError("probabilities must be finite")
        total = self.up_probability + self.flat_probability + self.down_probability
        if abs(total - 1.0) > 1e-6:
            raise ValueError("up, flat, and down probabilities must sum to 1.0 within 1e-6")
        if self.up_probability > self.gross_up_probability + 1e-9:
            raise ValueError("up_probability cannot exceed gross_up_probability")
        return self


class PublicTermForecastResponse(StrictModel):
    """Publicly disclosed multi-horizon forecast item after jurisdiction compliance sanitization."""

    horizon_code: HorizonCode
    requested_horizon_code: HorizonCode
    effective_horizon_code: str = Field(min_length=1, max_length=64)
    primary_metric_code: str = Field(min_length=1, max_length=128)
    unit: Literal["ratio"] = "ratio"
    return_basis: str = Field(min_length=1, max_length=64)
    price_basis: str | None = Field(default=None, min_length=1, max_length=64)
    currency: str | None = Field(default=None, min_length=1, max_length=32)
    base_reference_value: Decimal | None = None
    neutral_band_tau: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    cost_rate_assumed: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    up_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    flat_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    down_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    gross_up_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    return_quantiles: dict[str, float] = Field(default_factory=dict)
    price_quantiles: dict[str, float] = Field(default_factory=dict)
    n_eff: float | None = Field(default=None, ge=0.0)
    disclosure_tier: PublicDisclosureTier
    maturity_at: datetime | None = None
    maturity_reason: MaturityReason | None = None
    calendar_code: str | None = Field(default=None, min_length=1, max_length=64)
    calendar_version: str | None = Field(default=None, min_length=1, max_length=128)
    head_spec_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    head_lineage: HeadLineage = "v2_stable"
    model_version: str = Field(min_length=1, max_length=64)
    calibration_version: str = Field(min_length=1, max_length=64)
    reason_codes: list[str] = Field(default_factory=list)
    auxiliary_projections: list[TermMetricProjectionRecord] = Field(default_factory=list)

    @model_validator(mode="after")
    def verify_public_disclosure_invariants(self) -> PublicTermForecastResponse:
        probs = (
            self.up_probability,
            self.flat_probability,
            self.down_probability,
            self.gross_up_probability,
        )
        if self.disclosure_tier in (
            "INSUFFICIENT_DATA",
            "SCENARIO_CONE_ONLY",
            "REGION_RESTRICTED",
        ):
            if any(p is not None for p in probs):
                raise ValueError(f"{self.disclosure_tier} forbids probability fields")
            if self.disclosure_tier in ("INSUFFICIENT_DATA", "REGION_RESTRICTED") and (
                self.return_quantiles or self.price_quantiles or self.auxiliary_projections
            ):
                raise ValueError(f"{self.disclosure_tier} forbids quantile/auxiliary projections")
            return self
        non_null_count = sum(1 for p in probs if p is not None)
        if non_null_count not in (0, 4):
            raise ValueError("probability fields must be either all null or all populated")
        if non_null_count == 4:
            assert self.up_probability is not None
            assert self.flat_probability is not None
            assert self.down_probability is not None
            assert self.gross_up_probability is not None
            if (
                abs((self.up_probability + self.flat_probability + self.down_probability) - 1.0)
                > 1e-6
            ):
                raise ValueError("up, flat, and down probabilities must sum to 1.0 within 1e-6")
            if self.up_probability > self.gross_up_probability + 1e-9:
                raise ValueError("up_probability cannot exceed gross_up_probability")
        return self


class ReferenceSeriesPoint(StrictModel):
    """One strictly PIT-truncated historical observation point (observed_at <= cutoff_at)."""

    observed_at: datetime
    value: float
    high: float | None = None
    low: float | None = None
    auxiliary_values: dict[str, float] = Field(default_factory=dict)
    vintage_available_at: datetime | None = None


class AssetReferenceSeriesResponse(StrictModel):
    """PIT-truncated historical reference series aligned to a frozen prediction cutoff."""

    prediction_id: str
    asset_type: AssetType
    canonical_id: str
    cutoff_at: datetime
    primary_metric_code: str
    price_basis: str
    currency: str | None = None
    price_convention: str | None = None
    points: list[ReferenceSeriesPoint] = Field(default_factory=list)


class DisclosureTierVerdict(StrictModel):
    """Exhaustive 7-state runtime verdict mapping evaluation metrics to disclosure and registry state."""

    disclosure_tier: DisclosureTier
    registry_status: ModelStatus
    reason_codes: list[str] = Field(default_factory=list)
    probabilities_allowed: bool
    quantiles_allowed: bool
