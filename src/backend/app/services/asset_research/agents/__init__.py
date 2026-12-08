"""4-stage parallel domain multi-agent report engine for all 7 asset classes (IT209-16)."""

from __future__ import annotations

from app.services.asset_research.agents.engine import (
    AgentCallTrace,
    DomainMultiAgentEngine,
    MultiAgentRunResult,
)
from app.services.asset_research.agents.stages import (
    AssetLineupSpec,
    DebateStageSpec,
    DepthTierName,
    DepthTierSpec,
    DomainAgentSpec,
    MultiAgentConfigCatalog,
    ResolvedFourStagePlan,
    load_agent_lineup_catalog,
    normalize_depth_tier,
    resolve_four_stage_plan,
)

__all__ = [
    "AgentCallTrace",
    "AssetLineupSpec",
    "DebateStageSpec",
    "DepthTierName",
    "DepthTierSpec",
    "DomainAgentSpec",
    "DomainMultiAgentEngine",
    "MultiAgentConfigCatalog",
    "MultiAgentRunResult",
    "ResolvedFourStagePlan",
    "load_agent_lineup_catalog",
    "normalize_depth_tier",
    "resolve_four_stage_plan",
]
