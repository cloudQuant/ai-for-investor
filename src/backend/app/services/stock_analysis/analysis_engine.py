"""AI-backed stock analysis stage generation with module trimming, DAG parallelism, and locale support (IT209-16)."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.ai_call_log import AICallLog
from app.schemas.ai_observability import AICallStatus
from app.services.ai_observability.budget import AIBudgetService
from app.services.ai_observability.cost_calculator import calculate_estimated_cost_usd
from app.services.ai_observability.logger import hash_prompt
from app.services.ai_router.preferences import AIModelPreferenceService, ResolvedAIModelPreference
from app.services.ai_router.router import AIChatRouter, ChatCompletionResponse, get_ai_chat_router
from app.services.stock_analysis.signal import StockSignalExtractor

_BudgetChecker = Callable[..., Awaitable[None]]


@dataclass(frozen=True)
class StockAnalysisStageSpec:
    """Prompt metadata for one clean-room compatible analysis stage."""

    stage_id: str
    output_key: str
    title: str
    role_instruction: str
    dependencies: tuple[str, ...] = ()
    module_group: str = "core"


_STAGES: tuple[StockAnalysisStageSpec, ...] = (
    StockAnalysisStageSpec(
        "market",
        "market_report",
        "市场/技术分析师",
        "从行情、历史价格和技术因子出发，生成市场与技术分析报告。",
        module_group="market",
    ),
    StockAnalysisStageSpec(
        "sentiment",
        "sentiment_report",
        "社媒情绪分析师",
        "从情绪样本和信息不足风险出发，生成社媒情绪分析报告；样本不足时明确 degraded。",
        module_group="sentiment",
    ),
    StockAnalysisStageSpec(
        "news",
        "news_report",
        "新闻分析师",
        "从新闻条目、事件冲击和持续性出发，生成新闻分析报告。",
        module_group="news",
    ),
    StockAnalysisStageSpec(
        "fundamentals",
        "fundamentals_report",
        "基本面分析师",
        "从公司信息、财务、行业和可比标的出发，生成基本面分析报告。",
        module_group="fundamentals",
    ),
    StockAnalysisStageSpec(
        "bull_researcher",
        "bull_researcher",
        "多头研究员",
        "基于分析师报告提炼买入或增持论据，但不得承诺收益。",
        ("market_report", "sentiment_report", "news_report", "fundamentals_report"),
    ),
    StockAnalysisStageSpec(
        "bear_researcher",
        "bear_researcher",
        "空头研究员",
        "基于分析师报告提炼卖出、减持或观望论据，强调数据和执行风险。",
        ("market_report", "sentiment_report", "news_report", "fundamentals_report"),
    ),
    StockAnalysisStageSpec(
        "research_manager",
        "research_team_decision",
        "研究经理",
        "综合多空观点，给出研究团队结论和投资计划。",
        ("bull_researcher", "bear_researcher"),
    ),
    StockAnalysisStageSpec(
        "trader",
        "trader_investment_plan",
        "交易员",
        "把研究团队结论转成可执行交易计划，包含方向、触发条件和风控。",
        ("investment_plan", "market_report", "fundamentals_report", "news_report"),
    ),
    StockAnalysisStageSpec(
        "risky_analyst",
        "risky_analyst",
        "激进风险分析师",
        "从机会优先角度评估交易员计划，但必须注明可能承受的波动。",
        ("trader_investment_plan",),
        module_group="risk",
    ),
    StockAnalysisStageSpec(
        "safe_analyst",
        "safe_analyst",
        "保守风险分析师",
        "从资本保护角度评估交易员计划，强调仓位、止损和不可交易条件。",
        ("trader_investment_plan",),
        module_group="risk",
    ),
    StockAnalysisStageSpec(
        "neutral_analyst",
        "neutral_analyst",
        "中性风险分析师",
        "从风险收益平衡角度评估交易员计划，给出继续观察或执行的条件。",
        ("trader_investment_plan",),
        module_group="risk",
    ),
    StockAnalysisStageSpec(
        "risk_manager",
        "risk_management_decision",
        "风险经理",
        "综合三类风险观点，形成风险管理结论。",
        ("risky_analyst", "safe_analyst", "neutral_analyst", "trader_investment_plan"),
        module_group="risk",
    ),
    StockAnalysisStageSpec(
        "final_trade_decision",
        "final_trade_decision",
        "最终交易决策",
        "输出最终交易决策，必须包含最终交易建议、目标价位、置信度和风险评分。",
        ("risk_management_decision", "trader_investment_plan"),
    ),
)

_MODULE_ALIASES: dict[str, str] = {
    "market": "market",
    "technical": "market",
    "technicals": "market",
    "social": "sentiment",
    "sentiment": "sentiment",
    "news": "news",
    "fundamental": "fundamentals",
    "fundamentals": "fundamentals",
    "risk": "risk",
}

_LOCALE_OUTPUT_INSTRUCTIONS: dict[str, tuple[str, str]] = {
    "zh-cn": ("中文", "- 使用中文，长度控制在 250-500 字。"),
    "en-us": ("English", "- Write in English (150-350 words)."),
    "ja-jp": ("日本語", "- 日本語で記述し、250〜500文字程度にまとめること。"),
    "de-de": ("Deutsch", "- Auf Deutsch verfassen (150-350 Wörter)."),
    "fr-fr": ("Français", "- Rédiger en français (150-350 mots)."),
    "it-it": ("Italiano", "- Scrivere in italiano (150-350 parole)."),
    "ru-ru": ("Русский", "- Писать на русском языке (150-350 слов)."),
}


def select_stock_stage_waves(
    selected_modules: Sequence[str],
) -> tuple[tuple[StockAnalysisStageSpec, ...], ...]:
    """Prune unselected optional analyst/risk stages and group remaining stages into parallel DAG waves."""
    normalized = {
        _MODULE_ALIASES[token]
        for raw in selected_modules
        if (token := str(raw or "").strip().lower()) in _MODULE_ALIASES
    }
    include_all = not normalized
    by_id = {st.stage_id: st for st in _STAGES}

    wave_1 = tuple(
        by_id[sid]
        for sid in ("market", "sentiment", "news", "fundamentals")
        if include_all or by_id[sid].module_group in normalized
    )
    if not wave_1:
        wave_1 = (by_id["market"],)

    waves: list[tuple[StockAnalysisStageSpec, ...]] = [
        wave_1,
        (by_id["bull_researcher"], by_id["bear_researcher"]),
        (by_id["research_manager"],),
        (by_id["trader"],),
    ]
    if include_all or "risk" in normalized:
        waves.append((by_id["risky_analyst"], by_id["safe_analyst"], by_id["neutral_analyst"]))
        waves.append((by_id["risk_manager"],))
    waves.append((by_id["final_trade_decision"],))
    return tuple(waves)


class StockAnalysisEngine:
    """Generate compatible stage text with module trimming, DAG wave concurrency, and locale support."""

    TEMPLATE_VERSION = "v2"

    def __init__(
        self,
        db: AsyncSession,
        *,
        ai_router: AIChatRouter | None = None,
        model_preference_service: AIModelPreferenceService | None = None,
        budget_checker: _BudgetChecker | None = None,
        settings: Any | None = None,
        max_concurrency: int = 4,
    ) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.ai_router = ai_router or get_ai_chat_router()
        self.model_preference_service = model_preference_service or AIModelPreferenceService()
        self.budget_checker = budget_checker or AIBudgetService().ensure_budget_available
        self.signal_extractor = StockSignalExtractor()
        self.max_concurrency = max(1, int(max_concurrency))

    async def can_generate(self, *, user_id: str | None, model_id: str | None = None) -> bool:
        if not bool(getattr(self.settings, "AI_CHAT_ENABLED", False)):
            return False
        preference = self.model_preference_service.resolve_model_key(model_id)
        if preference is None:
            preference = await self.model_preference_service.resolve_for_user(user_id)
        if preference is not None:
            return preference.configured
        return bool(
            str(getattr(self.settings, "AI_CHAT_BASE_URL", "") or "").strip()
            and str(getattr(self.settings, "AI_CHAT_API_KEY", "") or "").strip()
            and str(getattr(self.settings, "AI_CHAT_MODEL", "") or "").strip()
        )

    async def enhance(
        self,
        *,
        task_id: str,
        user_id: str,
        model_id: str | None,
        symbol: str,
        market_type: str,
        research_depth: str,
        selected_modules: list[str],
        snapshot: dict[str, Any],
        pipeline_output: dict[str, Any],
        locale: str | None = None,
    ) -> dict[str, Any]:
        output = dict(pipeline_output)
        effective_locale = str(locale or snapshot.get("locale") or "zh-CN").strip() or "zh-CN"
        preference = self.model_preference_service.resolve_model_key(model_id)
        if preference is None:
            preference = await self.model_preference_service.resolve_for_user(user_id)
        stage_results: list[dict[str, Any]] = []
        source_context = self._source_context(snapshot)
        waves = select_stock_stage_waves(selected_modules)
        semaphore = asyncio.Semaphore(self.max_concurrency)

        for wave in waves:
            prompts = [
                self._build_prompt(
                    stage=stage,
                    symbol=symbol,
                    market_type=market_type,
                    research_depth=research_depth,
                    selected_modules=selected_modules,
                    source_context=source_context,
                    output=output,
                    locale=effective_locale,
                )
                for stage in wave
            ]
            # Check budget once per stage sequentially before concurrent HTTP calls so AsyncSession stays single-task
            budget_failed: dict[str, BaseException] = {}
            for stage in wave:
                try:
                    await self.budget_checker(user_id=user_id)
                except Exception as exc:
                    budget_failed[stage.stage_id] = exc

            wave_outcomes = await asyncio.gather(
                *(
                    self._call_stage_network(
                        stage=stage,
                        prompt=prompt,
                        user_id=user_id,
                        task_id=task_id,
                        preference=preference,
                        locale=effective_locale,
                        semaphore=semaphore,
                        pre_error=budget_failed.get(stage.stage_id),
                    )
                    for stage, prompt in zip(wave, prompts, strict=True)
                )
            )
            timed_out = False
            for stage, (result, log_entry) in zip(wave, wave_outcomes, strict=True):
                self.db.add(log_entry)
                stage_results.append(result)
                if result.get("status") == "success" and result.get("content"):
                    output[stage.output_key] = str(result["content"]).strip()
                    if stage.output_key == "research_team_decision":
                        output["investment_plan"] = output[stage.output_key]
                if result.get("error_code") == "TimeoutError":
                    timed_out = True
            if timed_out:
                break

        authoritative_decision = output.get("structured_signal_decision")
        if isinstance(authoritative_decision, dict) and authoritative_decision.get("action"):
            output["decision"] = dict(authoritative_decision)
        else:
            output["decision"] = self.signal_extractor.extract(
                str(output.get("final_trade_decision") or ""),
                symbol=symbol,
                reference_price=self._structured_reference_price(snapshot),
            )
        output["ai_stage_generation"] = {
            "enabled": True,
            "locale": effective_locale,
            "degraded": any(result.get("status") == "failed" for result in stage_results),
            "template_version": self.TEMPLATE_VERSION,
            "stages": stage_results,
        }
        return output

    async def _call_stage_network(
        self,
        *,
        stage: StockAnalysisStageSpec,
        prompt: str,
        user_id: str,
        task_id: str,
        preference: ResolvedAIModelPreference | None,
        locale: str,
        semaphore: asyncio.Semaphore,
        pre_error: BaseException | None = None,
    ) -> tuple[dict[str, Any], AICallLog]:
        lang_label, _ = _LOCALE_OUTPUT_INSTRUCTIONS.get(
            locale.lower(), _LOCALE_OUTPUT_INSTRUCTIONS["zh-cn"]
        )
        prompt_digest = hash_prompt(prompt)
        messages = [
            {
                "role": "system",
                "content": (
                    f"你是 ai-for-investor 的原生股票分析引擎。"
                    f"你按兼容阶段职责生成{lang_label}研究文本，"
                    "但不得复制或引用外部分析项目源码。"
                    "所有结论仅供研究参考，不构成投资建议。"
                ),
            },
            {"role": "user", "content": prompt},
        ]
        started = time.perf_counter()
        if pre_error is not None:
            log = self._build_log_entry(
                stage=stage,
                user_id=user_id,
                request_id=task_id,
                prompt_hash=prompt_digest,
                status=AICallStatus.FAILED,
                response=None,
                latency_ms=int((time.perf_counter() - started) * 1000),
                error=pre_error,
                preference=preference,
            )
            return (
                {
                    "stage": stage.stage_id,
                    "status": "failed",
                    "error_code": type(pre_error).__name__,
                    "message": str(pre_error)[:300],
                },
                log,
            )

        try:
            async with semaphore:
                response = await self.ai_router.chat_completion(
                    messages=messages,
                    model=preference.model if preference else str(self.settings.AI_CHAT_MODEL),
                    provider=preference.provider if preference else "openai_compatible",
                    base_url=preference.base_url
                    if preference
                    else str(self.settings.AI_CHAT_BASE_URL),
                    api_key=preference.api_key
                    if preference
                    else str(self.settings.AI_CHAT_API_KEY),
                    timeout=float(getattr(self.settings, "AI_CHAT_TIMEOUT", 60.0) or 60.0),
                    temperature=min(
                        float(getattr(self.settings, "AI_CHAT_TEMPERATURE", 0.2) or 0.2), 0.2
                    ),
                )
            if not response.content:
                raise ValueError("AI provider returned empty stock analysis stage")
            log = self._build_log_entry(
                stage=stage,
                user_id=user_id,
                request_id=task_id,
                prompt_hash=prompt_digest,
                status=AICallStatus.SUCCESS,
                response=response,
                latency_ms=int((time.perf_counter() - started) * 1000),
                preference=preference,
            )
            return (
                {
                    "stage": stage.stage_id,
                    "status": "success",
                    "model": response.model,
                    "provider": response.provider,
                    "content": response.content,
                },
                log,
            )
        except Exception as exc:
            log = self._build_log_entry(
                stage=stage,
                user_id=user_id,
                request_id=task_id,
                prompt_hash=prompt_digest,
                status=AICallStatus.FAILED,
                response=None,
                latency_ms=int((time.perf_counter() - started) * 1000),
                error=exc,
                preference=preference,
            )
            return (
                {
                    "stage": stage.stage_id,
                    "status": "failed",
                    "error_code": type(exc).__name__,
                    "message": str(exc)[:300],
                },
                log,
            )

    def _build_log_entry(
        self,
        *,
        stage: StockAnalysisStageSpec,
        user_id: str,
        request_id: str,
        prompt_hash: str,
        status: AICallStatus,
        response: ChatCompletionResponse | None,
        latency_ms: int,
        error: BaseException | None = None,
        preference: ResolvedAIModelPreference | None = None,
    ) -> AICallLog:
        model_name = (
            response.model
            if response is not None
            else preference.model
            if preference is not None
            else str(getattr(self.settings, "AI_CHAT_MODEL", "unknown") or "unknown")
        )
        provider = (
            response.provider
            if response is not None
            else preference.provider
            if preference is not None
            else "openai_compatible"
        )
        prompt_tokens = response.prompt_tokens if response is not None else 0
        completion_tokens = response.completion_tokens if response is not None else 0
        total_tokens = response.total_tokens if response is not None else 0
        return AICallLog(
            user_id=user_id,
            request_id=request_id,
            service_name="stock_analysis",
            mode=f"ai_stage:{stage.stage_id}",
            model_name=model_name,
            provider=provider,
            prompt_template_id=f"stock_analysis.{stage.stage_id}",
            prompt_template_version=self.TEMPLATE_VERSION,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            estimated_cost_usd=calculate_estimated_cost_usd(
                model_name,
                prompt_tokens,
                completion_tokens,
            ),
            latency_ms=latency_ms,
            status=status.value,
            error_code=type(error).__name__ if error else None,
            error_message=str(error)[:1000] if error else None,
            response_chars=len(response.content) if response is not None else 0,
            prompt_hash=prompt_hash,
        )

    def _build_prompt(
        self,
        *,
        stage: StockAnalysisStageSpec,
        symbol: str,
        market_type: str,
        research_depth: str,
        selected_modules: list[str],
        source_context: str,
        output: dict[str, Any],
        locale: str = "zh-CN",
    ) -> str:
        dependencies = "\n\n".join(
            f"【{key}】\n{str(output.get(key) or '').strip()}"
            for key in stage.dependencies
            if output.get(key)
        )
        current_draft = str(output.get(stage.output_key) or "").strip()
        _, lang_bullet = _LOCALE_OUTPUT_INSTRUCTIONS.get(
            locale.lower(), _LOCALE_OUTPUT_INSTRUCTIONS["zh-cn"]
        )
        final_constraints = ""
        if stage.stage_id == "final_trade_decision":
            final_constraints = (
                "\n最终交易决策必须显式包含以下字段："
                "\n- 最终交易建议: **买入/卖出/观望**"
                "\n- 目标价位: 数字"
                "\n- 置信度: 0-1"
                "\n- 风险评分: 0-1"
            )
        return "\n".join(
            [
                f"阶段：{stage.title}",
                f"股票：{symbol}",
                f"市场：{market_type}",
                f"研究深度：{research_depth}",
                f"输出语言：{locale}",
                f"用户选择模块：{', '.join(selected_modules) or '未指定'}",
                "",
                "阶段职责：",
                stage.role_instruction,
                "",
                "数据快照摘要：",
                source_context,
                "",
                "前序阶段输出：",
                dependencies or "无",
                "",
                "规则流水线草稿：",
                current_draft or "无",
                "",
                "输出要求：",
                lang_bullet,
                "- 只基于给定数据和前序阶段输出，不编造缺失数据。",
                "- 数据不足时明确说明 degraded 和原因。",
                "- 不承诺收益，不构成投资建议。",
                final_constraints,
            ]
        ).strip()

    def _source_context(self, snapshot: dict[str, Any]) -> str:
        financials = snapshot.get("financials") or {}
        financial_records = [
            item
            for item in [*(financials.get("annual") or []), *(financials.get("quarterly") or [])]
            if isinstance(item, dict)
        ]
        financial_records.sort(key=lambda item: str(item.get("report_date") or ""))
        news_items = (snapshot.get("news") or {}).get("items") or []
        compact = {
            "quote": snapshot.get("quote") or {},
            "info": snapshot.get("info") or {},
            "peers": snapshot.get("peers") or {},
            "technicals": snapshot.get("technicals") or {},
            "latest_financial": financial_records[-1] if financial_records else {},
            "news_items": news_items[:5],
            "data_quality": snapshot.get("data_quality") or {},
        }
        return json.dumps(compact, ensure_ascii=False, default=str)[:6000]

    @staticmethod
    def _structured_reference_price(snapshot: dict[str, Any]) -> float | None:
        quote = snapshot.get("quote")
        if isinstance(quote, dict):
            raw_quote_price = quote.get("price")
            if isinstance(raw_quote_price, (int, float, str)) and not isinstance(
                raw_quote_price, bool
            ):
                try:
                    price = float(raw_quote_price)
                    if price > 0.0:
                        return round(price, 2)
                except ValueError:
                    pass
        history = snapshot.get("history")
        rows = history.get("rows") if isinstance(history, dict) else None
        if isinstance(rows, list):
            for row in reversed(rows):
                if not isinstance(row, dict) or isinstance(row.get("close"), bool):
                    continue
                try:
                    close = float(row["close"])
                except (KeyError, TypeError, ValueError):
                    continue
                if close > 0.0:
                    return round(close, 2)
        return None
