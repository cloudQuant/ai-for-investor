"""Server-frozen EvidenceRegistry for deterministic external report verification."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from typing import Any

from app.schemas.asset_research import (
    DisclosureMode,
    EvidenceFactRecord,
    EvidenceRegistryPayload,
    RawAssetSnapshot,
    ResearchDecision,
)
from app.services.asset_research.data import canonical_json_hash


def content_addressed_evidence_id(
    evidence_kind: str, snapshot_content_hash: str, payload: Mapping[str, Any]
) -> str:
    """Return a stable public evidence key without exposing raw source fields."""
    canonical_payload = json.dumps(
        {
            "evidence_kind": evidence_kind,
            "snapshot_content_hash": snapshot_content_hash,
            "payload": dict(payload),
        },
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
        default=str,
    )
    return f"{evidence_kind}:{sha256(canonical_payload.encode('utf-8')).hexdigest()}"


def infer_detail_unit(field_name: str, *, default_currency: str | None) -> str:
    """Infer a canonical unit string for scalar asset detail fields."""
    lowered = field_name.lower()
    if lowered.endswith(("_bps", "_bp")) or "depeg_bps" in lowered or "spread_bps" in lowered:
        return "bps"
    if lowered.endswith("_vol_pts") or "iv_change" in lowered:
        return "vol_pts"
    if lowered.endswith(("_days", "_day")):
        return "days"
    if lowered.endswith(("_count", "_num")):
        return "count"
    if any(
        lowered.endswith(suffix)
        for suffix in (
            "_ratio",
            "_rate",
            "_return",
            "_yield",
            "_ytm",
            "_ytw",
            "_volatility",
            "_iv",
            "_pct",
            "_probability",
        )
    ):
        return "ratio"
    if any(
        lowered.endswith(suffix)
        for suffix in ("_price", "_nav", "_strike", "_settlement", "_close")
    ):
        return (default_currency or "price").strip() or "price"
    return "scalar"


def _finite_float(raw: object) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if math.isfinite(val) else None
    if isinstance(raw, str) and raw.strip():
        try:
            val = float(raw)
        except ValueError:
            return None
        return val if math.isfinite(val) else None
    return None


@dataclass(frozen=True, slots=True)
class EvidenceRegistry:
    """Immutable server-built registry of verifiable facts for one report."""

    payload: EvidenceRegistryPayload

    @property
    def allowed_evidence_ids(self) -> frozenset[str]:
        return frozenset(self.payload.entries.keys())

    def get(self, evidence_id: str) -> EvidenceFactRecord | None:
        return self.payload.entries.get(evidence_id)

    def find_fact(
        self,
        *,
        metric_code: str,
        horizon_code: str | None = None,
        unit: str | None = None,
        require_numeric: bool = True,
    ) -> EvidenceFactRecord | None:
        """Locate a unique registered fact by metric, horizon, and optional unit."""
        for fact in self.payload.entries.values():
            if require_numeric and fact.numeric_value is None:
                continue
            if fact.metric_code != metric_code:
                continue
            if fact.horizon_code != horizon_code:
                continue
            if unit is not None and fact.unit != unit:
                continue
            return fact
        return None

    def numeric_facts(self, *, horizon_code: str | None = None) -> list[EvidenceFactRecord]:
        """Return all registered numeric facts, optionally filtered by horizon."""
        results = [
            fact
            for fact in self.payload.entries.values()
            if fact.numeric_value is not None and fact.metric_code is not None
        ]
        if horizon_code is not None:
            results = [fact for fact in results if fact.horizon_code == horizon_code]
        return sorted(results, key=lambda f: (f.horizon_code or "", f.metric_code or ""))

    def to_json_dict(self) -> dict[str, Any]:
        return self.payload.model_dump(mode="json")

    def content_hash(self) -> str:
        return canonical_json_hash(self.to_json_dict())

    @classmethod
    def from_json_dict(cls, raw: Mapping[str, Any]) -> EvidenceRegistry:
        return cls(payload=EvidenceRegistryPayload.model_validate(dict(raw)))


def _register_numeric_fact(
    entries: dict[str, EvidenceFactRecord],
    *,
    evidence_kind: str,
    snapshot_hash: str,
    canonical_id: str,
    as_of_at: datetime,
    metric_code: str,
    horizon_code: str | None,
    value: float,
    unit: str,
) -> None:
    ev_id = content_addressed_evidence_id(
        evidence_kind,
        snapshot_hash,
        {
            "metric_code": metric_code,
            "horizon_code": horizon_code,
            "unit": unit,
            "value": round(value, 10),
        },
    )
    entries[ev_id] = EvidenceFactRecord(
        evidence_id=ev_id,
        evidence_kind=evidence_kind,
        canonical_id=canonical_id,
        as_of_at=as_of_at,
        metric_code=metric_code,
        horizon_code=horizon_code,
        numeric_value=value,
        unit=unit,
        source_snapshot_hash=snapshot_hash,
    )


def _register_term_forecast_facts(
    entries: dict[str, EvidenceFactRecord],
    *,
    term_forecasts: Sequence[Mapping[str, Any] | Any],
    snapshot_hash: str,
    canonical_id: str,
    cutoff_at: datetime,
    default_currency: str | None,
    disclosure_mode: DisclosureMode,
) -> None:
    if disclosure_mode == "REGION_RESTRICTED":
        return

    for raw_tf in term_forecasts:
        tf: Mapping[str, Any] = (
            raw_tf.model_dump(mode="json")
            if hasattr(raw_tf, "model_dump")
            else (raw_tf if isinstance(raw_tf, Mapping) else {})
        )
        h_code = str(tf.get("horizon_code") or "").strip()
        primary_code = str(tf.get("primary_metric_code") or "").strip()
        if not h_code or not primary_code:
            continue

        price_unit = str(tf.get("currency") or default_currency or "price").strip() or "price"
        for prob_field in (
            "up_probability",
            "flat_probability",
            "down_probability",
            "gross_up_probability",
            "neutral_band_tau",
            "cost_rate_assumed",
        ):
            num_val = _finite_float(tf.get(prob_field))
            if num_val is not None:
                _register_numeric_fact(
                    entries,
                    evidence_kind="term_forecast",
                    snapshot_hash=snapshot_hash,
                    canonical_id=canonical_id,
                    as_of_at=cutoff_at,
                    metric_code=f"{primary_code}.{prob_field}",
                    horizon_code=h_code,
                    value=num_val,
                    unit="ratio",
                )

        neff_val = _finite_float(tf.get("n_eff"))
        if neff_val is not None:
            _register_numeric_fact(
                entries,
                evidence_kind="term_forecast",
                snapshot_hash=snapshot_hash,
                canonical_id=canonical_id,
                as_of_at=cutoff_at,
                metric_code=f"{primary_code}.n_eff",
                horizon_code=h_code,
                value=neff_val,
                unit="count",
            )

        base_ref = _finite_float(tf.get("base_reference_value"))
        if base_ref is not None:
            _register_numeric_fact(
                entries,
                evidence_kind="term_forecast",
                snapshot_hash=snapshot_hash,
                canonical_id=canonical_id,
                as_of_at=cutoff_at,
                metric_code=f"{primary_code}.base_reference_value",
                horizon_code=h_code,
                value=base_ref,
                unit=price_unit,
            )

        ret_quantiles = tf.get("return_quantiles")
        if isinstance(ret_quantiles, Mapping):
            for q_key, raw_q in sorted(ret_quantiles.items()):
                q_val = _finite_float(raw_q)
                if q_val is None:
                    continue
                _register_numeric_fact(
                    entries,
                    evidence_kind="term_forecast",
                    snapshot_hash=snapshot_hash,
                    canonical_id=canonical_id,
                    as_of_at=cutoff_at,
                    metric_code=f"{primary_code}.return_{q_key}",
                    horizon_code=h_code,
                    value=q_val,
                    unit="ratio",
                )
                if q_key == "p50":
                    _register_numeric_fact(
                        entries,
                        evidence_kind="term_forecast",
                        snapshot_hash=snapshot_hash,
                        canonical_id=canonical_id,
                        as_of_at=cutoff_at,
                        metric_code=primary_code,
                        horizon_code=h_code,
                        value=q_val,
                        unit="ratio",
                    )

        price_quantiles = tf.get("price_quantiles")
        if isinstance(price_quantiles, Mapping):
            for q_key, raw_pq in sorted(price_quantiles.items()):
                pq_val = _finite_float(raw_pq)
                if pq_val is None:
                    continue
                _register_numeric_fact(
                    entries,
                    evidence_kind="term_forecast",
                    snapshot_hash=snapshot_hash,
                    canonical_id=canonical_id,
                    as_of_at=cutoff_at,
                    metric_code=f"{primary_code}.price_{q_key}",
                    horizon_code=h_code,
                    value=pq_val,
                    unit=price_unit,
                )

        aux_items = tf.get("auxiliary_projections")
        if isinstance(aux_items, Sequence) and not isinstance(aux_items, (str, bytes)):
            for raw_aux in aux_items:
                aux: Mapping[str, Any] = (
                    raw_aux.model_dump(mode="json")
                    if hasattr(raw_aux, "model_dump")
                    else (raw_aux if isinstance(raw_aux, Mapping) else {})
                )
                aux_code = str(aux.get("metric_code") or "").strip()
                aux_unit = str(aux.get("unit") or "").strip()
                if not aux_code or not aux_unit:
                    continue
                pt_est = _finite_float(aux.get("point_estimate"))
                if pt_est is not None:
                    _register_numeric_fact(
                        entries,
                        evidence_kind="auxiliary_projection",
                        snapshot_hash=snapshot_hash,
                        canonical_id=canonical_id,
                        as_of_at=cutoff_at,
                        metric_code=aux_code,
                        horizon_code=h_code,
                        value=pt_est,
                        unit=aux_unit,
                    )
                    _register_numeric_fact(
                        entries,
                        evidence_kind="auxiliary_projection",
                        snapshot_hash=snapshot_hash,
                        canonical_id=canonical_id,
                        as_of_at=cutoff_at,
                        metric_code=f"{aux_code}.point_estimate",
                        horizon_code=h_code,
                        value=pt_est,
                        unit=aux_unit,
                    )
                aux_q = aux.get("quantiles")
                if isinstance(aux_q, Mapping):
                    for q_key, raw_aq in sorted(aux_q.items()):
                        aq_val = _finite_float(raw_aq)
                        if aq_val is None:
                            continue
                        _register_numeric_fact(
                            entries,
                            evidence_kind="auxiliary_projection",
                            snapshot_hash=snapshot_hash,
                            canonical_id=canonical_id,
                            as_of_at=cutoff_at,
                            metric_code=f"{aux_code}.{q_key}",
                            horizon_code=h_code,
                            value=aq_val,
                            unit=aux_unit,
                        )


def build_evidence_registry(
    *,
    snapshot: RawAssetSnapshot,
    published_decision: ResearchDecision,
    required_section_ids: Sequence[str] = (),
    disclosure_mode: DisclosureMode = "STANDARD_PUBLIC",
    jurisdiction_policy_version: str = "asset-research-compliance-v2",
    term_forecasts: Sequence[Mapping[str, Any] | Any] = (),
    extra_facts: Sequence[EvidenceFactRecord] = (),
) -> EvidenceRegistry:
    """Construct the immutable EvidenceRegistry from PIT snapshot, decision, and 6-horizon forecasts."""
    entries: dict[str, EvidenceFactRecord] = {}
    canonical_id = snapshot.identity.canonical_id
    asset_type = snapshot.identity.asset_type
    cutoff_at = snapshot.cutoff_at
    snapshot_hash = snapshot.content_hash
    currency = snapshot.identity.currency

    source = snapshot.source_manifest
    source_id = str(source.get("source_id") or source.get("provider") or "未登记来源")
    source_ev_id = content_addressed_evidence_id(
        "source_snapshot", snapshot_hash, {"source_id": source_id}
    )
    entries[source_ev_id] = EvidenceFactRecord(
        evidence_id=source_ev_id,
        evidence_kind="source_snapshot",
        canonical_id=canonical_id,
        as_of_at=cutoff_at,
        text_value=source_id,
        source_snapshot_hash=snapshot_hash,
    )

    decision_dump = published_decision.model_dump(mode="json")
    decision_ev_id = content_addressed_evidence_id(
        "published_decision", snapshot_hash, decision_dump
    )
    entries[decision_ev_id] = EvidenceFactRecord(
        evidence_id=decision_ev_id,
        evidence_kind="published_decision",
        canonical_id=canonical_id,
        as_of_at=cutoff_at,
        horizon_code=published_decision.horizon_code,
        text_value=published_decision.recommendation,
        source_snapshot_hash=snapshot_hash,
    )

    quality_ev_id = content_addressed_evidence_id(
        "quality", snapshot_hash, {"reason_codes": published_decision.reason_codes}
    )
    entries[quality_ev_id] = EvidenceFactRecord(
        evidence_id=quality_ev_id,
        evidence_kind="quality",
        canonical_id=canonical_id,
        as_of_at=cutoff_at,
        text_value=";".join(published_decision.reason_codes),
        source_snapshot_hash=snapshot_hash,
    )

    details = (
        published_decision.asset_details.model_dump(mode="json")
        if published_decision.asset_details is not None
        else {}
    )
    for key, value in sorted(details.items()):
        if key == "kind" or value is None or isinstance(value, (dict, list)):
            continue
        if not isinstance(value, (str, int, float, bool)):
            continue
        detail_ev_id = content_addressed_evidence_id(
            "detail", snapshot_hash, {"field": key, "value": value}
        )
        num_detail = _finite_float(value) if not isinstance(value, str) else None
        if num_detail is not None:
            entries[detail_ev_id] = EvidenceFactRecord(
                evidence_id=detail_ev_id,
                evidence_kind="detail",
                canonical_id=canonical_id,
                as_of_at=cutoff_at,
                metric_code=f"{asset_type}.{key}",
                horizon_code=published_decision.horizon_code,
                numeric_value=num_detail,
                unit=infer_detail_unit(key, default_currency=currency),
                source_snapshot_hash=snapshot_hash,
            )
        else:
            entries[detail_ev_id] = EvidenceFactRecord(
                evidence_id=detail_ev_id,
                evidence_kind="detail",
                canonical_id=canonical_id,
                as_of_at=cutoff_at,
                metric_code=f"{asset_type}.{key}",
                horizon_code=published_decision.horizon_code,
                text_value=str(value),
                source_snapshot_hash=snapshot_hash,
            )

    for obs_key, obs in sorted(snapshot.observations.items()):
        val = obs.value
        if (
            isinstance(val, (int, float))
            and not isinstance(val, bool)
            and math.isfinite(float(val))
        ):
            obs_ev_id = content_addressed_evidence_id(
                "observation",
                snapshot_hash,
                {"field": obs_key, "value": float(val)},
            )
            entries[obs_ev_id] = EvidenceFactRecord(
                evidence_id=obs_ev_id,
                evidence_kind="observation",
                canonical_id=canonical_id,
                as_of_at=obs.observed_at or cutoff_at,
                metric_code=obs_key if "." in obs_key else f"{asset_type}.{obs_key}",
                horizon_code=None,
                numeric_value=float(val),
                unit=infer_detail_unit(obs_key, default_currency=currency),
                source_snapshot_hash=snapshot_hash,
            )

    if term_forecasts:
        _register_term_forecast_facts(
            entries,
            term_forecasts=term_forecasts,
            snapshot_hash=snapshot_hash,
            canonical_id=canonical_id,
            cutoff_at=cutoff_at,
            default_currency=currency,
            disclosure_mode=disclosure_mode,
        )

    for extra in extra_facts:
        entries[extra.evidence_id] = extra

    return EvidenceRegistry(
        payload=EvidenceRegistryPayload(
            canonical_id=canonical_id,
            asset_type=asset_type,
            cutoff_at=cutoff_at,
            source_snapshot_hash=snapshot_hash,
            disclosure_mode=disclosure_mode,
            jurisdiction_policy_version=jurisdiction_policy_version,
            required_section_ids=list(required_section_ids),
            entries=entries,
        )
    )
