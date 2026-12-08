"""4-stage domain multi-agent lineup loader and coverage planner for 7 asset classes (IT209-16)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml

from app.services.asset_research.reports import asset_report_outline

DepthTierName = Literal["FAST", "STANDARD", "DEEP"]
StageId = Literal[
    "stage_1_domain_analysts",
    "stage_2_debate",
    "stage_3_risk_compliance",
    "stage_4_synthesis",
]

DEFAULT_AGENTS_CONFIG_PATH = (
    Path(__file__).resolve().parents[6] / "config" / "asset_research_agents.yaml"
)


@dataclass(frozen=True, slots=True)
class DepthTierSpec:
    """Timeout, concurrency, and active agent count profile for one research depth."""

    depth_tier: DepthTierName
    wall_clock_timeout_seconds: float
    stage_timeout_seconds: float
    provider_concurrency: int
    max_stage1_analysts: int
    max_stage3_officers: int
    max_output_tokens_per_agent: int


@dataclass(frozen=True, slots=True)
class DomainAgentSpec:
    """One domain specialist, debater, risk officer, or chief synthesizer."""

    agent_id: str
    stage_id: StageId
    role_title: str
    focus: str
    section_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DebateStageSpec:
    """Adversarial bull vs bear debate configuration for Stage 2."""

    bull_agent_id: str
    bear_agent_id: str
    debate_section_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AssetLineupSpec:
    """Complete 4-stage agent lineup for one asset class."""

    asset_type: str
    stage_1_analysts: tuple[DomainAgentSpec, ...]
    stage_2_debate: DebateStageSpec
    stage_3_officers: tuple[DomainAgentSpec, ...]
    stage_4_synthesizer: DomainAgentSpec


@dataclass(frozen=True, slots=True)
class ResolvedFourStagePlan:
    """Tier-adjusted 4-stage execution plan covering 100% of an asset's report outline."""

    asset_type: str
    tier: DepthTierSpec
    outline: tuple[tuple[str, str], ...]
    stage_1_agents: tuple[DomainAgentSpec, ...]
    stage_2_bull: DomainAgentSpec
    stage_2_bear: DomainAgentSpec
    stage_3_agents: tuple[DomainAgentSpec, ...]
    stage_4_synthesizer: DomainAgentSpec
    section_provenance: dict[str, tuple[str, str]]


@dataclass(frozen=True, slots=True)
class MultiAgentConfigCatalog:
    """Parsed and validated multi-agent configuration across all 7 assets and 3 tiers."""

    schema_version: str
    tiers: dict[DepthTierName, DepthTierSpec]
    assets: dict[str, AssetLineupSpec]


def normalize_depth_tier(raw: str | None) -> DepthTierName:
    upper = str(raw or "FAST").strip().upper()
    if upper == "DEEP":
        return "DEEP"
    if upper == "STANDARD":
        return "STANDARD"
    return "FAST"


