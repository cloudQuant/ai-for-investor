"""IT209-17: Adversarial tests for immutable KB chunk snapshots, post-cutoff edit rejection, and tenant isolation."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.database import Base
from app.models.asset_research import (
    AssetInstrument,
    AssetSignalOutcome,
    AssetSignalPrediction,
    AssetSourceSnapshot,
)
from app.models.knowledge_base import DocumentChunk, KBDocument, KnowledgeBase
from app.models.user import User
from app.services.asset_research.agents.engine import DomainMultiAgentEngine
from app.services.asset_research.citation_verifier import verify_public_payload
from app.services.asset_research.compliance import sanitize_payload_for_disclosure_mode
from app.services.asset_research.evidence_registry import build_evidence_registry
from app.services.asset_research.rag_context_adapter import (
    RagContextIsolationError,
    build_isolated_outcome_scorecard,
    build_rag_and_scorecard_context,
    freeze_document_chunk_snapshots,
    retrieve_pit_rag_context,
)
from app.services.asset_research.reports import (
    asset_report_outline,
    build_asset_report_sections,
    build_report_payload,
)
from tests.asset_research.test_numeric_claims_adversarial_v2 import _build_asset_fixture

_REPO_ROOT = Path(__file__).resolve().parents[4]
_RAG_SERVICE_PATH = _REPO_ROOT / "src" / "backend" / "app" / "services" / "rag_service.py"
_CUTOFF_AT = datetime(2026, 8, 10, 12, 0, tzinfo=UTC)
_PRE_CUTOFF_NAIVE = datetime(2026, 8, 5, 9, 0)
_PRE_CUTOFF_UTC = datetime(2026, 8, 5, 9, 0, tzinfo=UTC)
_POST_CUTOFF_NAIVE = datetime(2026, 8, 12, 15, 30)
_POST_CUTOFF_UTC = datetime(2026, 8, 12, 15, 30, tzinfo=UTC)


@pytest_asyncio.fixture()
async def session_maker(tmp_path: Path) -> Any:
    db_path = tmp_path / "it209_17_rag_isolation.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield maker
    finally:
        await engine.dispose()


async def _seed_users_and_kbs(db: AsyncSession) -> None:
    db.add_all(
        [
            User(
                id="user-a",
                username="alice_research",
                email="alice@example.test",
                hashed_password="h",
            ),
            User(
                id="user-b", username="bob_research", email="bob@example.test", hashed_password="h"
            ),
            User(
                id="system",
                username="system_library",
                email="sys@example.test",
                hashed_password="h",
            ),
        ]
    )
    await db.flush()
    db.add_all(
        [
            KnowledgeBase(
                id="kb-alice",
                name="Alice Private Alpha Notes",
                owner_id="user-a",
                is_public=False,
                created_at=_PRE_CUTOFF_NAIVE,
                updated_at=_PRE_CUTOFF_NAIVE,
            ),
            KnowledgeBase(
                id="kb-bob-private",
                name="Bob Private Desk Notes",
                owner_id="user-b",
                is_public=False,
                created_at=_PRE_CUTOFF_NAIVE,
                updated_at=_PRE_CUTOFF_NAIVE,
            ),
            KnowledgeBase(
                id="kb-bob-user-public",
                name="Bob Shared Tenant KB",
                owner_id="user-b",
                is_public=True,
                created_at=_PRE_CUTOFF_NAIVE,
                updated_at=_PRE_CUTOFF_NAIVE,
            ),
            KnowledgeBase(
                id="kb-system-public",
                name="System Exchange Rulebook",
                owner_id="system",
                is_public=True,
                created_at=_PRE_CUTOFF_NAIVE,
                updated_at=_PRE_CUTOFF_NAIVE,
            ),
        ]
    )
    await db.flush()


def test_rag_service_remains_strictly_zero_touch() -> None:
    """rag_service.py (1,187 lines) must never be modified in Iteration 209."""
    assert len(_RAG_SERVICE_PATH.read_text(encoding="utf-8").splitlines()) == 1187
    diff_proc = subprocess.run(
        ["git", "diff", "--", str(_RAG_SERVICE_PATH)],
        cwd=_REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    assert diff_proc.stdout.strip() == ""


@pytest.mark.asyncio
async def test_adversarial_01_dual_user_cross_tenant_kb_access_100_percent_blocked(
    session_maker: async_sessionmaker[AsyncSession],
) -> None:
    """E3-ADVERSARIAL-01: User A and User B cannot read or freeze each other's KBs (0% leakage)."""
    async with session_maker() as db:
        await _seed_users_and_kbs(db)
        db.add_all(
            [
                KBDocument(
                    id="doc-alice-1",
                    knowledge_base_id="kb-alice",
                    title="茅台渠道库存调研纪要",
                    content="批价企稳，中秋备货周期库存健康。",
                    created_at=_PRE_CUTOFF_NAIVE,
                    updated_at=_PRE_CUTOFF_NAIVE,
                ),
                KBDocument(
                    id="doc-bob-secret",
                    knowledge_base_id="kb-bob-private",
                    title="Bob Confidential Memo",
                    content="BOB_TOP_SECRET_ALPHA_TOKEN_9912 渠道调研内部备忘。",
                    created_at=_PRE_CUTOFF_NAIVE,
                    updated_at=_PRE_CUTOFF_NAIVE,
                ),
                KBDocument(
                    id="doc-bob-shared",
                    knowledge_base_id="kb-bob-user-public",
                    title="Bob Tenant Public Note",
                    content="BOB_TENANT_PUBLIC_TOKEN_7788 跨租户个人公开库仍不得串入他人研报。",
                    created_at=_PRE_CUTOFF_NAIVE,
                    updated_at=_PRE_CUTOFF_NAIVE,
                ),
                KBDocument(
                    id="doc-sys-rule",
                    knowledge_base_id="kb-system-public",
                    title="上交所交易结算规则摘录",
                    content="A股主板竞价交易实行 T+1 交收制度。",
                    created_at=_PRE_CUTOFF_NAIVE,
                    updated_at=_PRE_CUTOFF_NAIVE,
                ),
            ]
        )
        await db.flush()

        for doc_id, owner in (
            ("doc-alice-1", "user-a"),
            ("doc-bob-secret", "user-b"),
            ("doc-bob-shared", "user-b"),
            ("doc-sys-rule", "system"),
        ):
            await freeze_document_chunk_snapshots(
                db, document_id=doc_id, current_user_id=owner, indexed_at=_PRE_CUTOFF_UTC
            )

        with pytest.raises(RagContextIsolationError) as freeze_err:
            await freeze_document_chunk_snapshots(
                db,
                document_id="doc-bob-secret",
                current_user_id="user-a",
                indexed_at=_PRE_CUTOFF_UTC,
            )
        assert freeze_err.value.code == "RAG.TENANT_ACCESS_DENIED"

        for bad_kwargs in (
            {"knowledge_base_ids": ["kb-bob-private"]},
            {"knowledge_base_ids": ["kb-bob-user-public"]},
            {"document_ids": ["doc-bob-secret"]},
            {"document_ids": ["doc-bob-shared"]},
        ):
            with pytest.raises(RagContextIsolationError) as exc_info:
                await retrieve_pit_rag_context(
                    db,
                    current_user_id="user-a",
                    cutoff_at=_CUTOFF_AT,
                    **bad_kwargs,  # type: ignore[arg-type]
                )
            assert exc_info.value.code == "RAG.TENANT_ACCESS_DENIED"

        with pytest.raises(RagContextIsolationError) as bob_err:
            await retrieve_pit_rag_context(
                db, current_user_id="user-b", cutoff_at=_CUTOFF_AT, document_ids=["doc-alice-1"]
            )
        assert bob_err.value.code == "RAG.TENANT_ACCESS_DENIED"

        unscoped_secret = await retrieve_pit_rag_context(
            db,
            current_user_id="user-a",
            cutoff_at=_CUTOFF_AT,
            query="BOB_TOP_SECRET_ALPHA_TOKEN_9912 BOB_TENANT_PUBLIC_TOKEN_7788",
        )
        assert unscoped_secret.chunks == ()

        unscoped_all = await retrieve_pit_rag_context(
            db, current_user_id="user-a", cutoff_at=_CUTOFF_AT, top_k=10
        )
        assert {c.document_id for c in unscoped_all.chunks} == {"doc-alice-1", "doc-sys-rule"}
        await db.commit()


