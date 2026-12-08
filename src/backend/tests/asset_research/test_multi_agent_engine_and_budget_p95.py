"""IT209-16 E1-UNIT + E3-ADVERSARIAL: 7-asset 4-stage multi-agent engine, budget crash recovery, stock DAG trimming & 30-task P95."""

from __future__ import annotations

import asyncio
import json
import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.database import Base, async_session_maker
from app.models.ai_call_log import AICallLog
from app.models.asset_forecast import AIBudgetReservation
from app.models.asset_research import AssetAnalysisTask
from app.models.user import User
from app.services.ai_observability.budget import (
    AIBudgetExceededError,
    AIBudgetService,
    AssetResearchTierBudget,
)
from app.services.ai_router.router import ChatCompletionResponse
from app.services.asset_research.agents import (
    DomainMultiAgentEngine,
    load_agent_lineup_catalog,
    resolve_four_stage_plan,
)
from app.services.asset_research.artifacts import AssetResearchReportArtifactsService
from app.services.asset_research.citation_verifier import verify_public_payload
from app.services.asset_research.compliance import AssetResearchCompliancePolicy
from app.services.asset_research.llm_guardrails import LlmBudgetLimits
from app.services.asset_research.llm_provider import AssetResearchLlmConfig
from app.services.asset_research.report_assembly import assemble_verified_asset_report
from app.services.asset_research.reports import (
    asset_report_outline,
    build_asset_report_sections,
)
from app.services.stock_analysis.analysis_engine import (
    StockAnalysisEngine,
    select_stock_stage_waves,
)
from tests.asset_research.test_numeric_claims_adversarial_v2 import _build_asset_fixture


def _p95(values_ms: list[float]) -> float:
    ordered = sorted(values_ms)
    idx = max(0, min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1))
    return ordered[idx]


def _generous_tier_budget() -> AssetResearchTierBudget:
    return AssetResearchTierBudget(
        depth_tier="DEEP",
        per_task_tokens=200_000,
        per_task_cost_usd=Decimal("2.00"),
        user_daily_tokens=20_000_000,
        user_daily_cost_usd=Decimal("200.00"),
        global_daily_tokens=20_000_000,
        global_daily_cost_usd=Decimal("200.00"),
    )


def _make_stub_multi_agent_llm(*, inject_bad_section: str | None = None):
    """0ms deterministic stub LLM emitting valid EvidenceRegistry-grounded claims & prose."""

    async def _call(prompt: str) -> str:
        req = json.loads(prompt)
        stage_id, agent_id, canonical_id = req["stage_id"], req["agent_id"], req["canonical_id"]
        targets = req.get("target_sections") or []
        catalog = req.get("evidence_catalog") or []
        src_ev = next(
            (e["evidence_id"] for e in catalog if e.get("kind") == "source_snapshot"),
            catalog[0]["evidence_id"],
        )
        num_ev = next(
            (
                e
                for e in catalog
                if e.get("value") is not None
                and e.get("metric_code")
                and e.get("unit") in {"ratio", "bps", "vol_pts"}
            ),
            None,
        )

        sections = []
        for t in targets:
            sec_id = t["section_id"]
            if sec_id == inject_bad_section:
                sections.append(
                    {
                        "section_id": sec_id,
                        "title": t["title"],
                        "markdown": "注入未绑定越界数值 +88.88%。",
                        "evidence_ids": [src_ev],
                        "claims": [],
                    }
                )
                continue

            claims, ev_ids = [], [src_ev]
            if num_ev is not None:
                cid = f"{sec_id}_c1"
                claims.append(
                    {
                        "claim_id": cid,
                        "metric_code": num_ev["metric_code"],
                        "horizon_code": num_ev.get("horizon_code"),
                        "value": num_ev["value"],
                        "unit": num_ev["unit"],
                        "canonical_id": canonical_id,
                        "evidence_id": num_ev["evidence_id"],
                        "stage_id": stage_id,
                        "agent_id": agent_id,
                    }
                )
                if num_ev["evidence_id"] not in ev_ids:
                    ev_ids.append(num_ev["evidence_id"])
                md = f"[{agent_id}] 核心指标实测为 {{{{claim:{cid}}}}}，研究结论保持中性审慎。"
            else:
                md = f"[{agent_id}] 基于冻结时点证据完成领域核验，缺失项保持置空。"

            sections.append(
                {
                    "section_id": sec_id,
                    "title": t["title"],
                    "markdown": md,
                    "evidence_ids": ev_ids,
                    "claims": claims,
                }
            )
        return json.dumps(
            {"notes": f"{stage_id}:{agent_id}:ok", "sections": sections}, ensure_ascii=False
        )

    return _call


