"""Locale-aware, EvidenceRegistry-grounded prompt builders for 4-stage multi-agent pipeline (IT209-16)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from app.schemas.asset_research import DisclosureMode, ResearchDecision
from app.services.asset_research.agents.stages import DomainAgentSpec
from app.services.asset_research.evidence_registry import EvidenceRegistry

_LOCALE_NAMES: dict[str, str] = {
    "zh-cn": "简体中文 (zh-CN)",
    "en-us": "English (en-US)",
    "ja-jp": "日本語 (ja-JP)",
    "de-de": "Deutsch (de-DE)",
    "fr-fr": "Français (fr-FR)",
    "it-it": "Italiano (it-IT)",
    "ru-ru": "Русский (ru-RU)",
}

_TIER_MAX_CATALOG_ENTRIES: dict[str, int] = {
    "FAST": 24,
    "STANDARD": 40,
    "DEEP": 72,
}


def resolve_output_language_label(locale: str | None) -> str:
    norm = str(locale or "zh-CN").strip().lower()
    return _LOCALE_NAMES.get(norm, str(locale or "zh-CN"))


def build_compact_evidence_catalog(
    evidence_registry: EvidenceRegistry,
    *,
    depth_tier: str = "FAST",
) -> list[dict[str, Any]]:
    """Export prioritized server-frozen EvidenceRegistry entries sized for the active depth tier."""
    cap = _TIER_MAX_CATALOG_ENTRIES.get(str(depth_tier).upper(), 24)
    primary_items: list[dict[str, Any]] = []
    secondary_quantiles: list[dict[str, Any]] = []

    for fact in evidence_registry.payload.entries.values():
        entry: dict[str, Any] = {
            "evidence_id": fact.evidence_id,
            "kind": fact.evidence_kind,
        }
        if fact.metric_code is not None:
            entry["metric_code"] = fact.metric_code
        if fact.horizon_code is not None:
            entry["horizon_code"] = fact.horizon_code
        if fact.numeric_value is not None:
            entry["value"] = fact.numeric_value
            entry["unit"] = fact.unit
        elif fact.text_value is not None:
            entry["text"] = fact.text_value

        metric_code = fact.metric_code or ""
        is_tail_quantile = any(
            metric_code.endswith(suffix) for suffix in (":p10", ":p25", ":p75", ":p90")
        )
        if is_tail_quantile:
            secondary_quantiles.append(entry)
        else:
            primary_items.append(entry)

    combined = primary_items + secondary_quantiles
    return combined[:cap]


def build_agent_stage_prompt(
    *,
    agent: DomainAgentSpec,
    asset_type: str,
    canonical_id: str,
    depth_tier: str,
    locale: str,
    disclosure_mode: DisclosureMode,
    published_decision: ResearchDecision,
    outline_title_by_id: Mapping[str, str],
    evidence_catalog: Sequence[Mapping[str, Any]],
    prior_stage_notes: Mapping[str, str] | None = None,
    rag_prompt_context: Mapping[str, Any] | None = None,
) -> str:
    """Build a deterministic JSON prompt instructing one domain agent to emit verified sections/notes."""
    target_sections = [
        {"section_id": sec_id, "title": outline_title_by_id.get(sec_id, sec_id)}
        for sec_id in agent.section_ids
    ]
    constraints = [
        '只输出合法 JSON 对象，格式为 {"notes": "...", "sections": [...]}',
        f"叙事语言统一使用：{resolve_output_language_label(locale)}",
        "量化垄断数值铁律：严禁自行生成、外推或微调任何概率、分位数、价格、收益率、bps 或 vol_pts",
        "正文中出现任何定量数值，必须在对应 section.claims 中声明精确匹配的 NumericClaim(claim_id, metric_code, horizon_code, value, unit, canonical_id, evidence_id)，或使用 {{claim:<claim_id>}} 占位符",
        "每个 section.evidence_ids 必须是非空列表，且全部来自给定 evidence_catalog",
        "全链路 execution_disabled=true：严禁输出杠杆建议、自动下单或保本承诺",
    ]
    if disclosure_mode in {"REGION_RESTRICTED", "RESEARCH_DISTRIBUTION_ONLY"}:
        constraints.append(
            "当前处于受限/仅客观分布披露模式：严禁在正文中输出任何买入、卖出、做多、做空等方向性招揽指令词"
        )

    payload: dict[str, Any] = {
        "task": "multi_agent_asset_research_stage",
        "stage_id": agent.stage_id,
        "agent_id": agent.agent_id,
        "role_title": agent.role_title,
        "focus": agent.focus,
        "asset_type": asset_type,
        "canonical_id": canonical_id,
        "depth_tier": depth_tier,
        "locale": locale,
        "disclosure_mode": disclosure_mode,
        "target_sections": target_sections,
        "published_decision_summary": {
            "recommendation": published_decision.recommendation,
            "actionability": published_decision.actionability,
            "trade_intent": published_decision.trade_intent,
            "horizon_code": published_decision.horizon_code,
            "quality_status": published_decision.quality_status,
            "reason_codes": list(published_decision.reason_codes),
            "execution_disabled": True,
        },
        "evidence_catalog": list(evidence_catalog),
        "constraints": constraints,
    }
    if prior_stage_notes:
        payload["prior_stage_notes"] = dict(prior_stage_notes)
    if rag_prompt_context:
        payload["rag_and_scorecard_context"] = dict(rag_prompt_context)
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
