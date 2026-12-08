"""Report assembly pipeline with external EvidenceRegistry verification, shadow LLM, and 4-stage multi-agent engine."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.models.asset_research import AssetAnalysisReport, AssetAnalysisTask
from app.schemas.asset_research import (
    DisclosureMode,
    InstrumentIdentity,
    RawAssetSnapshot,
    ReportSection,
    ResearchDecision,
)
from app.services.ai_observability.budget import AIBudgetService
from app.services.asset_research.agents.engine import (
    DomainMultiAgentEngine,
    MultiAgentRunResult,
)
from app.services.asset_research.citation_verifier import verify_public_payload
from app.services.asset_research.compliance import (
    AssetResearchCompliancePolicy,
    sanitize_payload_for_disclosure_mode,
)
from app.services.asset_research.data import canonical_json_hash
from app.services.asset_research.evidence_registry import (
    EvidenceRegistry,
    build_evidence_registry,
)
from app.services.asset_research.llm_provider import (
    AssetResearchLlmConfig,
    asset_research_llm_config,
    build_asset_research_llm_call,
)
from app.services.asset_research.llm_report_generator import (
    AssetResearchLlmError,
    LlmCall,
    LlmReportRequest,
    generate_llm_report_sections,
)
from app.services.asset_research.reports import (
    asset_report_outline,
    build_report_payload,
    render_markdown,
)


class ReportAssemblyVerificationError(ValueError):
    """Raised when even the deterministic report payload fails EvidenceRegistry verification."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class AssembledAssetReport:
    """Materialized ORM report record plus shadow/multi-agent diagnostic metadata."""

    report: AssetAnalysisReport
    evidence_registry: EvidenceRegistry
    disclosure_mode: DisclosureMode
    shadow_llm_status: str
    multi_agent_result: MultiAgentRunResult | None = None