def test_seven_asset_lineup_catalog_covers_all_89_chapters_and_tier_timeouts() -> None:
    """Validate YAML lineup covers all 7 assets, 89 chapters, and exact 25s/45s/75s timeouts."""
    catalog = load_agent_lineup_catalog()
    assert set(catalog.assets) == {"stock", "bond", "fund", "futures", "option", "fx", "crypto"}
    assert catalog.tiers["FAST"].wall_clock_timeout_seconds == 25.0
    assert catalog.tiers["STANDARD"].wall_clock_timeout_seconds == 45.0
    assert catalog.tiers["DEEP"].wall_clock_timeout_seconds == 75.0
    assert catalog.tiers["DEEP"].stage_timeout_seconds == 20.0
    assert catalog.tiers["DEEP"].provider_concurrency == 4

    total_chapters = 0
    for asset_type in catalog.assets:
        outline = asset_report_outline(asset_type)
        total_chapters += len(outline)
        for tier_name in ("FAST", "STANDARD", "DEEP"):
            plan = resolve_four_stage_plan(asset_type=asset_type, depth_tier=tier_name)
            assert set(plan.section_provenance) == {sec_id for sec_id, _ in outline}
    assert total_chapters == 89


@pytest.mark.asyncio
async def test_all_7_assets_4stage_report_assembly_public_switch_and_reverification() -> None:
    """Run 4-stage multi-agent assembly across all 7 assets under shadow vs public switch + chapter degradation."""
    stub_llm = _make_stub_multi_agent_llm(inject_bad_section="valuation")
    policy = AssetResearchCompliancePolicy(
        operator_jurisdiction="CN",
        directional_fx_crypto_enabled=False,
        restricted_distribution_view_approved=True,
    )

    async with async_session_maker() as db:
        user = User(username="it209_16_ma", email="it209_16_ma@example.test", hashed_password="h")
        db.add(user)
        await db.flush()

        for idx, asset_type in enumerate(
            ("stock", "bond", "fund", "futures", "option", "fx", "crypto")
        ):
            mode = (
                "RESEARCH_DISTRIBUTION_ONLY"
                if asset_type in {"fx", "crypto"}
                else "STANDARD_PUBLIC"
            )
            ident, snap, decision, tfs, _ = _build_asset_fixture(asset_type, disclosure_mode=mode)
            det_sections = build_asset_report_sections(snapshot=snap, published_decision=decision)
            task = AssetAnalysisTask(
                id=f"task-ma-{asset_type}-{idx}",
                user_id=str(user.id),
                owner_scope="USER",
                instrument_id=f"inst-{idx}",
                asset_type=asset_type,
                canonical_id=ident.canonical_id,
                identity_version="v1",
                request_json={"request_options": {"depth_tier": "STANDARD", "locale": "en-US"}},
                position_context="UNKNOWN",
                horizon_code="30d",
                status="SUCCEEDED",
                progress=100,
                attempt_count=1,
            )
            public_enabled = asset_type != "fx"
            cfg = AssetResearchLlmConfig(
                enabled=True,
                multi_agent_enabled=True,
                public_output_enabled=public_enabled,
                model="stub-4stage",
                provider="stub",
                base_url=None,
                api_key=None,
                max_tokens=1500,
                budget_limits=LlmBudgetLimits(
                    per_task_tokens=35000,
                    daily_tokens=500000,
                    monthly_tokens=2000000,
                    per_task_cost_usd=0.20,
                    daily_cost_usd=10.0,
                    monthly_cost_usd=50.0,
                ),
            )
            assembled = await assemble_verified_asset_report(
                task=task,
                prediction_id=f"pred-{asset_type}",
                identity=ident,
                raw_snapshot=snap,
                published_decision=decision,
                deterministic_sections=det_sections,
                compliance_policy=policy,
                llm_config=cfg,
                llm_call_override=stub_llm,
                term_forecasts=tfs,
            )
            if public_enabled:
                assert assembled.report.report_version == "v2-multi-agent"
                assert assembled.shadow_llm_status == "PUBLISHED_MULTI_AGENT_VERIFIED"
                pipeline_meta = assembled.report.sections_json["agent_pipeline"]
                assert pipeline_meta["locale"] == "en-US"
                assert pipeline_meta["depth_tier"] == "STANDARD"
                if asset_type in {"bond", "option"}:
                    assert pipeline_meta["degraded_section_count"] == 1
                    assert pipeline_meta["degraded_sections"][0]["section_id"] == "valuation"
            else:
                assert assembled.report.report_version == "v1"
                assert (
                    assembled.shadow_llm_status
                    == "SHADOW_MULTI_AGENT_VERIFIED_PUBLIC_DETERMINISTIC"
                )

            public_payload = AssetResearchReportArtifactsService.public_report_payload(
                assembled.report
            )
            reverified = AssetResearchReportArtifactsService.verify_persisted_report(
                assembled.report, public_payload
            )
            assert reverified.passed is True


