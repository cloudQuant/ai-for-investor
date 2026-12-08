"""Fail-closed jurisdiction policy and field-level disclosure sanitization."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from app.config import get_settings
from app.schemas.asset_research_parts.claims import DisclosureMode

_MAINLAND_CHINA_JURISDICTIONS = frozenset({"CN", "CHINA", "MAINLAND_CHINA"})
_DIRECTIONAL_ASSET_TYPES = frozenset({"fx", "crypto"})
_TERM_FORECAST_PROBABILITY_KEYS = (
    "up_probability",
    "flat_probability",
    "down_probability",
    "gross_up_probability",
)
_TERM_FORECAST_DICT_KEYS = ("return_quantiles", "price_quantiles")
_TERM_FORECAST_LIST_KEYS = ("metric_projections", "auxiliary_projections")
_TERM_FORECAST_SCALAR_KEYS = (*_TERM_FORECAST_PROBABILITY_KEYS, "quantiles", "point_estimate")


def _normalize_jurisdiction(value: object) -> str:
    """Normalize a configured jurisdiction without accepting a client value."""
    return str(value or "").strip().upper().replace("-", "_").replace(" ", "_")


@dataclass(frozen=True, slots=True)
class AssetResearchCompliancePolicy:
    """Resolve the server-owned jurisdiction gate for sensitive asset classes."""

    operator_jurisdiction: str
    directional_fx_crypto_enabled: bool
    restricted_distribution_view_approved: bool = False

    POLICY_VERSION = "asset-research-compliance-v2"

    @classmethod
    def from_runtime_settings(cls) -> AssetResearchCompliancePolicy:
        """Build the immutable process-level policy from typed server settings."""
        settings = get_settings()
        return cls(
            operator_jurisdiction=settings.ASSET_RESEARCH_OPERATOR_JURISDICTION,
            directional_fx_crypto_enabled=settings.ASSET_RESEARCH_DIRECTIONAL_FX_CRYPTO_ENABLED,
            restricted_distribution_view_approved=(
                settings.ASSET_RESEARCH_RESTRICTED_DISTRIBUTION_VIEW_APPROVED
            ),
        )

    def is_region_restricted(
        self, *, asset_type: str, source_manifest: Mapping[str, object]
    ) -> bool:
        """Return whether directional conclusions must be region restricted."""
        if asset_type not in _DIRECTIONAL_ASSET_TYPES:
            return False
        operator_jurisdiction = _normalize_jurisdiction(self.operator_jurisdiction)
        if operator_jurisdiction in _MAINLAND_CHINA_JURISDICTIONS:
            return True
        if not self.directional_fx_crypto_enabled:
            return True
        allowed = self._source_jurisdictions(source_manifest)
        return not allowed or (operator_jurisdiction not in allowed and "GLOBAL" not in allowed)

    def disclosure_mode(
        self, *, asset_type: str, source_manifest: Mapping[str, object]
    ) -> DisclosureMode:
        """Return the field-level public disclosure mode under ADR-209-02."""
        if not self.is_region_restricted(asset_type=asset_type, source_manifest=source_manifest):
            return "STANDARD_PUBLIC"
        if self.restricted_distribution_view_approved:
            return "RESEARCH_DISTRIBUTION_ONLY"
        return "REGION_RESTRICTED"

    def frozen_context(self, *, source_manifest: Mapping[str, object]) -> dict[str, object]:
        """Return the policy facts that must participate in prediction identity."""
        context: dict[str, object] = {
            "operator_jurisdiction": _normalize_jurisdiction(self.operator_jurisdiction),
            "directional_fx_crypto_enabled": self.directional_fx_crypto_enabled,
            "source_jurisdictions": sorted(self._source_jurisdictions(source_manifest)),
        }
        if self.restricted_distribution_view_approved:
            context["restricted_distribution_view_approved"] = True
        return context

    @staticmethod
    def _source_jurisdictions(source_manifest: Mapping[str, object]) -> set[str]:
        raw_jurisdictions = source_manifest.get("jurisdictions")
        if isinstance(raw_jurisdictions, str):
            allowed = {_normalize_jurisdiction(raw_jurisdictions)}
        elif isinstance(raw_jurisdictions, (list, tuple, set, frozenset)):
            allowed = {_normalize_jurisdiction(value) for value in raw_jurisdictions}
        else:
            allowed = set()
        allowed.discard("")
        return allowed


def _redact_term_forecasts_for_restricted(raw_forecasts: object) -> list[dict[str, Any]]:
    if not isinstance(raw_forecasts, list):
        return []
    sanitized: list[dict[str, Any]] = []
    for item in raw_forecasts:
        if not isinstance(item, Mapping):
            continue
        entry = dict(deepcopy(item))
        for key in _TERM_FORECAST_SCALAR_KEYS:
            if key in entry:
                entry[key] = None
        for key in _TERM_FORECAST_DICT_KEYS:
            if key in entry:
                entry[key] = {} if isinstance(entry[key], Mapping) else None
        for key in _TERM_FORECAST_LIST_KEYS:
            if key in entry:
                entry[key] = []
        if "direction" in entry:
            entry["direction"] = "INDETERMINATE"
        if "normalized_direction" in entry:
            entry["normalized_direction"] = "INDETERMINATE"
        entry["disclosure_tier"] = "REGION_RESTRICTED"
        sanitized.append(entry)
    return sanitized


def sanitize_decision_for_disclosure_mode(
    decision: Mapping[str, Any], *, disclosure_mode: str | None
) -> dict[str, Any]:
    """Enforce identical decision field visibility across API, export, and KB publication."""
    clean = dict(deepcopy(decision))
    clean["execution_disabled"] = True
    if disclosure_mode == "REGION_RESTRICTED":
        clean.update(
            {
                "market_view": "INDETERMINATE",
                "normalized_direction": "INDETERMINATE",
                "recommendation": "AVOID",
                "actionability": "REGION_RESTRICTED",
                "trade_intent": "NONE",
                "confidence": None,
                "prediction_heads": [],
                "primary_head_code": None,
            }
        )
        if "term_forecasts" in clean:
            clean["term_forecasts"] = _redact_term_forecasts_for_restricted(
                clean.get("term_forecasts")
            )
    elif disclosure_mode == "RESEARCH_DISTRIBUTION_ONLY":
        clean.update(
            {
                "market_view": "INDETERMINATE",
                "normalized_direction": "INDETERMINATE",
                "recommendation": "HOLD",
                "actionability": "RESEARCH_ONLY",
                "trade_intent": "NONE",
                "confidence": None,
                "prediction_heads": [],
                "primary_head_code": None,
            }
        )
    return clean


def sanitize_payload_for_disclosure_mode(
    payload: Mapping[str, Any], *, disclosure_mode: str | None
) -> dict[str, Any]:
    """Enforce identical report payload field visibility across API, export, and KB publish."""
    clean = dict(deepcopy(payload))
    clean.pop("candidate_decision", None)
    clean.pop("candidate_decision_json", None)
    clean.pop("_shadow_llm_audit", None)
    effective_mode = disclosure_mode or clean.get("disclosure_mode")
    effective_mode_str = str(effective_mode) if isinstance(effective_mode, str) else None

    published = clean.get("published_decision")
    if isinstance(published, Mapping):
        clean["published_decision"] = sanitize_decision_for_disclosure_mode(
            published, disclosure_mode=effective_mode_str
        )

    if effective_mode_str == "REGION_RESTRICTED" and "term_forecasts" in clean:
        clean["term_forecasts"] = _redact_term_forecasts_for_restricted(clean.get("term_forecasts"))
    return clean