@pytest.mark.asyncio
async def test_adversarial_02_post_cutoff_document_modification_rejected_100_percent(
    session_maker: async_sessionmaker[AsyncSession],
) -> None:
    """E3-ADVERSARIAL-02: Post-cutoff edits (updated_at, chunk timestamp, or stealth content mutation) are rejected."""
    async with session_maker() as db:
        await _seed_users_and_kbs(db)
        doc_edited = KBDocument(
            id="doc-post-edit",
            knowledge_base_id="kb-alice",
            title="半年度业绩前瞻笔记",
            content="截至8月5日公开信息，营收增速符合季节性均值。",
            created_at=_PRE_CUTOFF_NAIVE,
            updated_at=_PRE_CUTOFF_NAIVE,
        )
        db.add(doc_edited)
        await db.flush()
        snaps = await freeze_document_chunk_snapshots(
            db, document_id="doc-post-edit", current_user_id="user-a", indexed_at=_PRE_CUTOFF_UTC
        )
        snaps[0].content = "TAMPERED_FROZEN_SNAPSHOT"
        with pytest.raises(ValueError, match="RAG.IMMUTABLE_SNAPSHOT_VIOLATION"):
            await db.flush()
        await db.rollback()

    async with session_maker() as db:
        await _seed_users_and_kbs(db)
        doc_edited = KBDocument(
            id="doc-post-edit",
            knowledge_base_id="kb-alice",
            title="半年度业绩前瞻笔记",
            content="截至8月5日公开信息，营收增速符合季节性均值。",
            created_at=_PRE_CUTOFF_NAIVE,
            updated_at=_PRE_CUTOFF_NAIVE,
        )
        doc_stealth = KBDocument(
            id="doc-stealth-tamper",
            knowledge_base_id="kb-alice",
            title="电话会纪要初稿",
            content="原始电话会公开问答摘要。",
            created_at=_PRE_CUTOFF_NAIVE,
            updated_at=_PRE_CUTOFF_NAIVE,
        )
        db.add_all([doc_edited, doc_stealth])
        await db.flush()

        snaps_edit = await freeze_document_chunk_snapshots(
            db, document_id="doc-post-edit", current_user_id="user-a", indexed_at=_PRE_CUTOFF_UTC
        )
        original_sha = snaps_edit[0].document_content_sha256
        await freeze_document_chunk_snapshots(
            db,
            document_id="doc-stealth-tamper",
            current_user_id="user-a",
            indexed_at=_PRE_CUTOFF_UTC,
        )

        doc_edited.content = "FUTURE_LEAK_8月12日财报超预期暴涨！"
        doc_edited.updated_at = _POST_CUTOFF_NAIVE
        db.add(
            DocumentChunk(
                id="chunk-post-leak",
                document_id="doc-post-edit",
                knowledge_base_id="kb-alice",
                chunk_index=0,
                content="FUTURE_LEAK_8月12日财报超预期暴涨！",
                token_count=18,
                created_at=_POST_CUTOFF_NAIVE,
            )
        )
        doc_stealth.content = "STEALTH_FUTURE_LEAK_未更新时间戳的篡改内容"
        doc_stealth.updated_at = _PRE_CUTOFF_NAIVE
        await db.flush()

        res = await retrieve_pit_rag_context(db, current_user_id="user-a", cutoff_at=_CUTOFF_AT)
        assert res.chunks == ()
        reasons = {r.document_id: r.reason_code for r in res.rejected_documents}
        assert reasons["doc-post-edit"] == "RAG.DOCUMENT_MODIFIED_AFTER_CUTOFF"
        assert reasons["doc-stealth-tamper"] == "RAG.DOCUMENT_MODIFIED_AFTER_CUTOFF"

        for target_doc_id in ("doc-post-edit", "doc-stealth-tamper"):
            with pytest.raises(RagContextIsolationError) as exc_info:
                await retrieve_pit_rag_context(
                    db, current_user_id="user-a", cutoff_at=_CUTOFF_AT, document_ids=[target_doc_id]
                )
            assert exc_info.value.code == "RAG.DOCUMENT_MODIFIED_AFTER_CUTOFF"

        pinned = await retrieve_pit_rag_context(
            db,
            current_user_id="user-a",
            cutoff_at=_CUTOFF_AT,
            document_ids=["doc-post-edit"],
            pinned_document_sha256={"doc-post-edit": original_sha},
        )
        assert len(pinned.chunks) == 1
        assert "FUTURE_LEAK" not in pinned.chunks[0].content
        assert "截至8月5日公开信息" in pinned.chunks[0].content
        await db.commit()


