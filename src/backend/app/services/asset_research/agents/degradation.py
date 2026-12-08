"""Agent output parser and chapter-level degradation helpers for 4-stage multi-agent engine (IT209-16)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass

from app.schemas.asset_research import ReportSection, SectionDegradationRecord
from app.services.asset_research.agents.stages import DomainAgentSpec
from app.services.asset_research.claim_renderer import render_claim_placeholders
from app.services.asset_research.evidence_registry import EvidenceRegistry


@dataclass(frozen=True, slots=True)
class ParsedAgentOutput:
    """Validated structural output from one domain agent invocation."""

    agent_id: str
    stage_id: str
    notes: str
    sections_by_id: dict[str, ReportSection]
    section_failures: dict[str, SectionDegradationRecord]


def mark_agent_sections_degraded(
    agent: DomainAgentSpec,
    *,
    reason_code: str,
) -> dict[str, SectionDegradationRecord]:
    """Create SectionDegradationRecord entries for all chapters owned by a failed agent."""
    return {
        sec_id: SectionDegradationRecord(
            section_id=sec_id,
            stage_id=agent.stage_id,
            agent_id=agent.agent_id,
            degraded=True,
            fallback_reason_code=reason_code,
        )
        for sec_id in agent.section_ids
    }


def parse_agent_response(
    raw_output: str,
    *,
    agent: DomainAgentSpec,
    outline_title_by_id: Mapping[str, str],
    evidence_registry: EvidenceRegistry,
) -> ParsedAgentOutput:
    """Parse one agent's JSON response, resolving ``{{claim:...}}`` placeholders safely."""
    try:
        payload = json.loads(raw_output)
    except json.JSONDecodeError:
        return ParsedAgentOutput(
            agent_id=agent.agent_id,
            stage_id=agent.stage_id,
            notes="",
            sections_by_id={},
            section_failures=mark_agent_sections_degraded(agent, reason_code="OUTPUT_JSON_INVALID"),
        )

    if not isinstance(payload, Mapping):
        return ParsedAgentOutput(
            agent_id=agent.agent_id,
            stage_id=agent.stage_id,
            notes="",
            sections_by_id={},
            section_failures=mark_agent_sections_degraded(
                agent, reason_code="OUTPUT_SCHEMA_INVALID"
            ),
        )

    notes = str(payload.get("notes") or "").strip()[:2000]
    raw_sections = payload.get("sections")
    if not agent.section_ids:
        return ParsedAgentOutput(
            agent_id=agent.agent_id,
            stage_id=agent.stage_id,
            notes=notes,
            sections_by_id={},
            section_failures={},
        )

    if not isinstance(raw_sections, list):
        return ParsedAgentOutput(
            agent_id=agent.agent_id,
            stage_id=agent.stage_id,
            notes=notes,
            sections_by_id={},
            section_failures=mark_agent_sections_degraded(
                agent, reason_code="OUTPUT_SECTIONS_MISSING"
            ),
        )

    allowed_owned = set(agent.section_ids)
    sections_by_id: dict[str, ReportSection] = {}
    failures: dict[str, SectionDegradationRecord] = {}

    for item in raw_sections:
        if not isinstance(item, Mapping):
            continue
        sec_id = str(item.get("section_id") or "").strip()
        if not sec_id or sec_id not in allowed_owned:
            continue
        item_dict = dict(item)
        if not item_dict.get("title"):
            item_dict["title"] = outline_title_by_id.get(sec_id, sec_id)
        try:
            sec = ReportSection.model_validate(item_dict)
        except Exception:
            failures[sec_id] = SectionDegradationRecord(
                section_id=sec_id,
                stage_id=agent.stage_id,
                agent_id=agent.agent_id,
                degraded=True,
                fallback_reason_code="SECTION_SCHEMA_INVALID",
            )
            continue

        if "{{claim:" in sec.markdown:
            rendered_md, placeholder_errors = render_claim_placeholders(
                sec.markdown,
                section_id=sec_id,
                claims=sec.claims,
                evidence_registry=evidence_registry,
            )
            if placeholder_errors:
                failures[sec_id] = SectionDegradationRecord(
                    section_id=sec_id,
                    stage_id=agent.stage_id,
                    agent_id=agent.agent_id,
                    degraded=True,
                    fallback_reason_code="CLAIM_PLACEHOLDER_INVALID",
                )
                continue
            sec = sec.model_copy(update={"markdown": rendered_md})
        sections_by_id[sec_id] = sec

    for expected_id in agent.section_ids:
        if expected_id not in sections_by_id and expected_id not in failures:
            failures[expected_id] = SectionDegradationRecord(
                section_id=expected_id,
                stage_id=agent.stage_id,
                agent_id=agent.agent_id,
                degraded=True,
                fallback_reason_code="AGENT_SECTION_MISSING",
            )

    return ParsedAgentOutput(
        agent_id=agent.agent_id,
        stage_id=agent.stage_id,
        notes=notes,
        sections_by_id=sections_by_id,
        section_failures=failures,
    )