@pytest.mark.asyncio
async def test_cross_process_last_quota_race_upstream_timeout_and_commit_interrupt_recovery(
    tmp_path: Path,
) -> None:
    """Verify cross-process race on file-backed WAL SQLite, post-dispatch timeout, and DB commit crash recovery."""
    db_file = tmp_path / "budget_race.sqlite"
    file_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file}", connect_args={"timeout": 5.0}
    )
    async with file_engine.begin() as conn:
        await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        await conn.run_sync(Base.metadata.create_all)
    file_maker = async_sessionmaker(file_engine, class_=AsyncSession, expire_on_commit=False)

    try:
        tight_tier = AssetResearchTierBudget(
            depth_tier="FAST",
            per_task_tokens=5000,
            per_task_cost_usd=Decimal("0.08"),
            user_daily_tokens=5000,
            user_daily_cost_usd=Decimal("0.08"),
            global_daily_tokens=5000,
            global_daily_cost_usd=Decimal("0.08"),
        )
        worker_a = AIBudgetService(
            session_maker=file_maker, tier_budget_override=tight_tier, use_in_process_lock=False
        )
        worker_b = AIBudgetService(
            session_maker=file_maker, tier_budget_override=tight_tier, use_in_process_lock=False
        )

        race_results = await asyncio.gather(
            worker_a.reserve_budget(
                task_id="race-t1",
                stage_id="stage_1_domain_analysts",
                agent_id="ag_a",
                requested_tokens=3000,
                requested_cost_usd=Decimal("0.012"),
            ),
            worker_b.reserve_budget(
                task_id="race-t2",
                stage_id="stage_1_domain_analysts",
                agent_id="ag_b",
                requested_tokens=3000,
                requested_cost_usd=Decimal("0.012"),
            ),
            return_exceptions=True,
        )
        successes = [r for r in race_results if not isinstance(r, BaseException)]
        exceeded = [r for r in race_results if isinstance(r, AIBudgetExceededError)]
        assert len(successes) == 1 and len(exceeded) == 1

        crash_budget = AIBudgetService(
            session_maker=file_maker, tier_budget_override=_generous_tier_budget()
        )
        ident, snap, decision, _tfs, reg = _build_asset_fixture("bond")
        det_sections = build_asset_report_sections(snapshot=snap, published_decision=decision)
        base_stub = _make_stub_multi_agent_llm()

        async def _flaky_llm(prompt: str) -> str:
            if json.loads(prompt)["agent_id"] == "bond_credit_covenant_analyst":
                await asyncio.sleep(0.20)
            return await base_stub(prompt)

        engine = DomainMultiAgentEngine(budget_service=crash_budget, stage_timeout_override=0.05)
        res = await engine.run(
            task_id="timeout-task-1",
            user_id=None,
            identity=ident,
            published_decision=decision,
            deterministic_sections=det_sections,
            evidence_registry=reg,
            disclosure_mode="STANDARD_PUBLIC",
            call_llm=_flaky_llm,
            depth_tier="STANDARD",
        )
        assert {d.section_id: d.fallback_reason_code for d in res.degradations}.get(
            "credit"
        ) == "STAGE_TIMEOUT"
        assert res.verified_agent_section_count >= 10

        now_t = datetime.now(UTC)
        crashed_dispatched = await crash_budget.reserve_budget(
            task_id="crash-commit-1",
            stage_id="stage_4_synthesis",
            agent_id="bond_chief_synthesizer",
            requested_tokens=2200,
            requested_cost_usd=Decimal("0.0088"),
            lease_seconds=10,
            now=now_t,
        )
        await crash_budget.mark_provider_dispatched(
            reservation_id=crashed_dispatched.reservation_id,
            provider_request_id="req-upstream-99",
            dispatched_at=now_t,
        )
        crashed_undispatched = await crash_budget.reserve_budget(
            task_id="crash-commit-1",
            stage_id="stage_3_risk_compliance",
            agent_id="bond_risk_method_officer",
            requested_tokens=1500,
            requested_cost_usd=Decimal("0.0060"),
            lease_seconds=10,
            now=now_t,
        )
        swept = await crash_budget.sweep_expired_reservations(now=now_t + timedelta(seconds=15))
        assert swept["conservative_charged"] == 1 and swept["released"] >= 1

        async with file_maker() as check_db:
            row_disp = await check_db.get(AIBudgetReservation, crashed_dispatched.reservation_id)
            row_undisp = await check_db.get(
                AIBudgetReservation, crashed_undispatched.reservation_id
            )
            assert (
                row_disp is not None and row_disp.status == "OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED"
            )
            assert row_undisp is not None and row_undisp.status == "RELEASED"

        await crash_budget.settle_reservation(
            reservation_id=crashed_dispatched.reservation_id,
            actual_tokens=1450,
            actual_cost_usd=Decimal("0.0058"),
            provider_request_id="req-upstream-99",
        )
        async with file_maker() as check_db:
            row_settled = await check_db.get(AIBudgetReservation, crashed_dispatched.reservation_id)
            assert (
                row_settled is not None
                and row_settled.status == "SETTLED"
                and row_settled.actual_tokens == 1450
            )
    finally:
        await file_engine.dispose()


