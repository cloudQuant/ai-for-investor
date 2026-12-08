"""Optional LLM report generation with external EvidenceRegistry and crash-safe budget."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.middleware.metrics import (
    record_asset_research_llm_fallback,
    record_asset_research_llm_tokens,
)
from app.schemas.asset_research import ReportSection
from app.services.ai_observability.budget import (
    AIBudgetExceededError,
    AIBudgetService,
    BudgetReservationReceipt,
)
from app.services.asset_research.citation_verifier import verify_section_citations
from app.services.asset_research.evidence_registry import EvidenceRegistry
from app.services.asset_research.llm_guardrails import (
    LlmBudgetLimits,
    check_token_budget,
)

_DEFAULT_ESTIMATED_USD_PER_1K_TOKENS = Decimal("0.004")


class AssetResearchLlmError(ValueError):
    """Stable error for LLM report generation and citation failures."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class LlmReportRequest:
    """One bounded report-generation request with immutable public inputs."""

    asset_type: str
    canonical_id: str
    published_decision: Mapping[str, Any]
    source_evidence_ids: tuple[str, ...]
    outline: tuple[tuple[str, str], ...]
    model_tier: str = "DEFAULT"
    max_output_tokens: int = 2000


LlmCall = Callable[[str], Awaitable[str]]


def estimate_llm_cost_usd(tokens: int) -> Decimal:
    return (
        (Decimal(max(1, tokens)) / Decimal("1000")) * _DEFAULT_ESTIMATED_USD_PER_1K_TOKENS
    ).quantize(Decimal("0.000001"))


async def generate_llm_report_sections(
    request: LlmReportRequest,
    *,
    call_llm: LlmCall,
    budget_limits: LlmBudgetLimits,
    allowed_evidence_ids: Sequence[str] | None = None,
    evidence_registry: EvidenceRegistry | None = None,
    required_section_ids: Sequence[str] | None = None,
    disclosure_mode: str | None = None,
    budget_service: AIBudgetService | None = None,
    task_id: str | None = None,
    user_id: str | None = None,
    stage_id: str = "single_stage_report",
    agent_id: str = "report_synthesizer",
    attempt_no: int = 1,
) -> list[ReportSection]:
    """Generate and verify LLM report sections against EvidenceRegistry and durable budget."""
    prompt = _build_prompt(request, evidence_registry=evidence_registry)
    prompt_tokens = max(1, len(prompt) // 4)
    reserved_tokens = (
        prompt_tokens + max(256, request.max_output_tokens)
        if budget_service is not None and task_id is not None
        else prompt_tokens
    )
    token_decision = check_token_budget(
        used_tokens=0,
        requested_tokens=prompt_tokens,
        limits=budget_limits,
    )
    if not token_decision.allowed:
        record_asset_research_llm_fallback(
            asset_type=request.asset_type,
            fallback_stage="REPORT",
            reason=token_decision.fallback_reason or "BUDGET",
        )
        raise AssetResearchLlmError("LLM_REPORT_BUDGET_EXCEEDED")

    receipt: BudgetReservationReceipt | None = None
    if budget_service is not None and task_id is not None:
        try:
            receipt = await budget_service.reserve_budget(
                task_id=task_id,
                stage_id=stage_id,
                agent_id=agent_id,
                attempt_no=attempt_no,
                user_id=user_id,
                depth_tier=request.model_tier,
                requested_tokens=min(reserved_tokens, budget_limits.per_task_tokens),
                requested_cost_usd=estimate_llm_cost_usd(
                    min(reserved_tokens, budget_limits.per_task_tokens)
                ),
            )
        except AIBudgetExceededError as exc:
            record_asset_research_llm_fallback(
                asset_type=request.asset_type,
                fallback_stage="REPORT",
                reason="BUDGET",
            )
            raise AssetResearchLlmError("LLM_REPORT_BUDGET_EXCEEDED") from exc

    try:
        if budget_service is not None and receipt is not None:
            await budget_service.mark_provider_dispatched(reservation_id=receipt.reservation_id)
        raw_output = await call_llm(prompt)
    except Exception as exc:
        if budget_service is not None and receipt is not None:
            await budget_service.release_or_conservative_charge(
                reservation_id=receipt.reservation_id
            )
        reason = _fallback_reason(exc)
        record_asset_research_llm_fallback(
            asset_type=request.asset_type,
            fallback_stage="REPORT",
            reason=reason,
        )
        raise AssetResearchLlmError("LLM_REPORT_GENERATION_FAILED") from exc

    actual_tokens = prompt_tokens + max(1, len(raw_output) // 4)
    if budget_service is not None and receipt is not None:
        await budget_service.settle_reservation(
            reservation_id=receipt.reservation_id,
            actual_tokens=actual_tokens,
            actual_cost_usd=estimate_llm_cost_usd(actual_tokens),
        )

    record_asset_research_llm_tokens(
        asset_type=request.asset_type,
        stage="REPORT",
        model_tier=request.model_tier,
        tokens=actual_tokens,
    )
    sections = _parse_sections(raw_output)
    verification = verify_section_citations(
        sections,
        allowed_evidence_ids=allowed_evidence_ids,
        evidence_registry=evidence_registry,
        required_section_ids=required_section_ids,
        disclosure_mode=disclosure_mode,
    )
    if not verification.passed:
        record_asset_research_llm_fallback(
            asset_type=request.asset_type,
            fallback_stage="REPORT",
            reason="OUTPUT_INVALID",
        )
        raise AssetResearchLlmError("REPORT_CITATION_INVALID")
    return sections


def _build_prompt(
    request: LlmReportRequest,
    *,
    evidence_registry: EvidenceRegistry | None = None,
) -> str:
    payload: dict[str, Any] = {
        "task": "generate_public_report_sections",
        "asset_type": request.asset_type,
        "canonical_id": request.canonical_id,
        "published_decision": dict(request.published_decision),
        "source_evidence_ids": request.source_evidence_ids,
        "outline": request.outline,
        "constraints": [
            "只输出 JSON sections",
            "每个 section 必须引用已知 evidence_id",
            "任何定量断言必须通过 claims 绑定精确 evidence_id 与 unit，严禁输出未绑定裸数值",
            "不得改写已发布决策，严禁输出买卖指令词或杠杆建议",
        ],
    }
    if evidence_registry is not None:
        payload["evidence_facts"] = [
            fact.model_dump(mode="json") for fact in evidence_registry.payload.entries.values()
        ]
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _parse_sections(raw_output: str) -> list[ReportSection]:
    try:
        payload = json.loads(raw_output)
    except json.JSONDecodeError as exc:
        raise AssetResearchLlmError("LLM_REPORT_OUTPUT_INVALID") from exc
    sections = payload.get("sections") if isinstance(payload, dict) else None
    if not isinstance(sections, list):
        raise AssetResearchLlmError("LLM_REPORT_OUTPUT_INVALID")
    try:
        return [ReportSection.model_validate(item) for item in sections if isinstance(item, dict)]
    except Exception as exc:
        raise AssetResearchLlmError("LLM_REPORT_OUTPUT_INVALID") from exc


def _fallback_reason(error: BaseException) -> str:
    message = str(error).upper()
    if any(token in message for token in ("429", "RATE_LIMIT")):
        return "RATE_LIMIT"
    if "TIMEOUT" in message:
        return "TIMEOUT"
    return "MODEL_UNAVAILABLE"
