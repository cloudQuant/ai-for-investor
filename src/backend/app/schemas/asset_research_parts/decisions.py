"""Prediction heads, promotion scopes, and research decision contracts."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.asset_research_parts.common import (
    Actionability,
    AssetType,
    MarketView,
    NormalizedDirection,
    PositionContext,
    PromotionScopeType,
    QualityStatus,
    Recommendation,
    StrictModel,
    TradeIntent,
)
from app.schemas.asset_research_parts.identities import HorizonSpec


class PredictionHead(StrictModel):
    head_code: str = Field(min_length=1, max_length=128)
    head_spec_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    target_definition: str = Field(min_length=1)
    target_spec_version: str = Field(min_length=1, max_length=64)
    scoreability_rule: str = Field(min_length=1)
    scoreability_rule_version: str = Field(min_length=1, max_length=64)
    labels: list[str] = Field(min_length=2)
    probabilities: dict[str, float]
    probability_model_version: str = Field(min_length=1, max_length=64)
    probability_artifact_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    calibration_version: str = Field(min_length=1, max_length=64)
    calibration_artifact_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    training_cutoff_at: datetime
    baseline_code: str = Field(min_length=1, max_length=128)
    baseline_version: str = Field(min_length=1, max_length=64)
    success_threshold: Decimal | None = None
    primary_for_promotion: bool = False

    @model_validator(mode="after")
    def verify_probability_distribution(self) -> PredictionHead:
        if set(self.labels) != set(self.probabilities):
            raise ValueError("prediction head labels and probabilities must match")
        total = sum(self.probabilities.values())
        if any(value < 0 or value > 1 for value in self.probabilities.values()):
            raise ValueError("prediction head probabilities must be in [0, 1]")
        if abs(total - 1.0) > 1e-6:
            raise ValueError("prediction head probabilities must sum to one")
        return self


class PromotionScope(StrictModel):
    """Canonical, frozen applicability boundary for one promoted signal head.

    The registry keeps these components in queryable columns plus a JSON field,
    but the hash is authoritative only when it can be reproduced from this
    normalized contract.  A malformed or inconsistent projection therefore
    fails closed instead of widening the audience for a directional signal.
    """

    scope_type: PromotionScopeType
    asset_type: AssetType
    instrument_class: str = Field(min_length=1, max_length=128)
    canonical_id: str | None = Field(default=None, min_length=3, max_length=512)
    venue: str | None = Field(default=None, min_length=1, max_length=128)
    product_type: str | None = Field(default=None, min_length=1, max_length=64)
    quote_or_settlement_asset: str | None = Field(default=None, min_length=1, max_length=128)
    signal_head: str = Field(min_length=1, max_length=128)
    horizon_code: str = Field(min_length=1, max_length=64)
    scope_parameters: dict[str, str] = Field(default_factory=dict)

    @field_validator(
        "instrument_class",
        "venue",
        "product_type",
        "quote_or_settlement_asset",
        mode="before",
    )
    @classmethod
    def normalize_uppercase_scope_value(cls, value: str | None) -> str | None:
        """Normalize case-insensitive market identifiers before hashing them."""
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError("scope identifiers must be non-empty strings")
        return value.strip().upper()

    @field_validator("canonical_id", "signal_head", "horizon_code", mode="before")
    @classmethod
    def normalize_exact_scope_value(cls, value: str | None) -> str | None:
        """Trim exact identifiers without changing their semantic case."""
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError("scope identifiers must be non-empty strings")
        return value.strip()

    @field_validator("scope_parameters", mode="before")
    @classmethod
    def normalize_scope_parameters(cls, value: object) -> dict[str, str]:
        """Keep only explicit, scalar plugin parameters in deterministic order."""
        if not isinstance(value, Mapping):
            raise ValueError("scope_parameters must be a mapping of strings")

        normalized: dict[str, str] = {}
        for key, parameter in value.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError("scope parameter names must be non-empty strings")
            if not isinstance(parameter, str) or not parameter.strip():
                raise ValueError("scope parameter values must be non-empty strings")
            normalized_key = key.strip()
            if normalized_key == "quote_or_settlement_asset":
                raise ValueError("quote_or_settlement_asset must use its dedicated scope field")
            if normalized_key in normalized:
                raise ValueError("scope parameter names must be unique after normalization")
            normalized[normalized_key] = parameter.strip()
        return dict(sorted(normalized.items()))

    @model_validator(mode="after")
    def validate_scope_shape(self) -> PromotionScope:
        """Reject ambiguous scope modes before a registry key can be trusted."""
        if self.scope_type == "POOLED" and self.canonical_id is not None:
            raise ValueError("POOLED scope must not define canonical_id")
        if self.scope_type == "INSTRUMENT_SPECIFIC" and self.canonical_id is None:
            raise ValueError("INSTRUMENT_SPECIFIC scope requires canonical_id")
        if self.scope_type == "VENUE_PRODUCT":
            if self.canonical_id is not None:
                raise ValueError("VENUE_PRODUCT scope must not define canonical_id")
            if not self.venue or not self.product_type or not self.quote_or_settlement_asset:
                raise ValueError("VENUE_PRODUCT scope requires venue, product_type and quote")
        return self

    def canonical_payload(self) -> dict[str, object]:
        """Return the exact normalized object whose hash identifies this scope."""
        return {
            "scope_type": self.scope_type,
            "asset_type": self.asset_type,
            "instrument_class": self.instrument_class,
            "canonical_id": self.canonical_id,
            "venue": self.venue,
            "product_type": self.product_type,
            "quote_or_settlement_asset": self.quote_or_settlement_asset,
            "signal_head": self.signal_head,
            "horizon_code": self.horizon_code,
            "scope_parameters": self.scope_parameters,
        }

    def scope_key(self) -> str:
        """Return the SHA-256 identifier for the canonical scope payload."""
        encoded = json.dumps(
            self.canonical_payload(),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


class PromotionEvidenceMetrics(BaseModel):
    """The minimum machine-verifiable T2 evidence for one promoted model head.

    ``metrics_json`` remains extensible for research-specific diagnostics, but a
    public directional conclusion must not rely on a registry projection unless
    it supplies this complete common evidence set.
    """

    model_config = ConfigDict(extra="ignore")

    head_spec_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    sample_count: int = Field(ge=0)
    unique_evaluation_days: int = Field(ge=0)
    market_regime_count: int = Field(ge=0)
    walk_forward_train_before_test: bool
    overlap_purged: bool
    embargo_applied: bool
    vintage_data_enforced: bool
    block_length_covers_max_overlap: bool
    brier_score: float = Field(ge=0)
    baseline_brier_score: float = Field(gt=0)
    brier_skill_score: float
    expected_calibration_error: float = Field(ge=0)
    reliability_reviewed: bool
    mean_net_utility: float
    delta_net_utility_ci_lower: float
    tail_risk_approved: bool
    maximum_drawdown_approved: bool
    coverage_approved: bool
    data_failure_rate_approved: bool
    multiple_comparisons_controlled: bool
    forward_shadow_days: int = Field(ge=0)
    all_attempts_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evaluation_artifact_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    model_card_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    drift_report_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    max_instrument_share: float | None = Field(default=None, ge=0, le=1)
    max_eval_sample_share: float | None = Field(default=None, ge=0, le=1)
    max_training_weight: float | None = Field(default=None, ge=0, le=1)
    active_pooled_instrument_count: int | None = Field(default=None, ge=0)
    cross_instrument_extrapolation_reviewed: bool | None = None
    futures_contract_month_count: int | None = Field(default=None, ge=0)
    option_expiry_count: int | None = Field(default=None, ge=0)
    option_strike_count: int | None = Field(default=None, ge=0)
    n_eff: float | None = Field(default=None, ge=0)
    matured_forward_outcomes: int | None = Field(default=None, ge=0)
    oof_interval_80_coverage: float | None = Field(default=None, ge=0, le=1)
    bss_ci95_lower: float | None = None

    @model_validator(mode="after")
    def verify_brier_skill(self) -> PromotionEvidenceMetrics:
        """Reject non-finite or internally inconsistent probability evidence."""
        values = [
            self.brier_score,
            self.baseline_brier_score,
            self.brier_skill_score,
            self.expected_calibration_error,
            self.mean_net_utility,
            self.delta_net_utility_ci_lower,
        ]
        for opt_val in (
            self.max_instrument_share,
            self.max_eval_sample_share,
            self.max_training_weight,
            self.n_eff,
            self.oof_interval_80_coverage,
            self.bss_ci95_lower,
        ):
            if opt_val is not None:
                values.append(opt_val)
        if not all(math.isfinite(value) for value in values):
            raise ValueError("promotion evidence metrics must be finite")
        expected_skill = 1 - (self.brier_score / self.baseline_brier_score)
        if not math.isclose(self.brier_skill_score, expected_skill, rel_tol=1e-6, abs_tol=1e-6):
            raise ValueError("brier_skill_score must match brier_score and baseline_brier_score")
        return self


class BondResearchDetails(StrictModel):
    kind: Literal["BOND"] = "BOND"
    price_basis: Literal["EXECUTABLE", "OFFICIAL_VALUATION", "INDICATIVE"]
    clean_price: Decimal | None = None
    accrued_interest: Decimal | None = None
    dirty_price: Decimal | None = None
    yield_to_maturity: Decimal | None = None
    yield_to_worst: Decimal | None = None
    modified_duration: Decimal | None = None
    convexity: Decimal | None = None
    dv01: Decimal | None = None
    credit_spread_bps: Decimal | None = None
    valuation_reason_code: str | None = None
    liquidity_grade: Literal["HIGH", "MEDIUM", "LOW", "UNKNOWN"] = "UNKNOWN"


class FundResearchDetails(StrictModel):
    kind: Literal["FUND"] = "FUND"
    fund_type: Literal["ETF", "LOF", "OPEN_END", "MONEY_MARKET", "OTHER"]
    benchmark_code: str | None = None
    nav_total_return: Decimal | None = None
    benchmark_total_return: Decimal | None = None
    excess_return: Decimal | None = None
    expense_ratio: Decimal | None = None
    tracking_error: Decimal | None = None
    nav_premium_discount: Decimal | None = None
    style_drift_score: Decimal | None = None
    metrics_reason_code: str | None = None
    liquidity_grade: Literal["HIGH", "MEDIUM", "LOW", "NOT_APPLICABLE", "UNKNOWN"] = "UNKNOWN"


class FuturesResearchDetails(StrictModel):
    kind: Literal["FUTURES"] = "FUTURES"
    contract_code: str
    mapped_from_series: bool = False
    days_to_expiry: int | None = None
    basis: Decimal | None = None
    annualized_carry: Decimal | None = None
    roll_state: Literal["NORMAL", "ROLL_WINDOW", "NEAR_EXPIRY", "UNKNOWN"] = "UNKNOWN"
    margin_ratio: Decimal | None = None
    term_structure_reason_code: str | None = None


class OptionResearchDetails(StrictModel):
    kind: Literal["OPTION"] = "OPTION"
    underlying_view: Literal["BULLISH", "BEARISH", "NEUTRAL", "INDETERMINATE"]
    volatility_view: Literal["VOL_UP", "VOL_DOWN", "NEUTRAL", "INDETERMINATE"]
    contract_edge: Literal["CHEAP", "FAIR", "RICH", "UNKNOWN"]
    pricing_model: Literal["BSM", "BLACK_76", "AMERICAN_BINOMIAL"] | None = None
    market_price: Decimal | None = None
    theoretical_value: Decimal | None = None
    implied_volatility: Decimal | None = None
    implied_volatility_bid: Decimal | None = None
    implied_volatility_ask: Decimal | None = None
    delta: Decimal | None = None
    gamma: Decimal | None = None
    theta: Decimal | None = None
    vega: Decimal | None = None
    rho: Decimal | None = None
    break_even: Decimal | None = None
    max_loss: Decimal | None = None
    pricing_reason_code: str | None = None


class FxResearchDetails(StrictModel):
    kind: Literal["FX"] = "FX"
    base_currency: str
    quote_currency: str
    product_type: Literal["SPOT", "FORWARD", "NDF"]
    quote_kind: Literal["EXECUTABLE_PROXY", "INDICATIVE", "REFERENCE"]
    carry_estimate: Decimal | None = None
    valuation_gap: Decimal | None = None
    liquidity_grade: Literal["MAJOR", "MINOR", "EMERGING", "UNKNOWN"] = "UNKNOWN"


class CryptoResearchDetails(StrictModel):
    kind: Literal["CRYPTO"] = "CRYPTO"
    network: str | None = None
    venue: str | None = None
    product_type: Literal["ASSET", "SPOT", "PERPETUAL", "DELIVERY_FUTURE"]
    quote_currency: str | None = None
    composite_mid: Decimal | None = None
    composite_price_venue_count: int | None = None
    depth_1pct: Decimal | None = None
    stablecoin_depeg_bps: Decimal | None = None
    funding_rate: Decimal | None = None
    basis: Decimal | None = None
    onchain_regime: Literal["EXPANDING", "CONTRACTING", "MIXED", "UNAVAILABLE"] = "UNAVAILABLE"
    venue_risk_grade: Literal["LOW", "MEDIUM", "HIGH", "UNKNOWN"] = "UNKNOWN"
    market_quality_reason_code: str | None = None


class StockResearchDetails(StrictModel):
    kind: Literal["STOCK"] = "STOCK"
    exchange_symbol: str
    market_type: str | None = None
    raw_close_price: Decimal | None = None
    total_return_hfq: Decimal | None = None
    dividend_yield_ttm: Decimal | None = None
    benchmark_code: str | None = None
    excess_return_20: Decimal | None = None
    trading_halted: bool = False
    valuation_reason_code: str | None = None


AssetResearchDetails = Annotated[
    StockResearchDetails
    | BondResearchDetails
    | FundResearchDetails
    | FuturesResearchDetails
    | OptionResearchDetails
    | FxResearchDetails
    | CryptoResearchDetails,
    Field(discriminator="kind"),
]


class EvidenceItem(StrictModel):
    evidence_id: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=255)
    value: str | float | int | Decimal | None = None
    source_id: str | None = None


class ResearchDecision(StrictModel):
    """Canonical opinion persisted as candidate and separately as published output."""

    asset_type: AssetType
    market_view: MarketView
    normalized_direction: NormalizedDirection
    position_context: PositionContext
    horizon_code: str = Field(min_length=1, max_length=64)
    quality_status: QualityStatus
    recommendation: Recommendation = "HOLD"
    actionability: Actionability = "RESEARCH_ONLY"
    trade_intent: TradeIntent = "NONE"
    horizon_spec: HorizonSpec = Field(default_factory=HorizonSpec)
    confidence: float | None = Field(default=None, ge=0, le=1)
    primary_head_code: str | None = None
    prediction_heads: list[PredictionHead] = Field(default_factory=list)
    expected_return: float | None = None
    expected_risk: float | None = None
    reason_codes: list[str] = Field(default_factory=list)
    thesis: list[EvidenceItem] = Field(default_factory=list)
    counter_thesis: list[EvidenceItem] = Field(default_factory=list)
    invalidation_conditions: list[str] = Field(default_factory=list)
    asset_details: AssetResearchDetails | None = None
    execution_disabled: Literal[True] = True

    @model_validator(mode="after")
    def verify_prediction_head_ownership(self) -> ResearchDecision:
        primary_heads = [head for head in self.prediction_heads if head.primary_for_promotion]
        if self.prediction_heads and len(primary_heads) != 1:
            raise ValueError("exactly one prediction head must be primary")
        if self.prediction_heads and self.primary_head_code != primary_heads[0].head_code:
            raise ValueError("primary_head_code must identify the primary prediction head")
        if not self.prediction_heads and self.primary_head_code is not None:
            raise ValueError("primary_head_code requires prediction_heads")
        return self
