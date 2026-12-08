"""IT209-05: Immutable EvidenceRegistry, external NumericClaim verifier, and jurisdiction visibility."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.db.database import async_session_maker
from app.models.asset_research import AssetAnalysisReport, AssetDataSourceRegistry
from app.models.knowledge_base import KBDocument, KnowledgeBase
from app.models.user import User
from app.schemas.asset_research import (
    AssetAnalysisCreateRequest,
    BondIdentityDetails,
    BondResearchDetails,
    CryptoProductIdentityDetails,
    EvidenceFactRecord,
    InstrumentIdentity,
    NumericClaim,
    RawAssetSnapshot,
    ReportSection,
    ResearchDecision,
)
from app.services.asset_research.artifacts import (
    AssetResearchArtifactError,
    AssetResearchReportArtifactsService,
)
from app.services.asset_research.citation_verifier import (
    verify_public_payload,
    verify_section_citations,
)
from app.services.asset_research.compliance import (
    AssetResearchCompliancePolicy,
    sanitize_payload_for_disclosure_mode,
)
from app.services.asset_research.evidence_registry import build_evidence_registry
from app.services.asset_research.orchestrator import AssetResearchOrchestrator
from app.services.asset_research.reports import build_report_payload


def _bond_snapshot(cutoff_at: datetime) -> RawAssetSnapshot:
    identity = InstrumentIdentity(
        asset_type="bond",
        identity_level="PRODUCT",
        canonical_id="bond:XSHG:019709:CNY",
        display_symbol="019709",
        name="23国债16",
        venue="XSHG",
        currency="CNY",
        timezone="Asia/Shanghai",
        identifier_type="BOND_CODE",
        identifier_value="019709",
        product_type="GOVERNMENT_BOND",
        metadata_version="bond-v1",
        details=BondIdentityDetails(
            bond_identity_kind="LISTING",
            issuer_id="CN_MOF",
            maturity_date="2028-07-15",
            settlement_calendar_id="SSE",
        ),
    )
    return RawAssetSnapshot(
        identity=identity,
        cutoff_at=cutoff_at,
        retrieved_at=cutoff_at,
        raw_schema_version="bond-v1",
        raw_fields={"bond": {"dirty_price": 102.35, "ytm": 0.0235}},
        history_rows=[{"date": "2026-08-01", "close": 102.35}],
        source_manifest={
            "source_id": "fixture-bond",
            "license_status": "APPROVED",
            "jurisdictions": ["CN"],
        },
        license_tags=["research-v1"],
        content_hash="a" * 64,
    )


def _bond_decision() -> ResearchDecision:
    return ResearchDecision(
        asset_type="bond",
        market_view="INDETERMINATE",
        normalized_direction="INDETERMINATE",
        position_context="UNKNOWN",
        horizon_code="7d",
        quality_status="ELIGIBLE",
        recommendation="HOLD",
        actionability="RESEARCH_ONLY",
        trade_intent="NONE",
        reason_codes=["COMMON.MODEL_NOT_PROMOTED"],
        asset_details=BondResearchDetails(
            price_basis="OFFICIAL_VALUATION",
            clean_price=101.2,
            dirty_price=102.35,
            yield_to_maturity=0.0235,
            modified_duration=3.8,
        ),
        execution_disabled=True,
    )


def test_external_registry_blocks_self_referential_payload_and_validates_claims() -> None:
    """Reject missing external registry, wrong value, unit mismatch, wrong horizon, and unbound prose numbers."""
    cutoff = datetime(2026, 8, 1, 9, 0, tzinfo=UTC)
    snapshot = _bond_snapshot(cutoff)
    decision = _bond_decision()

    ratio_fact = EvidenceFactRecord(
        evidence_id="term:7d:return_ratio",
        evidence_kind="term_forecast",
        canonical_id=snapshot.identity.canonical_id,
        as_of_at=cutoff,
        metric_code="bond.dirty_total_return_ratio",
        horizon_code="7d",
        numeric_value=0.15,
        unit="ratio",
        source_snapshot_hash=snapshot.content_hash,
    )
    registry = build_evidence_registry(
        snapshot=snapshot,
        published_decision=decision,
        required_section_ids=("public_decision", "valuation"),
        extra_facts=(ratio_fact,),
    )

    # 1. Missing external registry when require_external_registry=True fails closed.
    forged_payload = {
        "meta": {"canonical_id": snapshot.identity.canonical_id, "asset_type": "bond"},
        "published_decision": decision.model_dump(mode="json"),
        "sections": [
            {
                "section_id": "public_decision",
                "title": "公开建议",
                "markdown": "HOLD",
                "evidence_ids": ["forged:self-invented-id"],
            }
        ],
    }
    no_reg_verdict = verify_public_payload(forged_payload, require_external_registry=True)
    assert not no_reg_verdict.passed
    assert no_reg_verdict.registry_error == "EXTERNAL_EVIDENCE_REGISTRY_REQUIRED"

    forged_verdict = verify_public_payload(
        forged_payload,
        evidence_registry=registry,
        require_external_registry=True,
    )
    assert not forged_verdict.passed
    assert "forged:self-invented-id" in forged_verdict.missing_evidence_ids
    assert "valuation" in forged_verdict.missing_required_sections

    # 2. Real evidence_id but wrong numeric value (0.22 != 0.15).
    wrong_val_section = ReportSection(
        section_id="valuation",
        title="估值",
        markdown="7d 回报预测为 22.0%。",
        evidence_ids=["term:7d:return_ratio"],
        claims=[
            NumericClaim(
                claim_id="c-val",
                metric_code="bond.dirty_total_return_ratio",
                horizon_code="7d",
                value=0.22,
                unit="ratio",
                canonical_id=snapshot.identity.canonical_id,
                evidence_id="term:7d:return_ratio",
            )
        ],
    )
    verdict_val = verify_section_citations(
        [wrong_val_section],
        evidence_registry=registry,
        required_section_ids=("valuation",),
    )
    assert not verdict_val.passed
    assert any("VALUE_OUT_OF_TOLERANCE" in item for item in verdict_val.claim_violations)

    # 3. Same numeric value (0.15) but wrong unit ('bps' instead of 'ratio').
    wrong_unit_section = ReportSection(
        section_id="valuation",
        title="估值",
        markdown="变动 0.15 bps。",
        evidence_ids=["term:7d:return_ratio"],
        claims=[
            NumericClaim(
                claim_id="c-unit",
                metric_code="bond.dirty_total_return_ratio",
                horizon_code="7d",
                value=0.15,
                unit="bps",
                canonical_id=snapshot.identity.canonical_id,
                evidence_id="term:7d:return_ratio",
            )
        ],
    )
    verdict_unit = verify_section_citations(
        [wrong_unit_section],
        evidence_registry=registry,
        required_section_ids=("valuation",),
    )
    assert not verdict_unit.passed
    assert any("UNIT_MISMATCH" in item for item in verdict_unit.claim_violations)

    # 4. Wrong horizon ('30d' instead of '7d').
    wrong_horizon_section = ReportSection(
        section_id="valuation",
        title="估值",
        markdown="30d 回报 15.0%。",
        evidence_ids=["term:7d:return_ratio"],
        claims=[
            NumericClaim(
                claim_id="c-h",
                metric_code="bond.dirty_total_return_ratio",
                horizon_code="30d",
                value=0.15,
                unit="ratio",
                canonical_id=snapshot.identity.canonical_id,
                evidence_id="term:7d:return_ratio",
            )
        ],
    )
    verdict_horizon = verify_section_citations(
        [wrong_horizon_section],
        evidence_registry=registry,
        required_section_ids=("valuation",),
    )
    assert not verdict_horizon.passed
    assert any("HORIZON_MISMATCH" in item for item in verdict_horizon.claim_violations)

    # 5. Unbound bare percentage / currency / bps in free narrative text.
    unbound_section = ReportSection(
        section_id="valuation",
        title="估值",
        markdown="预计未来 7d 上涨概率为 78.5%，目标价 108.50 CNY，信用利差收窄 25 bps。",
        evidence_ids=["term:7d:return_ratio"],
        claims=[],
    )
    verdict_unbound = verify_section_citations(
        [unbound_section],
        evidence_registry=registry,
        required_section_ids=("valuation",),
    )
    assert not verdict_unbound.passed
    assert verdict_unbound.unbound_numeric_sections == ("valuation",)

    # 6. Valid normal narrative + properly bound NumericClaim passes cleanly (zero false positives).
    valid_decision_sec = ReportSection(
        section_id="public_decision",
        title="公开建议",
        markdown="公开建议维持中性观察，本报告不构成买入建议，缺失信息不以 0 补齐。",
        evidence_ids=["term:7d:return_ratio"],
        claims=[],
    )
    valid_val_sec = ReportSection(
        section_id="valuation",
        title="估值与情景",
        markdown="基于截止 2026-08-01T09:00:00+00:00 的冻结快照，7d 预期全价总回报率为 15.0%。",
        evidence_ids=["term:7d:return_ratio"],
        claims=[
            NumericClaim(
                claim_id="c-valid",
                metric_code="bond.dirty_total_return_ratio",
                horizon_code="7d",
                value=0.15,
                unit="ratio",
                canonical_id=snapshot.identity.canonical_id,
                evidence_id="term:7d:return_ratio",
            )
        ],
    )
    valid_payload = build_report_payload(
        identity=snapshot.identity,
        published_decision=decision,
        sections=[valid_decision_sec, valid_val_sec],
    )
    verdict_ok = verify_public_payload(
        valid_payload,
        evidence_registry=registry,
        require_external_registry=True,
    )
    assert verdict_ok.passed is True


def test_restricted_jurisdiction_visibility_matrix_and_multilingual_directives() -> None:
    """Verify CN default REGION_RESTRICTED vs signed-off RESEARCH_DISTRIBUTION_ONLY and directive blocking."""
    cutoff = datetime(2026, 8, 1, 9, 0, tzinfo=UTC)
    snapshot = _bond_snapshot(cutoff)
    decision = _bond_decision()
    registry = build_evidence_registry(
        snapshot=snapshot,
        published_decision=decision,
        required_section_ids=("public_decision",),
        disclosure_mode="RESEARCH_DISTRIBUTION_ONLY",
    )
    first_ev_id = next(iter(registry.allowed_evidence_ids))

    for bad_text in (
        "当前点位建议买入并逢低加仓。",
        "Momentum confirms a strong buy setup; go long immediately.",
        "押し目での買い推奨・ロング推奨とする。",
    ):
        bad_sec = ReportSection(
            section_id="public_decision",
            title="结论",
            markdown=bad_text,
            evidence_ids=[first_ev_id],
        )
        verdict = verify_section_citations(
            [bad_sec],
            evidence_registry=registry,
            disclosure_mode="RESEARCH_DISTRIBUTION_ONLY",
        )
        assert not verdict.passed
        assert len(verdict.directive_violations) >= 1

    cn_default = AssetResearchCompliancePolicy(
        operator_jurisdiction="CN",
        directional_fx_crypto_enabled=False,
        restricted_distribution_view_approved=False,
    )
    cn_signed = AssetResearchCompliancePolicy(
        operator_jurisdiction="CN",
        directional_fx_crypto_enabled=False,
        restricted_distribution_view_approved=True,
    )
    assert (
        cn_default.disclosure_mode(asset_type="crypto", source_manifest={"jurisdictions": ["CN"]})
        == "REGION_RESTRICTED"
    )
    assert (
        cn_signed.disclosure_mode(asset_type="crypto", source_manifest={"jurisdictions": ["CN"]})
        == "RESEARCH_DISTRIBUTION_ONLY"
    )

    sample_payload = {
        "published_decision": {
            "recommendation": "BUY",
            "actionability": "ACTIONABLE",
            "trade_intent": "OPEN",
            "market_view": "BULLISH",
            "normalized_direction": "LONG",
            "confidence": 0.72,
            "execution_disabled": True,
        },
        "term_forecasts": [
            {
                "horizon_code": "7d",
                "up_probability": 0.55,
                "flat_probability": 0.20,
                "down_probability": 0.25,
                "gross_up_probability": 0.58,
                "quantiles": {"p10": -0.06, "p50": 0.02, "p90": 0.09},
                "direction": "LONG",
                "disclosure_tier": "OOF_CALIBRATED",
            }
        ],
    }

    restricted_out = sanitize_payload_for_disclosure_mode(
        sample_payload, disclosure_mode="REGION_RESTRICTED"
    )
    assert restricted_out["published_decision"]["actionability"] == "REGION_RESTRICTED"
    assert restricted_out["published_decision"]["recommendation"] == "AVOID"
    assert restricted_out["term_forecasts"][0]["up_probability"] is None
    assert restricted_out["term_forecasts"][0]["quantiles"] is None
    assert restricted_out["term_forecasts"][0]["direction"] == "INDETERMINATE"

    dist_only_out = sanitize_payload_for_disclosure_mode(
        sample_payload, disclosure_mode="RESEARCH_DISTRIBUTION_ONLY"
    )
    assert dist_only_out["published_decision"]["actionability"] == "RESEARCH_ONLY"
    assert dist_only_out["published_decision"]["recommendation"] == "HOLD"
    assert dist_only_out["published_decision"]["trade_intent"] == "NONE"
    assert dist_only_out["term_forecasts"][0]["up_probability"] == pytest.approx(0.55)
    assert dist_only_out["term_forecasts"][0]["quantiles"]["p50"] == pytest.approx(0.02)


class _CryptoFixtureAdapter:
    declared_source_ids = ("crypto-fixture",)

    async def collect(
        self, identity: InstrumentIdentity, *, cutoff_at: datetime
    ) -> RawAssetSnapshot:
        return RawAssetSnapshot(
            identity=identity,
            cutoff_at=cutoff_at,
            retrieved_at=cutoff_at,
            raw_schema_version="crypto-v1",
            raw_fields={
                "crypto": {
                    "price": 62000.0,
                    "spread_bps": 4.0,
                    "venue_depth_usd": 5000000.0,
                    "cost_snapshot": {
                        "cost_model_version": "crypto-cost-v1",
                        "total_cost_rate": 0.001,
                    },
                }
            },
            history_rows=[
                {"date": "2026-07-31", "close": 61500.0},
                {"date": "2026-08-01", "close": 62000.0},
            ],
            source_manifest={
                "source_id": "crypto-fixture",
                "provider": "crypto-fixture",
                "jurisdictions": ["GLOBAL"],
                "capabilities": ["price", "liquidity", "venue_risk"],
            },
            license_tags=["research-v1"],
            content_hash="c" * 64,
        )


def _crypto_identity() -> InstrumentIdentity:
    return InstrumentIdentity(
        asset_type="crypto",
        identity_level="PRODUCT",
        canonical_id="crypto:BINANCE:BTCUSDT:SPOT:USDT",
        display_symbol="BTCUSDT",
        name="Bitcoin Spot USDT",
        venue="BINANCE",
        currency="USDT",
        timezone="UTC",
        identifier_type="VENUE_SYMBOL",
        identifier_value="BTCUSDT",
        product_type="SPOT",
        metadata_version="crypto-v1",
        details=CryptoProductIdentityDetails(
            base_asset_id="BTC",
            quote_asset_id="USDT",
            settlement_asset_id="USDT",
            market_type="SPOT",
            linear_or_inverse="NOT_APPLICABLE",
        ),
    )


@pytest.mark.asyncio
async def test_persisted_report_reverification_and_three_path_visibility_consistency(
    tmp_path,
) -> None:
    """API result, Markdown export, and KB publish share identical visibility and reject post-hoc tampering."""
    cutoff = datetime.now(UTC) - timedelta(days=5)
    async with async_session_maker() as db:
        user = User(
            username="it209_05_user",
            email="it209_05@example.test",
            hashed_password="hash",
        )
        db.add(user)
        db.add(
            AssetDataSourceRegistry(
                source_id="crypto-fixture",
                asset_types=["crypto"],
                jurisdictions=["GLOBAL"],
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
        kb = KnowledgeBase(owner_id=user.id, name="IT209证据重验知识库")
        db.add(kb)
        await db.flush()

        cn_policy = AssetResearchCompliancePolicy(
            operator_jurisdiction="CN",
            directional_fx_crypto_enabled=False,
            restricted_distribution_view_approved=False,
        )
        orchestrator = AssetResearchOrchestrator(
            db,
            data_adapter=_CryptoFixtureAdapter(),
            compliance_policy=cn_policy,
        )
        await orchestrator.persist_identity(
            _crypto_identity(),
            valid_from=datetime(2020, 1, 1, tzinfo=UTC),
        )
        task = await orchestrator.create_and_run(
            user_id=user.id,
            request=AssetAnalysisCreateRequest(
                asset_type="crypto",
                canonical_id="crypto:BINANCE:BTCUSDT:SPOT:USDT",
            ),
            cutoff_at=cutoff,
        )
        api_result = await orchestrator.get_result(user_id=user.id, task_id=task.id)
        assert api_result is not None and api_result.report_id is not None

        report = await db.get(AssetAnalysisReport, api_result.report_id)
        assert report is not None
        assert report.report_schema_version == "v2"
        assert report.disclosure_mode == "REGION_RESTRICTED"
        assert report.evidence_registry_hash is not None
        assert len(report.evidence_registry_hash) == 64

        artifacts = AssetResearchReportArtifactsService(db, storage_root=tmp_path)
        report_payload = artifacts.public_report_payload(report)
        assert api_result.published_decision is not None
        assert (
            api_result.published_decision.actionability
            == report_payload["published_decision"]["actionability"]
            == "REGION_RESTRICTED"
        )
        assert (
            api_result.published_decision.recommendation
            == report_payload["published_decision"]["recommendation"]
            == "AVOID"
        )

        # Valid export & KB publish pass frozen EvidenceRegistry re-verification.
        export_ok = await artifacts.request_export(
            user_id=user.id,
            report_id=report.id,
            export_format="MARKDOWN",
        )
        assert export_ok.status == "SUCCEEDED"
        exported_md = (tmp_path / str(export_ok.storage_uri)).read_text(encoding="utf-8")
        assert "REGION_RESTRICTED" in exported_md

        pub_ok = await artifacts.publish(
            user_id=user.id,
            report_id=report.id,
            target_type="KNOWLEDGE_BASE",
            target_ref=kb.id,
        )
        assert pub_ok.status == "SUCCEEDED"
        kb_doc = await db.get(KBDocument, pub_ok.external_ref)
        assert kb_doc is not None and kb_doc.content == exported_md

        # Post-hoc tampering with persisted narrative (injecting an unbound 88.5% probability) is caught on export & KB publish!
        tampered_sections = [dict(sec) for sec in report.sections_json["sections"]]
        tampered_sections[0] = {
            **tampered_sections[0],
            "markdown": "篡改注入未绑定预测：上涨概率 88.5%，建议买入！",
        }
        report.sections_json = {**report.sections_json, "sections": tampered_sections}
        await db.flush()

        tampered_export = await artifacts.request_export(
            user_id=user.id,
            report_id=report.id,
            export_format="MARKDOWN",
        )
        assert tampered_export.status == "FAILED"
        assert tampered_export.error_code == "REPORT_CITATION_INVALID"

        with pytest.raises(AssetResearchArtifactError, match="REPORT_CITATION_INVALID"):
            await artifacts.publish(
                user_id=user.id,
                report_id=report.id,
                target_type="KNOWLEDGE_BASE",
                target_ref=kb.id,
            )