@pytest.mark.asyncio
async def test_adversarial_03_legacy_document_without_trusted_historical_version_rejected(
    session_maker: async_sessionmaker[AsyncSession],
) -> None:
    """E3-ADVERSARIAL-03: Un-snapshotted legacy documents or post-cutoff documents return RAG.NO_TRUSTED_HISTORICAL_VERSION."""
    async with session_maker() as db:
        await _seed_users_and_kbs(db)
        db.add_all(
            [
                KBDocument(
                    id="doc-legacy-no-snap",
                    knowledge_base_id="kb-alice",
                    title="2025年旧版无快照笔记",
                    content="仅有可变 DocumentChunk，无不可变切片快照哈希。",
                    indexed_at=_PRE_CUTOFF_NAIVE,
                    created_at=_PRE_CUTOFF_NAIVE,
                    updated_at=_PRE_CUTOFF_NAIVE,
                ),
                KBDocument(
                    id="doc-unindexed",
                    knowledge_base_id="kb-alice",
                    title="尚未建立索引的草稿",
                    content="未冻结快照草稿文本。",
                    indexed_at=None,
                    created_at=_PRE_CUTOFF_NAIVE,
                    updated_at=_PRE_CUTOFF_NAIVE,
                ),
                KBDocument(
                    id="doc-created-after-cutoff",
                    knowledge_base_id="kb-alice",
                    title="截止时间后新建的复盘笔记",
                    content="8月12日新建文档。",
                    indexed_at=_POST_CUTOFF_NAIVE,
                    created_at=_POST_CUTOFF_NAIVE,
                    updated_at=_POST_CUTOFF_NAIVE,
                ),
            ]
        )
        await db.flush()
        db.add(
            DocumentChunk(
                id="legacy-chunk-0",
                document_id="doc-legacy-no-snap",
                knowledge_base_id="kb-alice",
                chunk_index=0,
                content="仅有可变 DocumentChunk，无不可变切片快照哈希。",
                token_count=15,
                created_at=_PRE_CUTOFF_NAIVE,
            )
        )
        await db.flush()

        res = await retrieve_pit_rag_context(db, current_user_id="user-a", cutoff_at=_CUTOFF_AT)
        assert res.chunks == ()
        reasons = {r.document_id: r.reason_code for r in res.rejected_documents}
        assert reasons == {
            "doc-legacy-no-snap": "RAG.NO_TRUSTED_HISTORICAL_VERSION",
            "doc-unindexed": "RAG.NO_TRUSTED_HISTORICAL_VERSION",
            "doc-created-after-cutoff": "RAG.NO_TRUSTED_HISTORICAL_VERSION",
        }
        for doc_id in reasons:
            with pytest.raises(RagContextIsolationError) as exc_info:
                await retrieve_pit_rag_context(
                    db, current_user_id="user-a", cutoff_at=_CUTOFF_AT, document_ids=[doc_id]
                )
            assert exc_info.value.code == "RAG.NO_TRUSTED_HISTORICAL_VERSION"
        await db.commit()


