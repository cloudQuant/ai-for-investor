"""Shared literal aliases and base StrictModel for asset research contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

AssetType = Literal["stock", "bond", "fund", "futures", "option", "fx", "crypto"]
PublicAssetType = Literal["stock", "bond", "fund", "futures", "option", "fx", "crypto"]
HorizonCode = Literal["1d", "7d", "30d", "90d", "180d", "365d"]
IdentityLevel = Literal["ASSET", "PRODUCT", "CONTRACT", "SERIES"]
PositionContext = Literal["FLAT", "LONG", "SHORT", "UNKNOWN"]
MarketView = Literal["BULLISH", "BEARISH", "NEUTRAL", "INDETERMINATE"]
NormalizedDirection = Literal["LONG", "SHORT", "NEUTRAL", "INDETERMINATE"]
Recommendation = Literal["BUY", "SELL", "HOLD", "AVOID"]
Actionability = Literal["ACTIONABLE", "RESEARCH_ONLY", "INSUFFICIENT_DATA", "REGION_RESTRICTED"]
TradeIntent = Literal["OPEN", "ADD", "REDUCE", "CLOSE", "KEEP", "NONE"]
QualityStatus = Literal["ELIGIBLE", "DEGRADED", "REJECTED"]
TaskStatus = Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED"]
RunStatus = Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED"]
OutcomeStatus = Literal["PENDING", "PARTIAL", "SCORED", "UNSCORABLE"]
MaturityReason = Literal[
    "HORIZON_REACHED",
    "EXPIRY",
    "EXPIRY_CAPPED",
    "MATURITY",
    "CALL",
    "REDEMPTION",
    "ROLL",
    "DELISTING",
    "LIQUIDATION",
    "EXERCISE",
]
DisclosureTier = Literal[
    "INSUFFICIENT_DATA",
    "SCENARIO_CONE_ONLY",
    "BASELINE_UNCALIBRATED",
    "LOW_POWER_RESEARCH",
    "OOF_CALIBRATED",
    "OOF_SKILLFUL_PENDING_SHADOW",
    "PROMOTED_SKILLFUL",
]
PublicDisclosureTier = Literal[
    DisclosureTier,
    "REGION_RESTRICTED",
]
HeadLineage = Literal["v2_stable", "v1_legacy_cutoff_bound"]
OwnerScope = Literal["USER", "PUBLIC_SHADOW", "ADMIN_EVAL"]
VisibleOwnerScope = Literal["USER", "PUBLIC_SHADOW"]
ScheduleManifestOwnerScope = Literal["PUBLIC_SHADOW", "ADMIN_EVAL"]
ScheduleManifestStatus = Literal["ACTIVE", "RETIRED"]
PromotionScopeType = Literal["POOLED", "INSTRUMENT_SPECIFIC", "VENUE_PRODUCT"]
ModelStatus = Literal[
    "DRAFT",
    "INELIGIBLE",
    "CANDIDATE_UNVERIFIED",
    "SHADOW",
    "SHADOW_ONLY",
    "SHADOW_QUALIFYING",
    "PROMOTED",
    "SUSPENDED",
    "RETIRED",
]


class StrictModel(BaseModel):
    """Reject unversioned or misspelled API fields at every domain boundary."""

    model_config = ConfigDict(extra="forbid", use_enum_values=True)