@pytest.mark.asyncio
async def test_30_task_fast_stub_llm_orchestration_p95_under_400ms() -> None:
    """Measure 30 full 4-stage FAST Stub-LLM tasks: pure orchestration + verification P95 < 400ms."""
    ident, snap, decision, _tfs, reg = _build_asset_fixture("stock")
    det_sections = build_asset_report_sections(snapshot=snap, published_decision=decision)
    engine = DomainMultiAgentEngine(
        budget_service=AIBudgetService(tier_budget_override=_generous_tier_budget())
    )
    stub_llm = _make_stub_multi_agent_llm()

    fast_latencies: list[float] = []
    for i in range(30):
        out = await engine.run(
            task_id=f"bench-fast-{i}",
            user_id=None,
            identity=ident,
            published_decision=decision,
            deterministic_sections=det_sections,
            evidence_registry=reg,
            disclosure_mode="STANDARD_PUBLIC",
            call_llm=stub_llm,
            depth_tier="FAST",
        )
        assert out.degraded_section_count == 0
        fast_latencies.append(out.total_latency_ms)

    fast_p95 = _p95(fast_latencies)
    assert fast_p95 < 400.0, f"FAST P95={fast_p95:.2f}ms exceeded 400ms SLO"


@pytest.mark.asyncio
async def test_30_task_standard_deep_stub_llm_p95_under_800ms_and_wall_clock_fuse() -> None:
    """Measure 30 full 4-stage STANDARD/DEEP Stub-LLM tasks (P95 < 800ms) plus whole-task wall-clock fuse."""
    ident, snap, decision, _tfs, reg = _build_asset_fixture("stock")
    det_sections = build_asset_report_sections(snapshot=snap, published_decision=decision)
    budget = AIBudgetService(tier_budget_override=_generous_tier_budget())
    engine = DomainMultiAgentEngine(budget_service=budget)
    stub_llm = _make_stub_multi_agent_llm()

    std_deep_latencies: list[float] = []
    for i in range(30):
        tier_name = "STANDARD" if i < 15 else "DEEP"
        out = await engine.run(
            task_id=f"bench-{tier_name.lower()}-{i}",
            user_id=None,
            identity=ident,
            published_decision=decision,
            deterministic_sections=det_sections,
            evidence_registry=reg,
            disclosure_mode="STANDARD_PUBLIC",
            call_llm=stub_llm,
            depth_tier=tier_name,
        )
        assert out.degraded_section_count == 0
        std_deep_latencies.append(out.total_latency_ms)

    std_deep_p95 = _p95(std_deep_latencies)
    assert std_deep_p95 < 800.0, f"STANDARD/DEEP P95={std_deep_p95:.2f}ms exceeded 800ms SLO"

    async def _slow_stage_llm(prompt: str) -> str:
        if json.loads(prompt)["stage_id"] == "stage_3_risk_compliance":
            await asyncio.sleep(0.20)
        return await stub_llm(prompt)

    fused_engine = DomainMultiAgentEngine(budget_service=budget, wall_clock_timeout_override=0.05)
    fused_res = await fused_engine.run(
        task_id="wall-clock-fuse-1",
        user_id=None,
        identity=ident,
        published_decision=decision,
        deterministic_sections=det_sections,
        evidence_registry=reg,
        disclosure_mode="STANDARD_PUBLIC",
        call_llm=_slow_stage_llm,
        depth_tier="FAST",
    )
    assert fused_res.wall_clock_timed_out is True
    assert any(d.fallback_reason_code == "TASK_WALL_CLOCK_TIMEOUT" for d in fused_res.degradations)
    assert fused_res.verified_agent_section_count >= 2
    payload = {
        "meta": {
            "asset_type": ident.asset_type,
            "canonical_id": ident.canonical_id,
            "display_symbol": ident.display_symbol,
            "name": ident.name,
            "metadata_version": ident.metadata_version,
        },
        "published_decision": decision.model_dump(mode="json"),
        "sections": [s.model_dump(mode="json") for s in fused_res.sections],
        "disclaimer": "研究参考",
    }
    assert verify_public_payload(
        payload, evidence_registry=reg, require_external_registry=True
    ).passed