@pytest.mark.asyncio
async def test_adversarial_04_matured_outcome_scorecard_strictly_isolates_system_and_owner_cohorts(
    session_maker: async_sessionmaker[AsyncSession],
) -> None:
    """E3-ADVERSARIAL-04: User A's scorecard never aggregates User B's personal predictions, ADMIN_EVAL, or post-cutoff outcomes."""
    canonical_id = "stock:SSE:600519.SH:CNY"
    async with session_maker() as db:
        await _seed_users_and_kbs(db)
        db.add(
            AssetInstrument(
                id="inst-600519",
                canonical_id=canonical_id,
                asset_type="stock",
                identity_level="PRODUCT",
                identity_json={"symbol": "600519.SH"},
                metadata_version="v1",
                lifecycle_status="ACTIVE",
                valid_from=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )
        await db.flush()
        db.add(
            AssetSourceSnapshot(
                id="snap-600519",
                instrument_id="inst-600519",
                asset_type="stock",
                canonical_id=canonical_id,
                identity_version="v1",
                cutoff_at=_PRE_CUTOFF_UTC,
                raw_schema_version="v1",
                raw_fields_json={},
                source_manifest_json={"source_id": "opendata"},
                content_hash="a" * 64,
                license_tags_json=[],
            )
        )
        await db.flush()

        def _make_pair(
            idx: int,
            *,
            owner_scope: str,
            user_id: str | None,
            net_ret: str,
            success: bool,
            status: str = "SCORED",
            exit_at: datetime = _PRE_CUTOFF_UTC,
            scored_at: datetime = _PRE_CUTOFF_UTC,
            horizon: str = "7d",
        ) -> tuple[AssetSignalPrediction, AssetSignalOutcome]:
            pid, h_hex = f"pred-sc-{idx}", f"{idx:064x}"
            pred = AssetSignalPrediction(
                id=pid,
                prediction_key=h_hex,
                decision_input_hash=h_hex,
                owner_scope=owner_scope,
                user_id=user_id,
                instrument_id="inst-600519",
                asset_type="stock",
                canonical_id=canonical_id,
                identity_version="v1",
                as_of_at=datetime(2026, 7, 20, 8, 0, tzinfo=UTC),
                horizon_code=horizon,
                horizon_spec_json={},
                position_context="FLAT",
                candidate_decision_json={},
                published_decision_json={},
                actionability="RESEARCH_ONLY",
                quality_status="ELIGIBLE",
                quality_json={},
                snapshot_id="snap-600519",
                head_spec_set_hash="b" * 64,
                feature_version="v1",
                policy_version="v1",
                model_version="v1",
                calibration_version="v1",
                capability_version="v1",
                compliance_policy_version="v1",
                cutoff_policy_version="v1",
                cost_snapshot_json={},
            )
            out = AssetSignalOutcome(
                id=f"out-sc-{idx}",
                prediction_id=pid,
                outcome_kind="stock.total_return",
                head_spec_hash="c" * 64,
                horizon_code=horizon,
                evaluator_version="v2",
                status=status,
                maturity_reason="HORIZON_REACHED",
                exit_at=exit_at,
                gross_return=Decimal(net_ret),
                net_return=Decimal(net_ret),
                total_cost=Decimal("0"),
                success_label=success,
                metrics_json={},
                risk_json={},
                reason_codes_json=[],
                scored_at=scored_at,
            )
            return pred, out

        fixtures = [
            _make_pair(
                1,
                owner_scope="PUBLIC_SHADOW",
                user_id=None,
                net_ret="0.0300",
                success=True,
                horizon="7d",
            ),
            _make_pair(
                2,
                owner_scope="PUBLIC_SHADOW",
                user_id=None,
                net_ret="-0.0100",
                success=False,
                horizon="30d",
            ),
            _make_pair(
                3,
                owner_scope="PUBLIC_SHADOW",
                user_id=None,
                net_ret="0.0900",
                success=True,
                exit_at=_POST_CUTOFF_UTC,
                scored_at=_POST_CUTOFF_UTC,
            ),
            _make_pair(
                4,
                owner_scope="USER",
                user_id="user-a",
                net_ret="0.0200",
                success=True,
                horizon="1d",
            ),
            _make_pair(
                5,
                owner_scope="USER",
                user_id="user-a",
                net_ret="0.0400",
                success=True,
                horizon="7d",
            ),
            _make_pair(
                6,
                owner_scope="USER",
                user_id="user-a",
                net_ret="0.0600",
                success=True,
                horizon="30d",
            ),
            _make_pair(
                7,
                owner_scope="USER",
                user_id="user-a",
                net_ret="-0.0800",
                success=False,
                scored_at=_POST_CUTOFF_UTC,
            ),
            _make_pair(
                8,
                owner_scope="USER",
                user_id="user-a",
                net_ret="-0.0500",
                success=False,
                status="PENDING",
            ),
            _make_pair(9, owner_scope="USER", user_id="user-b", net_ret="-0.0400", success=False),
            _make_pair(10, owner_scope="USER", user_id="user-b", net_ret="-0.0300", success=False),
            _make_pair(11, owner_scope="USER", user_id="user-b", net_ret="-0.0200", success=False),
            _make_pair(12, owner_scope="USER", user_id="user-b", net_ret="-0.0100", success=False),
            _make_pair(13, owner_scope="ADMIN_EVAL", user_id=None, net_ret="0.1500", success=True),
        ]
        for pred, out in fixtures:
            db.add(pred)
            await db.flush()
            db.add(out)
        await db.flush()

        alice_card = await build_isolated_outcome_scorecard(
            db, canonical_id=canonical_id, current_user_id="user-a", cutoff_at=_CUTOFF_AT
        )
        assert alice_card.system_schedule.sample_count == 2
        assert alice_card.system_schedule.hit_rate_ratio == pytest.approx(0.5)
        assert alice_card.system_schedule.mean_net_return_ratio == pytest.approx(0.01)
        assert alice_card.personal_research.sample_count == 3
        assert alice_card.personal_research.hit_rate_ratio == pytest.approx(1.0)
        assert alice_card.personal_research.mean_net_return_ratio == pytest.approx(0.04)

        bob_card = await build_isolated_outcome_scorecard(
            db, canonical_id=canonical_id, current_user_id="user-b", cutoff_at=_CUTOFF_AT
        )
        assert bob_card.system_schedule.sample_count == 2
        assert bob_card.personal_research.sample_count == 4
        assert bob_card.personal_research.hit_rate_ratio == pytest.approx(0.0)

        anon_card = await build_isolated_outcome_scorecard(
            db, canonical_id=canonical_id, current_user_id=None, cutoff_at=_CUTOFF_AT
        )
        assert anon_card.system_schedule.sample_count == 2
        assert anon_card.personal_research.sample_count == 0
        await db.commit()


@pytest.mark.asyncio
async def test_rag_and_scorecard_context_integrates_with_evidence_registry_and_multi_agent_engine(
    session_maker: async_sessionmaker[AsyncSession],
) -> None:
    """Verified KB snapshot facts and isolated scorecard facts bind cleanly to EvidenceRegistry & 4-stage engine."""
    identity, snapshot, decision, tfs, _base_reg = _build_asset_fixture("stock")
    canonical_id = identity.canonical_id
    async with session_maker() as db:
        await _seed_users_and_kbs(db)
        db.add(
            KBDocument(
                id="doc-ma-rag",
                knowledge_base_id="kb-alice",
                title="高端白酒批价跟踪笔记",
                content="批价结构保持稳定，直销占比稳步提升。",
                created_at=_PRE_CUTOFF_NAIVE,
                updated_at=_PRE_CUTOFF_NAIVE,
            )
        )
        await db.flush()
        await freeze_document_chunk_snapshots(
            db, document_id="doc-ma-rag", current_user_id="user-a", indexed_at=_PRE_CUTOFF_UTC
        )
        combined_ctx = await build_rag_and_scorecard_context(
            db,
            canonical_id=canonical_id,
            current_user_id="user-a",
            cutoff_at=_CUTOFF_AT,
            query="白酒批价",
        )
        assert len(combined_ctx.rag.chunks) == 1

    outline = asset_report_outline("stock")
    required_ids = tuple(sec_id for sec_id, _ in outline)
    extra_facts = combined_ctx.to_evidence_facts(
        snapshot_content_hash=snapshot.content_hash, canonical_id=canonical_id
    )
    registry = build_evidence_registry(
        snapshot=snapshot,
        published_decision=decision,
        required_section_ids=required_ids,
        term_forecasts=tfs,
        extra_facts=extra_facts,
    )
    kb_fact = next(
        f for f in registry.payload.entries.values() if f.evidence_kind == "kb_chunk_snapshot"
    )
    det_sections = build_asset_report_sections(snapshot=snapshot, published_decision=decision)
    seen_rag_contexts: list[dict[str, Any]] = []

    async def _stub_llm(prompt: str) -> str:
        parsed_prompt = json.loads(prompt)
        if "rag_and_scorecard_context" in parsed_prompt:
            seen_rag_contexts.append(parsed_prompt["rag_and_scorecard_context"])
        sections_out = [
            {
                "section_id": item["section_id"],
                "title": item["title"],
                "markdown": "结合个人知识库历史快照与公开市场观测，渠道结构维持平稳。",
                "evidence_ids": [kb_fact.evidence_id],
                "claims": [],
            }
            for item in parsed_prompt.get("target_sections", [])
        ]
        return json.dumps(
            {"notes": f"{parsed_prompt['agent_id']}:ok", "sections": sections_out},
            ensure_ascii=False,
        )

    engine = DomainMultiAgentEngine()
    ma_res = await engine.run(
        task_id="task-rag-e2e",
        user_id="user-a",
        identity=identity,
        published_decision=decision,
        deterministic_sections=det_sections,
        evidence_registry=registry,
        disclosure_mode="STANDARD_PUBLIC",
        call_llm=_stub_llm,
        depth_tier="FAST",
        locale="zh-CN",
        rag_prompt_context=combined_ctx.to_prompt_context(),
    )
    assert len(seen_rag_contexts) >= 4
    assert ma_res.degraded_section_count == 0
    pub_meta = ma_res.to_public_metadata()
    assert any("bull_researcher" in k for k in pub_meta["debate_summary"])
    assert any("bear_researcher" in k for k in pub_meta["debate_summary"])

    payload = sanitize_payload_for_disclosure_mode(
        {
            **build_report_payload(
                identity=identity,
                published_decision=decision,
                sections=ma_res.sections,
                term_forecasts=tfs,
            ),
            "disclosure_mode": "STANDARD_PUBLIC",
            "agent_pipeline": pub_meta,
        },
        disclosure_mode="STANDARD_PUBLIC",
    )
    verdict = verify_public_payload(
        payload,
        evidence_registry=registry,
        require_external_registry=True,
        required_section_ids=required_ids,
        disclosure_mode="STANDARD_PUBLIC",
    )
    assert verdict.passed, verdict.violations
