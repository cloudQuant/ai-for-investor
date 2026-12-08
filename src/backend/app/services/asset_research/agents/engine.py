"""4-stage parallel domain multi-agent execution engine with durable crash-safe budget & timeouts (IT209-16)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any

from app.middleware.metrics import (
    record_asset_research_llm_fallback,
    record_asset_research_llm_tokens,
)
from app.schemas.asset_research import (
    DisclosureMode,
    InstrumentIdentity,
    ReportSection,
    ResearchDecision,
    SectionDegradationRecord,
)
from app.services.ai_observability.budget import (
    AIBudgetExceededError,
    AIBudgetService,
    BudgetReservationReceipt,
)
from app.services.asset_research.agents.degradation import (
    ParsedAgentOutput,
    mark_agent_sections_degraded,
    parse_agent_response,
)
from app.services.asset_research.agents.prompts import (
    build_agent_stage_prompt,
    build_compact_evidence_catalog,
)
from app.services.asset_research.agents.stages import (
    DepthTierName,
    DomainAgentSpec,
    ResolvedFourStagePlan,
    resolve_four_stage_plan,
)
from app.services.asset_research.claim_renderer import (
    merge_multistage_sections_with_fallback,
)
from app.services.asset_research.evidence_registry import EvidenceRegistry
from app.services.asset_research.llm_report_generator import (
    LlmCall,
    estimate_llm_cost_usd,
)

CommitInterruptHook = Callable[[str, str], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class AgentCallTrace:
    """Public audit trace for one agent execution (free of candidate signal fields)."""

    stage_id: str
    agent_id: str
    role_title: str
    status: str
    latency_ms: float
    reserved_tokens: int
    actual_tokens: int
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class MultiAgentRunResult:
    """Complete verified output of a 4-stage multi-agent report run."""

    depth_tier: DepthTierName
    locale: str
    sections: list[ReportSection]
    degradations: list[SectionDegradationRecord]
    agent_traces: list[AgentCallTrace]
    debate_summary: dict[str, str]
    verified_agent_section_count: int
    degraded_section_count: int
    total_latency_ms: float
    wall_clock_timed_out: bool = False

    def to_public_metadata(self) -> dict[str, Any]:
        return {
            "pipeline_version": "domain-multi-agent-4stage-v2",
            "depth_tier": self.depth_tier,
            "locale": self.locale,
            "verified_agent_section_count": self.verified_agent_section_count,
            "degraded_section_count": self.degraded_section_count,
            "wall_clock_timed_out": self.wall_clock_timed_out,
            "total_latency_ms": round(self.total_latency_ms, 3),
            "debate_summary": dict(self.debate_summary),
            "degraded_sections": [item.model_dump(mode="json") for item in self.degradations],
            "stages": [
                {
                    "stage_id": tr.stage_id,
                    "agent_id": tr.agent_id,
                    "role_title": tr.role_title,
                    "status": tr.status,
                    "latency_ms": round(tr.latency_ms, 3),
                    "error_code": tr.error_code,
                }
                for tr in self.agent_traces
            ],
        }


class DomainMultiAgentEngine:
    """Executes the 4-stage domain multi-agent DAG for all 7 asset classes."""

    def __init__(
        self,
        *,
        budget_service: AIBudgetService | None = None,
        config_path: Path | None = None,
        wall_clock_timeout_override: float | None = None,
        stage_timeout_override: float | None = None,
        commit_interrupt_hook: CommitInterruptHook | None = None,
    ) -> None:
        self._budget_service = budget_service
        self._config_path = config_path
        self._wall_clock_override = wall_clock_timeout_override
        self._stage_timeout_override = stage_timeout_override
        self._commit_interrupt_hook = commit_interrupt_hook

    async def run(
        self,
        *,
        task_id: str,
        user_id: str | None,
        attempt_no: int = 1,
        identity: InstrumentIdentity,
        published_decision: ResearchDecision,
        deterministic_sections: Sequence[ReportSection],
        evidence_registry: EvidenceRegistry,
        disclosure_mode: DisclosureMode,
        call_llm: LlmCall,
        depth_tier: str = "FAST",
        locale: str = "zh-CN",
        rag_prompt_context: Mapping[str, Any] | None = None,
    ) -> MultiAgentRunResult:
        """Run Stages 1 -> 2 -> 3 -> 4 with parallel stage waves, durable budget, and chapter fallback."""
        started_all = perf_counter()
        plan = resolve_four_stage_plan(
            asset_type=identity.asset_type,
            depth_tier=depth_tier,
            config_path=self._config_path,
        )
        wall_timeout = (
            self._wall_clock_override
            if self._wall_clock_override is not None
            else plan.tier.wall_clock_timeout_seconds
        )
        stage_timeout = (
            self._stage_timeout_override
            if self._stage_timeout_override is not None
            else plan.tier.stage_timeout_seconds
        )
        semaphore = asyncio.Semaphore(plan.tier.provider_concurrency)
        outline_title_by_id = dict(plan.outline)
        evidence_catalog = build_compact_evidence_catalog(
            evidence_registry, depth_tier=plan.tier.depth_tier
        )

        candidate_sections: dict[str, ReportSection] = {}
        pre_failures: dict[str, SectionDegradationRecord] = {}
        traces: list[AgentCallTrace] = []
        prior_notes: dict[str, str] = {}
        debate_summary: dict[str, str] = {}
        wall_clock_timed_out = False

        stage_waves: tuple[tuple[str, tuple[DomainAgentSpec, ...]], ...] = (
            ("stage_1_domain_analysts", plan.stage_1_agents),
            ("stage_2_debate", (plan.stage_2_bull, plan.stage_2_bear)),
            ("stage_3_risk_compliance", plan.stage_3_agents),
            ("stage_4_synthesis", (plan.stage_4_synthesizer,)),
        )

        try:
            async with asyncio.timeout(wall_timeout):
                for stage_name, wave_agents in stage_waves:
                    await self._run_stage_wave(
                        stage_name=stage_name,
                        agents=wave_agents,
                        plan=plan,
                        stage_timeout=stage_timeout,
                        semaphore=semaphore,
                        task_id=task_id,
                        user_id=user_id,
                        attempt_no=attempt_no,
                        identity=identity,
                        published_decision=published_decision,
                        outline_title_by_id=outline_title_by_id,
                        evidence_catalog=evidence_catalog,
                        evidence_registry=evidence_registry,
                        disclosure_mode=disclosure_mode,
                        locale=locale,
                        call_llm=call_llm,
                        prior_notes=prior_notes,
                        rag_prompt_context=rag_prompt_context,
                        debate_summary=debate_summary,
                        candidate_sections=candidate_sections,
                        pre_failures=pre_failures,
                        traces=traces,
                    )
        except TimeoutError:
            wall_clock_timed_out = True
            for _stage_name, wave_agents in stage_waves:
                for ag in wave_agents:
                    for sec_id in ag.section_ids:
                        if sec_id not in candidate_sections and sec_id not in pre_failures:
                            pre_failures[sec_id] = SectionDegradationRecord(
                                section_id=sec_id,
                                stage_id=ag.stage_id,
                                agent_id=ag.agent_id,
                                degraded=True,
                                fallback_reason_code="TASK_WALL_CLOCK_TIMEOUT",
                            )

        merged = merge_multistage_sections_with_fallback(
            outline=plan.outline,
            deterministic_sections=deterministic_sections,
            candidate_sections_by_id=candidate_sections,
            section_provenance=plan.section_provenance,
            pre_recorded_failures=pre_failures,
            evidence_registry=evidence_registry,
            disclosure_mode=disclosure_mode,
        )
        total_ms = (perf_counter() - started_all) * 1000.0
        return MultiAgentRunResult(
            depth_tier=plan.tier.depth_tier,
            locale=locale,
            sections=merged.sections,
            degradations=merged.degradations,
            agent_traces=traces,
            debate_summary=debate_summary,
            verified_agent_section_count=merged.verified_agent_section_count,
            degraded_section_count=merged.degraded_section_count,
            total_latency_ms=total_ms,
            wall_clock_timed_out=wall_clock_timed_out,
        )

    async def _run_stage_wave(
        self,
        *,
        stage_name: str,
        agents: tuple[DomainAgentSpec, ...],
        plan: ResolvedFourStagePlan,
        stage_timeout: float,
        semaphore: asyncio.Semaphore,
        task_id: str,
        user_id: str | None,
        attempt_no: int,
        identity: InstrumentIdentity,
        published_decision: ResearchDecision,
        outline_title_by_id: Mapping[str, str],
        evidence_catalog: Sequence[Mapping[str, Any]],
        evidence_registry: EvidenceRegistry,
        disclosure_mode: DisclosureMode,
        locale: str,
        call_llm: LlmCall,
        prior_notes: dict[str, str],
        rag_prompt_context: Mapping[str, Any] | None,
        debate_summary: dict[str, str],
        candidate_sections: dict[str, ReportSection],
        pre_failures: dict[str, SectionDegradationRecord],
        traces: list[AgentCallTrace],
    ) -> None:
        notes_snapshot = dict(prior_notes)
        tasks = [
            asyncio.create_task(
                self._invoke_single_agent(
                    agent=ag,
                    plan=plan,
                    stage_timeout=stage_timeout,
                    semaphore=semaphore,
                    task_id=task_id,
                    user_id=user_id,
                    attempt_no=attempt_no,
                    identity=identity,
                    published_decision=published_decision,
                    outline_title_by_id=outline_title_by_id,
                    evidence_catalog=evidence_catalog,
                    evidence_registry=evidence_registry,
                    disclosure_mode=disclosure_mode,
                    locale=locale,
                    call_llm=call_llm,
                    prior_notes=notes_snapshot,
                    rag_prompt_context=rag_prompt_context,
                )
            )
            for ag in agents
        ]
        try:
            results = await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            for t in tasks:
                t.cancel()
            await asyncio.shield(asyncio.gather(*tasks, return_exceptions=True))
            raise
        for ag, (parsed, trace) in zip(agents, results, strict=True):
            traces.append(trace)
            if parsed.notes:
                prior_notes[ag.agent_id] = parsed.notes
                if stage_name == "stage_2_debate":
                    debate_summary[ag.agent_id] = parsed.notes
            candidate_sections.update(parsed.sections_by_id)
            pre_failures.update(parsed.section_failures)

    async def _invoke_single_agent(
        self,
        *,
        agent: DomainAgentSpec,
        plan: ResolvedFourStagePlan,
        stage_timeout: float,
        semaphore: asyncio.Semaphore,
        task_id: str,
        user_id: str | None,
        attempt_no: int,
        identity: InstrumentIdentity,
        published_decision: ResearchDecision,
        outline_title_by_id: Mapping[str, str],
        evidence_catalog: Sequence[Mapping[str, Any]],
        evidence_registry: EvidenceRegistry,
        disclosure_mode: DisclosureMode,
        locale: str,
        call_llm: LlmCall,
        prior_notes: Mapping[str, str],
        rag_prompt_context: Mapping[str, Any] | None = None,
    ) -> tuple[ParsedAgentOutput, AgentCallTrace]:
        t0 = perf_counter()
        prompt = build_agent_stage_prompt(
            agent=agent,
            asset_type=identity.asset_type,
            canonical_id=identity.canonical_id,
            depth_tier=plan.tier.depth_tier,
            locale=locale,
            disclosure_mode=disclosure_mode,
            published_decision=published_decision,
            outline_title_by_id=outline_title_by_id,
            evidence_catalog=evidence_catalog,
            prior_stage_notes=prior_notes,
            rag_prompt_context=rag_prompt_context,
        )
        prompt_tokens = max(1, len(prompt) // 4)
        reserved_tokens = prompt_tokens + plan.tier.max_output_tokens_per_agent
        receipt: BudgetReservationReceipt | None = None

        if self._budget_service is not None:
            try:
                receipt = await self._budget_service.reserve_budget(
                    task_id=task_id,
                    stage_id=agent.stage_id,
                    agent_id=agent.agent_id,
                    attempt_no=attempt_no,
                    user_id=user_id,
                    depth_tier=plan.tier.depth_tier,
                    requested_tokens=reserved_tokens,
                    requested_cost_usd=estimate_llm_cost_usd(reserved_tokens),
                )
            except AIBudgetExceededError:
                record_asset_research_llm_fallback(
                    asset_type=identity.asset_type,
                    fallback_stage=agent.stage_id,
                    reason="BUDGET",
                )
                return (
                    ParsedAgentOutput(
                        agent_id=agent.agent_id,
                        stage_id=agent.stage_id,
                        notes="",
                        sections_by_id={},
                        section_failures=mark_agent_sections_degraded(
                            agent, reason_code="BUDGET_EXCEEDED"
                        ),
                    ),
                    AgentCallTrace(
                        stage_id=agent.stage_id,
                        agent_id=agent.agent_id,
                        role_title=agent.role_title,
                        status="DEGRADED",
                        latency_ms=(perf_counter() - t0) * 1000.0,
                        reserved_tokens=0,
                        actual_tokens=0,
                        error_code="BUDGET_EXCEEDED",
                    ),
                )

        try:
            async with semaphore:
                if self._budget_service is not None and receipt is not None:
                    await self._budget_service.mark_provider_dispatched(
                        reservation_id=receipt.reservation_id
                    )
                async with asyncio.timeout(stage_timeout):
                    raw_output = await call_llm(prompt)
        except asyncio.CancelledError:
            if self._budget_service is not None and receipt is not None:
                await asyncio.shield(
                    self._budget_service.release_or_conservative_charge(
                        reservation_id=receipt.reservation_id
                    )
                )
            raise
        except TimeoutError:
            if self._budget_service is not None and receipt is not None:
                await self._budget_service.release_or_conservative_charge(
                    reservation_id=receipt.reservation_id
                )
            record_asset_research_llm_fallback(
                asset_type=identity.asset_type,
                fallback_stage=agent.stage_id,
                reason="TIMEOUT",
            )
            return (
                ParsedAgentOutput(
                    agent_id=agent.agent_id,
                    stage_id=agent.stage_id,
                    notes="",
                    sections_by_id={},
                    section_failures=mark_agent_sections_degraded(
                        agent, reason_code="STAGE_TIMEOUT"
                    ),
                ),
                AgentCallTrace(
                    stage_id=agent.stage_id,
                    agent_id=agent.agent_id,
                    role_title=agent.role_title,
                    status="DEGRADED",
                    latency_ms=(perf_counter() - t0) * 1000.0,
                    reserved_tokens=reserved_tokens,
                    actual_tokens=0,
                    error_code="STAGE_TIMEOUT",
                ),
            )
        except Exception as exc:
            if self._budget_service is not None and receipt is not None:
                await self._budget_service.release_or_conservative_charge(
                    reservation_id=receipt.reservation_id
                )
            record_asset_research_llm_fallback(
                asset_type=identity.asset_type,
                fallback_stage=agent.stage_id,
                reason="MODEL_UNAVAILABLE",
            )
            return (
                ParsedAgentOutput(
                    agent_id=agent.agent_id,
                    stage_id=agent.stage_id,
                    notes="",
                    sections_by_id={},
                    section_failures=mark_agent_sections_degraded(
                        agent, reason_code=f"PROVIDER_ERROR:{type(exc).__name__}"
                    ),
                ),
                AgentCallTrace(
                    stage_id=agent.stage_id,
                    agent_id=agent.agent_id,
                    role_title=agent.role_title,
                    status="DEGRADED",
                    latency_ms=(perf_counter() - t0) * 1000.0,
                    reserved_tokens=reserved_tokens,
                    actual_tokens=0,
                    error_code=type(exc).__name__,
                ),
            )

        actual_tokens = prompt_tokens + max(1, len(raw_output) // 4)
        if self._commit_interrupt_hook is not None:
            await self._commit_interrupt_hook(agent.stage_id, agent.agent_id)
        if self._budget_service is not None and receipt is not None:
            await self._budget_service.settle_reservation(
                reservation_id=receipt.reservation_id,
                actual_tokens=actual_tokens,
                actual_cost_usd=estimate_llm_cost_usd(actual_tokens),
            )
        record_asset_research_llm_tokens(
            asset_type=identity.asset_type,
            stage=agent.stage_id,
            model_tier=plan.tier.depth_tier,
            tokens=actual_tokens,
        )
        parsed = parse_agent_response(
            raw_output,
            agent=agent,
            outline_title_by_id=outline_title_by_id,
            evidence_registry=evidence_registry,
        )
        status = "DEGRADED" if parsed.section_failures else "SUCCEEDED"
        return (
            parsed,
            AgentCallTrace(
                stage_id=agent.stage_id,
                agent_id=agent.agent_id,
                role_title=agent.role_title,
                status=status,
                latency_ms=(perf_counter() - t0) * 1000.0,
                reserved_tokens=reserved_tokens,
                actual_tokens=actual_tokens,
                error_code=(
                    next(iter(parsed.section_failures.values())).fallback_reason_code
                    if parsed.section_failures
                    else None
                ),
            ),
        )