@pytest.mark.asyncio
async def test_stock_analysis_engine_module_trimming_dag_parallelism_and_locale() -> None:
    """Verify StockAnalysisEngine prunes unselected modules, runs wave stages in parallel, and applies locale."""
    waves_trimmed = select_stock_stage_waves(["market", "fundamentals"])
    assert [st.stage_id for w in waves_trimmed for st in w] == [
        "market",
        "fundamentals",
        "bull_researcher",
        "bear_researcher",
        "research_manager",
        "trader",
        "final_trade_decision",
    ]

    in_flight, max_in_flight = 0, 0
    captured_prompts: list[str] = []

    class _ConcurrentFakeRouter:
        async def chat_completion(self, **kwargs: Any) -> ChatCompletionResponse:
            nonlocal in_flight, max_in_flight
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            await asyncio.sleep(0.01)
            in_flight -= 1
            captured_prompts.append(kwargs["messages"][-1]["content"])
            return ChatCompletionResponse(
                content="English research stage summary without investment solicitation.",
                model=kwargs["model"],
                provider="fake",
                prompt_tokens=12,
                completion_tokens=8,
                total_tokens=20,
            )

    class _NoPref:
        def resolve_model_key(self, _mid: Any) -> None:
            return None

        async def resolve_for_user(self, _uid: Any) -> None:
            return None

    async def _ok_budget(**_kw: Any) -> None:
        return None

    settings = SimpleNamespace(
        AI_CHAT_ENABLED=True,
        AI_CHAT_BASE_URL="http://ai.local",
        AI_CHAT_API_KEY="k",
        AI_CHAT_MODEL="m",
        AI_CHAT_TIMEOUT=2,
        AI_CHAT_TEMPERATURE=0.2,
    )
    async with async_session_maker() as db:
        user = User(username="st_dag_u", email="st_dag_u@example.test", hashed_password="h")
        db.add(user)
        await db.flush()
        engine = StockAnalysisEngine(
            db,
            ai_router=_ConcurrentFakeRouter(),  # type: ignore[arg-type]
            model_preference_service=_NoPref(),  # type: ignore[arg-type]
            budget_checker=_ok_budget,
            settings=settings,
        )
        out = await engine.enhance(
            task_id="stock-dag-1",
            user_id=str(user.id),
            model_id=None,
            symbol="600519.SH",
            market_type="A股",
            research_depth="标准",
            selected_modules=["market", "fundamentals"],
            snapshot={"quote": {"price": 1450.0}},
            pipeline_output={
                "structured_signal_decision": {"action": "观望", "confidence": 0.55},
                "sentiment_report": "保留规则情绪草稿",
            },
            locale="en-US",
        )
        await db.flush()
        logs = list(
            (
                await db.execute(select(AICallLog).where(AICallLog.request_id == "stock-dag-1"))
            ).scalars()
        )

    assert max_in_flight >= 2 and len(captured_prompts) == 7 and len(logs) == 7
    assert logs[-1].mode == "ai_stage:final_trade_decision"
    assert out["ai_stage_generation"]["locale"] == "en-US"
    assert any("Write in English" in p for p in captured_prompts)
    assert out["sentiment_report"] == "保留规则情绪草稿"
