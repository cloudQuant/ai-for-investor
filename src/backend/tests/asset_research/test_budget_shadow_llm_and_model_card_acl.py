"""IT209-06: Crash-safe durable AI budget ledger, shadow single-stage LLM, and model-card ACL."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.db.database import async_session_maker
from app.models.asset_forecast import AIBudgetReservation
from app.models.asset_research import (
    AssetAnalysisTask,
    AssetDataSourceRegistry,
    AssetModelRegistry,
    AssetSignalPrediction,
)
from app.models.user import User
from app.schemas.asset_research import (
    AssetAnalysisCreateRequest,
    FuturesIdentityDetails,
    InstrumentIdentity,
    PositionContextCreateRequest,
    PromotionScope,
    RawAssetSnapshot,
)
from app.services.ai_observability.budget import (
    AIBudgetExceededError,
    AIBudgetService,
    AssetResearchTierBudget,
)
from app.services.asset_research.compliance import AssetResearchCompliancePolicy
from app.services.asset_research.llm_guardrails import LlmBudgetLimits
from app.services.asset_research.llm_provider import AssetResearchLlmConfig
from app.services.asset_research.orchestrator import AssetResearchOrchestrator
from app.services.asset_research.report_assembly import assemble_verified_asset_report


class _FuturesFixtureAdapter:
    declared_source_ids = ("it209-futures-fixture",)

    async def collect(
        self, identity: InstrumentIdentity, *, cutoff_at: datetime
    ) -> RawAssetSnapshot:
        return RawAssetSnapshot(
            identity=identity,
            cutoff_at=cutoff_at,
            retrieved_at=cutoff_at,
            raw_schema_version="futures-v1",
            raw_fields={
                "futures": {
                    "settlement_price": 3950.0,
                    "cost_snapshot": {
                        "cost_model_version": "futures-cost-v1",
                        "total_cost_rate": 0.0003,
                    },
                }
            },
            history_rows=[
                {"date": "2026-07-31", "close": 3920.0},
                {"date": "2026-08-01", "close": 3950.0},
            ],
            source_manifest={
                "source_id": "it209-futures-fixture",
                "provider": "it209-futures-fixture",
                "jurisdictions": ["CN"],
                "capabilities": ["price", "contract_calendar"],
            },
            license_tags=["research-v1"],
            content_hash="d" * 64,
        )


def _futures_identity(suffix: str) -> InstrumentIdentity:
    return InstrumentIdentity(
        asset_type="futures",
        identity_level="CONTRACT",
        canonical_id=f"futures:CFFEX:IF2609_{suffix}:CNY",
        display_symbol=f"IF2609_{suffix}",
        name="沪深300期货测试合约",
        venue="CFFEX",
        currency="CNY",
        timezone="Asia/Shanghai",
        identifier_type="CONTRACT_CODE",
        identifier_value=f"IF2609_{suffix}",
        product_type="FUTURE",
        metadata_version="futures-v1",
        details=FuturesIdentityDetails(
            product_code="IF",
            contract_month="2609",
            expiry_at="2027-09-18T07:15:00+00:00",
            contract_multiplier="300",
            trading_calendar_id="CFFEX",
        ),
    )


@pytest.mark.asyncio
async def test_budget_reservation_last_quota_contention_and_conservative_crash_recovery() -> None:
    """Two concurrent workers racing for the last quota serialize atomically; post-dispatch timeouts charge conservatively."""
    suffix = uuid4().hex[:8]
    tier_budget = AssetResearchTierBudget(
        depth_tier="FAST",
        per_task_tokens=15000,
        per_task_cost_usd=Decimal("0.08"),
        user_daily_tokens=10000,
        user_daily_cost_usd=Decimal("0.06"),
        global_daily_tokens=10000,
        global_daily_cost_usd=Decimal("0.06"),
    )
    service = AIBudgetService(tier_budget_override=tier_budget)

    async with async_session_maker() as db:
        user = User(
            username=f"budget_user_{suffix}",
            email=f"budget_{suffix}@example.test",
            hashed_password="hash",
        )
        db.add(user)
        await db.commit()
        user_id = user.id

    # 1. Two concurrent tasks contend for the last 6,000 tokens / $0.04 out of a 10,000 token / $0.06 daily pool.
    results = await asyncio.gather(
        service.reserve_budget(
            task_id=f"task-race-a-{suffix}",
            stage_id="stage1",
            agent_id="agent_a",
            attempt_no=1,
            user_id=user_id,
            requested_tokens=6000,
            requested_cost_usd=Decimal("0.04"),
            lease_seconds=60,
        ),
        service.reserve_budget(
            task_id=f"task-race-b-{suffix}",
            stage_id="stage1",
            agent_id="agent_b",
            attempt_no=1,
            user_id=user_id,
            requested_tokens=6000,
            requested_cost_usd=Decimal("0.04"),
            lease_seconds=60,
        ),
        return_exceptions=True,
    )
    successes = [r for r in results if not isinstance(r, BaseException)]
    failures = [r for r in results if isinstance(r, AIBudgetExceededError)]
    assert len(successes) == 1
    assert len(failures) == 1

    winner = successes[0]

    # 2. Undispatched failure releases the quota cleanly.
    status_after_release = await service.release_or_conservative_charge(
        reservation_id=winner.reservation_id
    )
    assert status_after_release == "RELEASED"

    # 3. Now another reservation succeeds, marks provider dispatched, then suffers an upstream timeout / lease expiry.
    dispatched = await service.reserve_budget(
        task_id=f"task-timeout-{suffix}",
        stage_id="stage1",
        agent_id="agent_timeout",
        attempt_no=1,
        user_id=user_id,
        requested_tokens=6500,
        requested_cost_usd=Decimal("0.045"),
        lease_seconds=10,
    )
    await service.mark_provider_dispatched(
        reservation_id=dispatched.reservation_id,
        provider_request_id=f"req-{suffix}",
    )
    swept = await service.sweep_expired_reservations(now=datetime.now(UTC) + timedelta(seconds=30))
    assert swept["conservative_charged"] >= 1

    async with async_session_maker() as db:
        row = await db.get(AIBudgetReservation, dispatched.reservation_id)
        assert row is not None
        assert row.status == "OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED"

    # Because 6,500 tokens are conservatively charged, a 5,000-token follow-up exceeds the 10,000 daily cap!
    with pytest.raises(AIBudgetExceededError):
        await service.reserve_budget(
            task_id=f"task-after-timeout-{suffix}",
            stage_id="stage1",
            agent_id="agent_next",
            attempt_no=1,
            user_id=user_id,
            requested_tokens=5000,
            requested_cost_usd=Decimal("0.02"),
        )

    # Late idempotent reconciliation with actual usage (2,000 tokens / $0.01) settles the reservation and restores remaining quota.
    await service.settle_reservation(
        reservation_id=dispatched.reservation_id,
        actual_tokens=2000,
        actual_cost_usd=Decimal("0.01"),
    )
    recovered = await service.reserve_budget(
        task_id=f"task-after-reconcile-{suffix}",
        stage_id="stage1",
        agent_id="agent_next",
        attempt_no=1,
        user_id=user_id,
        requested_tokens=5000,
        requested_cost_usd=Decimal("0.02"),
    )
    assert recovered.status == "RESERVED"


@pytest.mark.asyncio
async def test_shadow_single_stage_llm_keeps_public_report_deterministic_until_enabled() -> None:
    """In 209A default shadow mode, verified LLM output is audited internally while public report stays deterministic."""
    suffix = uuid4().hex[:8]
    cutoff = datetime.now(UTC) - timedelta(days=3)
    identity = _futures_identity(suffix)

    async with async_session_maker() as db:
        user = User(
            username=f"shadow_llm_{suffix}",
            email=f"shadow_{suffix}@example.test",
            hashed_password="hash",
        )
        db.add(user)
        db.add(
            AssetDataSourceRegistry(
                source_id="it209-futures-fixture",
                asset_types=["futures"],
                jurisdictions=["CN", "GLOBAL"],
                license_status="APPROVED",
                allowed_uses=["RESEARCH_ONLY"],
                redistribution_policy="NO_REDISTRIBUTION",
                derived_data_policy="ALLOWED",
                retention_policy="research-v1",
                effective_from=datetime(2020, 1, 1, tzinfo=UTC),
                freshness_sla={},
                enabled=True,
            )
        )
        await db.flush()

        orchestrator = AssetResearchOrchestrator(db, data_adapter=_FuturesFixtureAdapter())
        instrument = await orchestrator.persist_identity(
            identity, valid_from=datetime(2020, 1, 1, tzinfo=UTC)
        )
        task = AssetAnalysisTask(
            user_id=user.id,
            owner_scope="USER",
            instrument_id=instrument.id,
            asset_type="futures",
            canonical_id=identity.canonical_id,
            identity_version=identity.metadata_version,
            request_json={"request_options": {"depth_tier": "FAST"}},
            position_context="UNKNOWN",
            horizon_code="session-1d",
            status="SUCCEEDED",
            progress=100,
        )
        db.add(task)
        await db.commit()

        plugin = orchestrator.registry.get("futures")
        raw_snapshot = await _FuturesFixtureAdapter().collect(identity, cutoff_at=cutoff)
        quality = plugin.assess_quality(raw_snapshot)
        eligible = plugin.promote_snapshot(raw_snapshot, quality)
        features = plugin.compute_features(eligible) if eligible is not None else None
        candidate = plugin.make_decision(
            features,
            quality,
            position_context="UNKNOWN",
            horizon_code="session-1d",
            snapshot=raw_snapshot,
        )
        published = candidate.model_copy(
            update={
                "recommendation": "HOLD",
                "actionability": "RESEARCH_ONLY",
                "trade_intent": "NONE",
                "confidence": None,
                "prediction_heads": [],
                "primary_head_code": None,
            }
        )
        deterministic_sections = plugin.build_report_sections(raw_snapshot, published)

        async def _valid_stub_llm(prompt: str) -> str:
            parsed = json.loads(prompt)
            ev_id = parsed["source_evidence_ids"][0]
            return json.dumps(
                {
                    "sections": [
                        {
                            "section_id": sec_id,
                            "title": title,
                            "markdown": f"LLM影子验证章节（{sec_id}）：保持中性观察，无未绑定裸数值。",
                            "evidence_ids": [ev_id],
                            "claims": [],
                        }
                        for sec_id, title in parsed["outline"]
                    ]
                },
                ensure_ascii=False,
            )

        shadow_cfg = AssetResearchLlmConfig(
            enabled=True,
            public_output_enabled=False,
            model="stub/shadow-model",
            provider="stub",
            base_url=None,
            api_key=None,
            max_tokens=1024,
            budget_limits=LlmBudgetLimits(
                per_task_tokens=15000,
                daily_tokens=100000,
                monthly_tokens=1000000,
                per_task_cost_usd=0.08,
                daily_cost_usd=1.0,
                monthly_cost_usd=10.0,
            ),
        )
        assembled_shadow = await assemble_verified_asset_report(
            task=task,
            prediction_id=f"pred-{suffix}",
            identity=identity,
            raw_snapshot=raw_snapshot,
            published_decision=published,
            deterministic_sections=deterministic_sections,
            compliance_policy=AssetResearchCompliancePolicy(
                operator_jurisdiction="CN",
                directional_fx_crypto_enabled=False,
            ),
            llm_config=shadow_cfg,
            llm_call_override=_valid_stub_llm,
        )
        assert assembled_shadow.shadow_llm_status == "SHADOW_VERIFIED_PUBLIC_DETERMINISTIC"
        assert assembled_shadow.report.report_version == "v1"
        assert "LLM影子验证章节" not in assembled_shadow.report.rendered_markdown


@pytest.mark.asyncio
async def test_prediction_model_cards_enforce_multitenant_acl_and_position_downgrade() -> None:
    """User B cannot read User A's private prediction model card; owner and PUBLIC_SHADOW succeed; expired snapshot downgrades."""
    suffix = uuid4().hex[:8]
    cutoff = datetime.now(UTC) - timedelta(hours=2)
    identity = _futures_identity(suffix)

    async with async_session_maker() as db:
        user_a = User(
            username=f"owner_a_{suffix}",
            email=f"owner_a_{suffix}@example.test",
            hashed_password="hash",
        )
        user_b = User(
            username=f"other_b_{suffix}",
            email=f"other_b_{suffix}@example.test",
            hashed_password="hash",
        )
        db.add_all([user_a, user_b])
        db.add(
            AssetDataSourceRegistry(
                source_id="it209-futures-fixture",
                asset_types=["futures"],
                jurisdictions=["CN", "GLOBAL"],
                license_status="APPROVED",
                allowed_uses=["RESEARCH_ONLY"],
                redistribution_policy="NO_REDISTRIBUTION",
                derived_data_policy="ALLOWED",
                retention_policy="research-v1",
                effective_from=datetime(2020, 1, 1, tzinfo=UTC),
                freshness_sla={},
                enabled=True,
            )
        )
        await db.flush()

        orchestrator = AssetResearchOrchestrator(db, data_adapter=_FuturesFixtureAdapter())
        await orchestrator.persist_identity(identity, valid_from=datetime(2020, 1, 1, tzinfo=UTC))

        # User A creates a LONG position context snapshot that expires in +1 hour, then runs task at +3 hours (expired -> downgraded!).
        snap = await orchestrator.create_position_context(
            user_id=user_a.id,
            request=PositionContextCreateRequest(
                canonical_id=identity.canonical_id,
                position_context="LONG",
                long_quantity=Decimal("2"),
                short_quantity=Decimal("0"),
                as_of_at=cutoff,
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            ),
        )
        queued_task = await orchestrator.create_pending(
            user_id=user_a.id,
            request=AssetAnalysisCreateRequest(
                asset_type="futures",
                canonical_id=identity.canonical_id,
                position_context="LONG",
                position_context_snapshot_id=snap.id,
            ),
        )
        instrument = await orchestrator._current_instrument(
            canonical_id=identity.canonical_id,
            asset_type="futures",
        )
        completed_task = await orchestrator._run_task(
            queued_task,
            instrument,
            cutoff_at=datetime.now(UTC) + timedelta(hours=3),
        )
        assert completed_task.status == "SUCCEEDED"

        res_a = await orchestrator.get_result(user_id=user_a.id, task_id=completed_task.id)
        assert res_a is not None and res_a.prediction_id is not None
        assert res_a.published_decision is not None
        assert res_a.published_decision.position_context == "UNKNOWN"
        assert "COMMON.POSITION_CONTEXT_DOWNGRADED" in res_a.published_decision.reason_codes

        pred_a = await db.get(AssetSignalPrediction, res_a.prediction_id)
        assert pred_a is not None
        primary_head = pred_a.candidate_decision_json["prediction_heads"][0]
        primary_head_hash = primary_head["head_spec_hash"]
        primary_head_code = primary_head["head_code"]

        scope = PromotionScope(
            scope_type="INSTRUMENT_SPECIFIC",
            asset_type="futures",
            instrument_class="FUTURE",
            canonical_id=identity.canonical_id,
            venue="CFFEX",
            product_type="FUTURE",
            signal_head=primary_head_code,
            horizon_code=pred_a.horizon_code,
        )
        registry_row = AssetModelRegistry(
            promotion_scope_key=scope.scope_key(),
            promotion_scope_type=scope.scope_type,
            asset_type="futures",
            instrument_class="FUTURE",
            canonical_id_scope=identity.canonical_id,
            venue_scope="CFFEX",
            product_type_scope="FUTURE",
            scope_parameters_json=scope.model_dump(mode="json"),
            signal_head=primary_head_code,
            horizon_code=pred_a.horizon_code,
            head_spec_hash=primary_head_hash,
            target_spec_version="v1",
            scoreability_rule_version="v1",
            baseline_version="v1",
            policy_version=orchestrator.POLICY_VERSION,
            model_version=orchestrator.MODEL_VERSION,
            probability_artifact_hash="1" * 64,
            calibration_version=orchestrator.CALIBRATION_VERSION,
            calibration_artifact_hash="2" * 64,
            training_cutoff_at=datetime(2026, 7, 1, tzinfo=UTC),
            status="SHADOW",
            metrics_json={
                "all_attempts_manifest_hash": "3" * 64,
                "model_card_hash": "4" * 64,
                "limitations": ["仅适用于单合约到期前窗口"],
                "failure_modes": ["交易所临时提高保证金"],
            },
            approval_set_json={
                "model_quality": {"owner": "quant-team", "secret_token": "never-expose"}
            },
        )
        db.add(registry_row)

        # Also insert a PUBLIC_SHADOW system prediction to verify public read access.
        public_pred = AssetSignalPrediction(
            prediction_key=f"pub-{suffix}".ljust(64, "0"),
            decision_input_hash="5" * 64,
            owner_scope="PUBLIC_SHADOW",
            user_id=None,
            instrument_id=instrument.id,
            asset_type="futures",
            canonical_id=identity.canonical_id,
            identity_version=identity.metadata_version,
            as_of_at=cutoff,
            horizon_code=pred_a.horizon_code,
            horizon_spec_json={},
            position_context="UNKNOWN",
            candidate_decision_json=pred_a.candidate_decision_json,
            published_decision_json=pred_a.published_decision_json,
            actionability="RESEARCH_ONLY",
            quality_status="ELIGIBLE",
            quality_json={},
            snapshot_id=pred_a.snapshot_id,
            head_spec_set_hash=pred_a.head_spec_set_hash,
            feature_version=pred_a.feature_version,
            policy_version=pred_a.policy_version,
            model_version=pred_a.model_version,
            calibration_version=pred_a.calibration_version,
            capability_version=pred_a.capability_version,
            compliance_policy_version=pred_a.compliance_policy_version,
            cutoff_policy_version=pred_a.cutoff_policy_version,
            cost_snapshot_json={},
        )
        db.add(public_pred)
        await db.flush()

        # User A reads own prediction model card -> succeeds and redacts approval secrets.
        cards_a = await orchestrator.get_prediction_model_cards(
            user_id=user_a.id,
            prediction_id=pred_a.id,
        )
        assert cards_a is not None and len(cards_a) == 1
        assert cards_a[0].owner == "quant-team"
        assert cards_a[0].evaluation_manifest_hash == "3" * 64
        assert "never-expose" not in json.dumps(cards_a[0].model_dump(mode="json"))

        # User B reading User A's private prediction model card -> strictly rejected (None -> HTTP 404)!
        cards_b_on_a = await orchestrator.get_prediction_model_cards(
            user_id=user_b.id,
            prediction_id=pred_a.id,
        )
        assert cards_b_on_a is None

        # User B reading PUBLIC_SHADOW system prediction model card -> allowed!
        cards_b_on_public = await orchestrator.get_prediction_model_cards(
            user_id=user_b.id,
            prediction_id=public_pred.id,
        )
        assert cards_b_on_public is not None and len(cards_b_on_public) == 1
