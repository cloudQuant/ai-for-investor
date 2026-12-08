"""Structured NumericClaim formatter, placeholder renderer, and per-chapter degradation merger (IT209-15)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.schemas.asset_research import (
    ClaimRole,
    DisclosureMode,
    EvidenceFactRecord,
    NumericClaim,
    ReportSection,
    SectionDegradationRecord,
)
from app.services.asset_research.citation_verifier import (
    verify_numeric_claim,
    verify_section_citations,
)
from app.services.asset_research.evidence_registry import EvidenceRegistry

_PLACEHOLDER_RE = re.compile(r"\{\{claim:([A-Za-z0-9_.:-]+)\}\}")


def infer_claim_role(fact: EvidenceFactRecord) -> ClaimRole:
    """Classify an EvidenceFactRecord into its canonical NumericClaim role."""
    if fact.evidence_kind == "term_forecast":
        return "PRIMARY_METRIC"
    if fact.evidence_kind == "auxiliary_projection":
        return "AUXILIARY_METRIC"
    if fact.evidence_kind == "observation":
        return "OBSERVATION"
    return "DETAIL"


def build_claim_from_fact(
    fact: EvidenceFactRecord,
    *,
    claim_id: str,
    stage_id: str | None = None,
    agent_id: str | None = None,
    quantile_key: str | None = None,
) -> NumericClaim:
    """Construct a verified NumericClaim directly from a server-frozen EvidenceFactRecord."""
    if fact.metric_code is None or fact.numeric_value is None or fact.unit is None:
        raise ValueError(f"NON_NUMERIC_FACT:{fact.evidence_id}")
    inferred_q = quantile_key
    if inferred_q is None:
        for suffix in ("p10", "p25", "p50", "p75", "p90"):
            if fact.metric_code.endswith(f".{suffix}") or fact.metric_code.endswith(f"_{suffix}"):
                inferred_q = suffix
                break
    return NumericClaim(
        claim_id=claim_id,
        metric_code=fact.metric_code,
        horizon_code=fact.horizon_code,
        value=float(fact.numeric_value),
        unit=fact.unit,
        canonical_id=fact.canonical_id,
        as_of_at=fact.as_of_at,
        evidence_id=fact.evidence_id,
        claim_role=infer_claim_role(fact),
        quantile_key=inferred_q,
        stage_id=stage_id,
        agent_id=agent_id,
    )


def format_verified_claim_value(claim: NumericClaim) -> str:
    """Format a NumericClaim into canonical narrative text guaranteed to match unit-aware prose binding."""
    unit = claim.unit.strip()
    if unit == "ratio":
        return f"{claim.value * 100.0:.2f}%"
    if unit == "percent":
        return f"{claim.value:.2f}%"
    if unit == "bps":
        return f"{claim.value:+.1f} bps"
    if unit == "vol_pts":
        return f"{claim.value:+.2f} vol_pts"
    if unit == "days":
        return f"{int(round(claim.value))}d"
    if unit == "count":
        return f"{claim.value:.1f}"
    if unit == "scalar":
        return f"{claim.value:.4f}"
    return f"{claim.value:.4f} {unit}"


def render_claim_placeholders(
    markdown_template: str,
    *,
    section_id: str,
    claims: Sequence[NumericClaim],
    evidence_registry: EvidenceRegistry,
) -> tuple[str, list[str]]:
    """Replace ``{{claim:<claim_id>}}`` placeholders strictly from EvidenceRegistry-verified claims."""
    claim_by_id: dict[str, NumericClaim] = {}
    errors: list[str] = []
    for claim in claims:
        violations = verify_numeric_claim(
            claim,
            section_id=section_id,
            evidence_registry=evidence_registry,
        )
        if violations:
            errors.extend(violations)
        else:
            claim_by_id[claim.claim_id] = claim

    def _replace(match: re.Match[str]) -> str:
        cid = match.group(1)
        verified = claim_by_id.get(cid)
        if verified is None:
            errors.append(f"{section_id}:{cid}:UNVERIFIED_CLAIM_PLACEHOLDER")
            return match.group(0)
        return format_verified_claim_value(verified)

    rendered = _PLACEHOLDER_RE.sub(_replace, markdown_template)
    return rendered, sorted(set(errors))


@dataclass(frozen=True, slots=True)
class MergedMultiStageReport:
    """Result of chapter-by-chapter multi-stage verification and deterministic fallback."""

    sections: list[ReportSection]
    degradations: list[SectionDegradationRecord]
    verified_agent_section_count: int
    degraded_section_count: int


def merge_multistage_sections_with_fallback(
    *,
    outline: Sequence[tuple[str, str]],
    deterministic_sections: Sequence[ReportSection],
    candidate_sections_by_id: Mapping[str, ReportSection],
    section_provenance: Mapping[str, tuple[str, str]],
    pre_recorded_failures: Mapping[str, SectionDegradationRecord],
    evidence_registry: EvidenceRegistry,
    disclosure_mode: DisclosureMode,
) -> MergedMultiStageReport:
    """Verify each candidate chapter independently against EvidenceRegistry, falling back per chapter."""
    det_by_id = {sec.section_id: sec for sec in deterministic_sections}
    merged: list[ReportSection] = []
    degradations: list[SectionDegradationRecord] = []
    verified_count = 0

    for section_id, _title in outline:
        det_section = det_by_id[section_id]
        stage_id, agent_id = section_provenance.get(
            section_id, ("stage_4_synthesis", "chief_report_synthesizer")
        )
        if section_id in pre_recorded_failures:
            degradations.append(pre_recorded_failures[section_id])
            merged.append(det_section)
            continue

        candidate = candidate_sections_by_id.get(section_id)
        if candidate is None:
            degradations.append(
                SectionDegradationRecord(
                    section_id=section_id,
                    stage_id=stage_id,
                    agent_id=agent_id,
                    degraded=True,
                    fallback_reason_code="AGENT_SECTION_MISSING",
                )
            )
            merged.append(det_section)
            continue

        verdict = verify_section_citations(
            [candidate],
            evidence_registry=evidence_registry,
            required_section_ids=(section_id,),
            disclosure_mode=disclosure_mode,
        )
        if verdict.passed:
            merged.append(candidate)
            verified_count += 1
        else:
            reason = _primary_failure_code(verdict)
            degradations.append(
                SectionDegradationRecord(
                    section_id=section_id,
                    stage_id=stage_id,
                    agent_id=agent_id,
                    degraded=True,
                    fallback_reason_code=reason,
                )
            )
            merged.append(det_section)

    return MergedMultiStageReport(
        sections=merged,
        degradations=degradations,
        verified_agent_section_count=verified_count,
        degraded_section_count=len(degradations),
    )


def _primary_failure_code(verdict: object) -> str:
    if getattr(verdict, "directive_violations", ()):
        return "DIRECTIVE_VIOLATION"
    if getattr(verdict, "claim_violations", ()):
        first = str(verdict.claim_violations[0])  # type: ignore[attr-defined]
        parts = first.split(":")
        return f"CLAIM_INVALID:{parts[2]}" if len(parts) >= 3 else "CLAIM_INVALID"
    if getattr(verdict, "unbound_numeric_sections", ()):
        return "UNBOUND_NARRATIVE_NUMERIC"
    if getattr(verdict, "missing_evidence_ids", ()):
        return "UNKNOWN_EVIDENCE_ID"
    if getattr(verdict, "sections_without_evidence", ()):
        return "SECTION_WITHOUT_EVIDENCE"
    return "SECTION_CITATION_INVALID"