async def assemble_verified_asset_report(
    *,
    task: AssetAnalysisTask,
    prediction_id: str,
    identity: InstrumentIdentity,
    raw_snapshot: RawAssetSnapshot,
    published_decision: ResearchDecision,
    deterministic_sections: list[ReportSection],
    compliance_policy: AssetResearchCompliancePolicy,
    budget_service: AIBudgetService | None = None,
    llm_config: AssetResearchLlmConfig | None = None,
    llm_call_override: LlmCall | None = None,
    payload_builder: Any = build_report_payload,
    term_forecasts: list[dict[str, Any]] | None = None,
) -> AssembledAssetReport:
    """Assemble and verify an AssetAnalysisReport with frozen EvidenceRegistry snapshot."""
    disclosure_mode = compliance_policy.disclosure_mode(
        asset_type=identity.asset_type,
        source_manifest=raw_snapshot.source_manifest,
    )
    outline = asset_report_outline(identity.asset_type)
    required_section_ids = tuple(section_id for section_id, _ in outline)
    evidence_registry = build_evidence_registry(
        snapshot=raw_snapshot,
        published_decision=published_decision,
        required_section_ids=required_section_ids,
        disclosure_mode=disclosure_mode,
        jurisdiction_policy_version=compliance_policy.POLICY_VERSION,
        term_forecasts=term_forecasts or (),
    )

    request_options = (task.request_json or {}).get("request_options") or {}
    depth_tier = str(request_options.get("depth_tier") or "FAST").upper()
    if depth_tier not in {"FAST", "STANDARD", "DEEP"}:
        depth_tier = "FAST"
    locale = str(request_options.get("locale") or "zh-CN").strip() or "zh-CN"

    resolved_config = llm_config or asset_research_llm_config(depth_tier=depth_tier)
    llm_call = (
        llm_call_override
        if llm_call_override is not None
        else build_asset_research_llm_call(resolved_config)
    )

    selected_sections = deterministic_sections
    report_version = "v1"
    shadow_llm_status = "DISABLED"
    multi_agent_result: MultiAgentRunResult | None = None
    extra_payload_kwargs: dict[str, Any] = (
        {"term_forecasts": term_forecasts} if term_forecasts is not None else {}
    )

    if llm_call is not None and resolved_config.enabled:
        if budget_service is not None:
            active_budget = budget_service
        elif llm_config is not None:
            from decimal import Decimal

            from app.services.ai_observability.budget import AssetResearchTierBudget

            bl = resolved_config.budget_limits
            tier_lit: Any = depth_tier
            active_budget = AIBudgetService(
                tier_budget_override=AssetResearchTierBudget(
                    depth_tier=tier_lit,
                    per_task_tokens=int(bl.per_task_tokens),
                    per_task_cost_usd=Decimal(str(bl.per_task_cost_usd)),
                    user_daily_tokens=int(bl.daily_tokens),
                    user_daily_cost_usd=Decimal(str(bl.daily_cost_usd)),
                    global_daily_tokens=int(bl.daily_tokens),
                    global_daily_cost_usd=Decimal(str(bl.daily_cost_usd)),
                )
            )
        else:
            active_budget = AIBudgetService()
        attempt_no = max(1, int(task.attempt_count or 1))
        if resolved_config.multi_agent_enabled:
            engine = DomainMultiAgentEngine(budget_service=active_budget)
            multi_agent_result = await engine.run(
                task_id=task.id,
                user_id=task.user_id,
                attempt_no=attempt_no,
                identity=identity,
                published_decision=published_decision,
                deterministic_sections=deterministic_sections,
                evidence_registry=evidence_registry,
                disclosure_mode=disclosure_mode,
                call_llm=llm_call,
                depth_tier=depth_tier,
                locale=locale,
            )
            raw_candidate_payload = payload_builder(
                identity=identity,
                published_decision=published_decision,
                sections=multi_agent_result.sections,
                **extra_payload_kwargs,
            )
            candidate_payload = sanitize_payload_for_disclosure_mode(
                {
                    **raw_candidate_payload,
                    "disclosure_mode": disclosure_mode,
                    "agent_pipeline": multi_agent_result.to_public_metadata(),
                },
                disclosure_mode=disclosure_mode,
            )
            ma_verdict = verify_public_payload(
                candidate_payload,
                evidence_registry=evidence_registry,
                require_external_registry=True,
                required_section_ids=required_section_ids,
                disclosure_mode=disclosure_mode,
            )
            if ma_verdict.passed:
                if resolved_config.public_output_enabled:
                    selected_sections = multi_agent_result.sections
                    report_version = "v2-multi-agent"
                    shadow_llm_status = "PUBLISHED_MULTI_AGENT_VERIFIED"
                else:
                    shadow_llm_status = "SHADOW_MULTI_AGENT_VERIFIED_PUBLIC_DETERMINISTIC"
            else:
                shadow_llm_status = "SHADOW_REJECTED_BY_VERIFIER"
        else:
            llm_request = LlmReportRequest(
                asset_type=identity.asset_type,
                canonical_id=identity.canonical_id,
                published_decision=published_decision.model_dump(mode="json"),
                source_evidence_ids=tuple(sorted(evidence_registry.allowed_evidence_ids)),
                outline=outline,
                model_tier=depth_tier,
                max_output_tokens=resolved_config.max_tokens,
            )
            try:
                llm_sections = await generate_llm_report_sections(
                    llm_request,
                    call_llm=llm_call,
                    budget_limits=resolved_config.budget_limits,
                    evidence_registry=evidence_registry,
                    required_section_ids=required_section_ids,
                    disclosure_mode=disclosure_mode,
                    budget_service=active_budget,
                    task_id=task.id,
                    user_id=task.user_id,
                    attempt_no=attempt_no,
                )
                raw_candidate_payload = payload_builder(
                    identity=identity,
                    published_decision=published_decision,
                    sections=llm_sections,
                    **extra_payload_kwargs,
                )
                candidate_llm_payload = sanitize_payload_for_disclosure_mode(
                    {**raw_candidate_payload, "disclosure_mode": disclosure_mode},
                    disclosure_mode=disclosure_mode,
                )
                llm_verdict = verify_public_payload(
                    candidate_llm_payload,
                    evidence_registry=evidence_registry,
                    require_external_registry=True,
                    required_section_ids=required_section_ids,
                    disclosure_mode=disclosure_mode,
                )
                if llm_verdict.passed:
                    if resolved_config.public_output_enabled:
                        selected_sections = llm_sections
                        report_version = "v2-llm"
                        shadow_llm_status = "PUBLISHED_VERIFIED"
                    else:
                        shadow_llm_status = "SHADOW_VERIFIED_PUBLIC_DETERMINISTIC"
                else:
                    shadow_llm_status = "SHADOW_REJECTED_BY_VERIFIER"
            except AssetResearchLlmError as exc:
                shadow_llm_status = f"FALLBACK:{exc.code}"

    raw_final_payload: dict[str, Any] = payload_builder(
        identity=identity,
        published_decision=published_decision,
        sections=selected_sections,
        **extra_payload_kwargs,
    )
    merged_final: dict[str, Any] = {
        **raw_final_payload,
        "disclosure_mode": disclosure_mode,
    }
    if multi_agent_result is not None and report_version == "v2-multi-agent":
        merged_final["agent_pipeline"] = multi_agent_result.to_public_metadata()
    final_payload = sanitize_payload_for_disclosure_mode(
        merged_final,
        disclosure_mode=disclosure_mode,
    )
    final_verdict = verify_public_payload(
        final_payload,
        evidence_registry=evidence_registry,
        require_external_registry=True,
        required_section_ids=required_section_ids,
        disclosure_mode=disclosure_mode,
    )
    if not final_verdict.passed:
        raise ReportAssemblyVerificationError("REPORT_CITATION_INVALID")

    rendered_markdown = render_markdown(final_payload)
    report = AssetAnalysisReport(
        task_id=task.id,
        prediction_id=prediction_id,
        report_version=report_version,
        report_schema_version="v2",
        sections_json=final_payload,
        rendered_markdown=rendered_markdown,
        content_hash=canonical_json_hash(final_payload),
        evidence_registry_json=evidence_registry.to_json_dict(),
        evidence_registry_hash=evidence_registry.content_hash(),
        canonical_id=identity.canonical_id,
        cutoff_at=raw_snapshot.cutoff_at,
        jurisdiction_policy_version=compliance_policy.POLICY_VERSION,
        disclosure_mode=disclosure_mode,
    )
    return AssembledAssetReport(
        report=report,
        evidence_registry=evidence_registry,
        disclosure_mode=disclosure_mode,
        shadow_llm_status=shadow_llm_status,
        multi_agent_result=multi_agent_result,
    )