@lru_cache(maxsize=4)
def load_agent_lineup_catalog(config_path: str | None = None) -> MultiAgentConfigCatalog:
    """Load and validate ``config/asset_research_agents.yaml`` against 7-asset report outlines."""
    path = Path(config_path) if config_path else DEFAULT_AGENTS_CONFIG_PATH
    raw_data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    schema_version = str(raw_data.get("schema_version") or "")
    if schema_version != "asset-research-agents-v2":
        raise ValueError(f"INVALID_AGENT_CONFIG_VERSION:{schema_version}")

    raw_tiers = raw_data.get("depth_tiers") or {}
    tiers: dict[DepthTierName, DepthTierSpec] = {}
    for tier_name in ("FAST", "STANDARD", "DEEP"):
        t_cfg = raw_tiers[tier_name]
        tiers[tier_name] = DepthTierSpec(
            depth_tier=tier_name,
            wall_clock_timeout_seconds=float(t_cfg["wall_clock_timeout_seconds"]),
            stage_timeout_seconds=float(t_cfg["stage_timeout_seconds"]),
            provider_concurrency=max(1, int(t_cfg["provider_concurrency"])),
            max_stage1_analysts=max(1, int(t_cfg["max_stage1_analysts"])),
            max_stage3_officers=max(1, int(t_cfg["max_stage3_officers"])),
            max_output_tokens_per_agent=max(256, int(t_cfg["max_output_tokens_per_agent"])),
        )

    raw_assets = raw_data.get("assets") or {}
    assets: dict[str, AssetLineupSpec] = {}
    for asset_type in ("stock", "bond", "fund", "futures", "option", "fx", "crypto"):
        if asset_type not in raw_assets:
            raise ValueError(f"MISSING_ASSET_AGENT_LINEUP:{asset_type}")
        a_cfg = raw_assets[asset_type]
        outline_ids = {sec_id for sec_id, _ in asset_report_outline(asset_type)}

        s1 = tuple(
            DomainAgentSpec(
                agent_id=str(item["agent_id"]),
                stage_id="stage_1_domain_analysts",
                role_title=str(item["role_title"]),
                focus=str(item.get("focus") or item["role_title"]),
                section_ids=tuple(str(s) for s in (item.get("section_ids") or ())),
            )
            for item in a_cfg["stage_1_domain_analysts"]
        )
        d_cfg = a_cfg["stage_2_debate"]
        s2 = DebateStageSpec(
            bull_agent_id=str(d_cfg["bull_agent_id"]),
            bear_agent_id=str(d_cfg["bear_agent_id"]),
            debate_section_ids=tuple(str(s) for s in (d_cfg.get("debate_section_ids") or ())),
        )
        s3 = tuple(
            DomainAgentSpec(
                agent_id=str(item["agent_id"]),
                stage_id="stage_3_risk_compliance",
                role_title=str(item["role_title"]),
                focus=str(item.get("focus") or item["role_title"]),
                section_ids=tuple(str(s) for s in (item.get("section_ids") or ())),
            )
            for item in a_cfg["stage_3_risk_compliance"]
        )
        syn_cfg = a_cfg["stage_4_synthesis"]
        s4 = DomainAgentSpec(
            agent_id=str(syn_cfg["agent_id"]),
            stage_id="stage_4_synthesis",
            role_title=str(syn_cfg["role_title"]),
            focus=str(syn_cfg.get("focus") or syn_cfg["role_title"]),
            section_ids=tuple(str(s) for s in (syn_cfg.get("section_ids") or ())),
        )

        # Validate DEEP tier full coverage without unknown or duplicate section IDs
        claimed: list[str] = [
            *(sec for ag in s1 for sec in ag.section_ids),
            *s2.debate_section_ids,
            *(sec for ag in s3 for sec in ag.section_ids),
            *s4.section_ids,
        ]
        if len(claimed) != len(set(claimed)):
            raise ValueError(f"DUPLICATE_AGENT_SECTION_OWNERSHIP:{asset_type}")
        if set(claimed) != outline_ids:
            missing = sorted(outline_ids - set(claimed))
            extra = sorted(set(claimed) - outline_ids)
            raise ValueError(
                f"OUTLINE_COVERAGE_MISMATCH:{asset_type}:missing={missing}:extra={extra}"
            )

        assets[asset_type] = AssetLineupSpec(
            asset_type=asset_type,
            stage_1_analysts=s1,
            stage_2_debate=s2,
            stage_3_officers=s3,
            stage_4_synthesizer=s4,
        )

    return MultiAgentConfigCatalog(
        schema_version=schema_version,
        tiers=tiers,
        assets=assets,
    )


def resolve_four_stage_plan(
    *,
    asset_type: str,
    depth_tier: str = "FAST",
    config_path: Path | None = None,
) -> ResolvedFourStagePlan:
    """Build the 4-stage execution plan for one asset and research depth tier."""
    catalog = load_agent_lineup_catalog(str(config_path) if config_path else None)
    norm_tier = normalize_depth_tier(depth_tier)
    tier = catalog.tiers[norm_tier]
    lineup = catalog.assets[asset_type]
    outline = asset_report_outline(asset_type)

    active_s1 = lineup.stage_1_analysts[: tier.max_stage1_analysts]
    active_s3 = lineup.stage_3_officers[: tier.max_stage3_officers]

    bull_agent = DomainAgentSpec(
        agent_id=lineup.stage_2_debate.bull_agent_id,
        stage_id="stage_2_debate",
        role_title="多方证据研究员",
        focus="基于阶段一领域分析归纳上行催化与正向证据，严禁编造数值或输出买卖指令",
        section_ids=(),
    )
    bear_agent = DomainAgentSpec(
        agent_id=lineup.stage_2_debate.bear_agent_id,
        stage_id="stage_2_debate",
        role_title="空方反证与失效条件研究员",
        focus="基于阶段一领域分析归纳下行风险、反方证据与假设失效条件",
        section_ids=lineup.stage_2_debate.debate_section_ids,
    )

    provenance: dict[str, tuple[str, str]] = {}
    for ag in (*active_s1, bear_agent, *active_s3):
        for sec_id in ag.section_ids:
            provenance[sec_id] = (ag.stage_id, ag.agent_id)

    # Synthesizer owns its declared sections plus any outline chapters omitted in FAST/STANDARD
    synth_sections: list[str] = list(lineup.stage_4_synthesizer.section_ids)
    for sec_id, _title in outline:
        if sec_id not in provenance and sec_id not in synth_sections:
            synth_sections.append(sec_id)
    for sec_id in synth_sections:
        provenance[sec_id] = ("stage_4_synthesis", lineup.stage_4_synthesizer.agent_id)

    active_s4 = DomainAgentSpec(
        agent_id=lineup.stage_4_synthesizer.agent_id,
        stage_id="stage_4_synthesis",
        role_title=lineup.stage_4_synthesizer.role_title,
        focus=lineup.stage_4_synthesizer.focus,
        section_ids=tuple(synth_sections),
    )

    return ResolvedFourStagePlan(
        asset_type=asset_type,
        tier=tier,
        outline=outline,
        stage_1_agents=active_s1,
        stage_2_bull=bull_agent,
        stage_2_bear=bear_agent,
        stage_3_agents=active_s3,
        stage_4_synthesizer=active_s4,
        section_provenance=provenance,
    )
