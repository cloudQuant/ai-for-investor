"""Crypto-specialized 4-agent attribution, NumericClaim binding, and jurisdiction compliance (`IT209-24`).

Implements PLAN.md §1.2 (`ADR-209-02` / `ADR-209-03`) & WP11:
1. Aligns 1-to-1 with `config/asset_research_agents.yaml` (`assets.crypto` 4 Stage-1 domain
   specialists + Stage 2 Bull/Bear debate + Stage 3 calibration/compliance officers + Stage 4
   chief synthesizer across all 12 crypto report outline sections).
2. Binds primary spot distribution facts (`crypto.binance_usdt_spot_return_ratio` or
   `crypto.composite_usd_spot_return_ratio`, unit `ratio` + reference/scenario price unit
   `USDT`/`USD`) and auxiliary projections (`crypto.stablecoin_depeg_bps` in `bps`,
   `crypto.perp_funding_cum_ratio` in `ratio`) exclusively through server-frozen
   `EvidenceRegistry` + `render_claim_placeholders` (`100%` unit & `1e-4` value verified).
3. Respects `SCENARIO_CONE_ONLY` (`N_eff < 10`): binds only quantile claims (`p10/p50/p90`)
   and zero directional probability claims when probabilities are nullified.
4. Enforces dual-state restricted-jurisdiction visibility:
   - Default restricted (`REGION_RESTRICTED`): hides direction and all `term_forecasts`
     distribution/auxiliary facts, locks `published_decision` to `AVOID / REGION_RESTRICTED /
     INDETERMINATE / NONE`.
   - Legal-signed (`RESEARCH_DISTRIBUTION_ONLY`): preserves objective `term_forecasts`
     quantiles, probabilities (where `N_eff >= 10`), and `depeg_bps / perp_funding` claims,
     while locking `published_decision` to `HOLD / RESEARCH_ONLY / INDETERMINATE / NONE` and
     blocking multi-lingual buy/sell/leverage directives.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from app.schemas.asset_research import (
    DisclosureMode,
    EvidenceFactRecord,
    NumericClaim,
    RawAssetSnapshot,
    ReportSection,
    ResearchDecision,
)
from app.services.asset_research.agents.stages import resolve_four_stage_plan
from app.services.asset_research.citation_verifier import (
    CitationVerification,
    verify_public_payload,
)
from app.services.asset_research.claim_renderer import (
    build_claim_from_fact,
    render_claim_placeholders,
)
from app.services.asset_research.compliance import (
    AssetResearchCompliancePolicy,
    sanitize_decision_for_disclosure_mode,
)
from app.services.asset_research.evidence_registry import (
    EvidenceRegistry,
    build_evidence_registry,
)
from app.services.asset_research.reports import (
    asset_report_outline,
    build_report_payload,
)

CRYPTO_PRIMARY_METRIC_CANDIDATES: Final[tuple[str, ...]] = (
    "crypto.composite_usd_spot_return_ratio",
    "crypto.binance_usdt_spot_return_ratio",
)
AUX_STABLECOIN_DEPEG_CODE: Final[str] = "crypto.stablecoin_depeg_bps"
AUX_PERP_FUNDING_CODE: Final[str] = "crypto.perp_funding_cum_ratio"

CRYPTO_STAGE1_SPECIALIST_IDS: Final[tuple[str, ...]] = (
    "crypto_microstructure_venue_analyst",
    "crypto_derivatives_funding_analyst",
    "crypto_onchain_tokenomics_analyst",
    "crypto_custody_depeg_analyst",
)


@dataclass(frozen=True, slots=True)
class CryptoAttributedReportBundle:
    """Verified crypto multi-agent report payload, frozen EvidenceRegistry, and audit trace."""

    disclosure_mode: DisclosureMode
    sanitized_decision: ResearchDecision
    evidence_registry: EvidenceRegistry
    sections: tuple[ReportSection, ...]
    section_provenance: dict[str, tuple[str, str]]
    public_payload: dict[str, Any]
    verification: CitationVerification


def _non_numeric_anchor_ids(registry: EvidenceRegistry) -> list[str]:
    anchors = [
        fact.evidence_id
        for fact in registry.payload.entries.values()
        if fact.evidence_kind in {"source_snapshot", "published_decision", "quality"}
    ]
    if anchors:
        return sorted(anchors)
    return sorted(registry.allowed_evidence_ids)[:1]


def _resolve_primary_metric_code(
    registry: EvidenceRegistry,
    term_forecasts: Sequence[Mapping[str, Any] | Any],
) -> str:
    for raw_tf in term_forecasts:
        tf: Mapping[str, Any] = (
            raw_tf.model_dump(mode="json")
            if hasattr(raw_tf, "model_dump")
            else (raw_tf if isinstance(raw_tf, Mapping) else {})
        )
        code = str(tf.get("primary_metric_code") or "").strip()
        if code:
            return code
    for candidate in CRYPTO_PRIMARY_METRIC_CANDIDATES:
        for h_code in ("30d", "7d", "1d", "90d", "180d", "365d"):
            if registry.find_fact(metric_code=candidate, horizon_code=h_code) is not None:
                return candidate
    return CRYPTO_PRIMARY_METRIC_CANDIDATES[1]


def _first_available_fact(
    registry: EvidenceRegistry,
    *,
    metric_codes: Sequence[str],
    horizons: Sequence[str | None],
    expected_unit: str | None = None,
) -> EvidenceFactRecord | None:
    for m_code in metric_codes:
        for h_code in horizons:
            fact = registry.find_fact(
                metric_code=m_code,
                horizon_code=h_code,
                unit=expected_unit,
            )
            if fact is not None:
                return fact
    return None


def _build_section_from_specs(
    *,
    section_id: str,
    title: str,
    stage_id: str,
    agent_id: str,
    registry: EvidenceRegistry,
    claim_specs: Sequence[tuple[str, EvidenceFactRecord, str]],
    static_lead: str,
    fallback_empty_note: str,
) -> ReportSection:
    anchor_ids = _non_numeric_anchor_ids(registry)
    if not claim_specs:
        return ReportSection(
            section_id=section_id,
            title=title,
            markdown=f"[{agent_id}] {static_lead}{fallback_empty_note}",
            evidence_ids=list(anchor_ids),
            claims=[],
        )

    claims: list[NumericClaim] = []
    evidence_ids: list[str] = list(anchor_ids)
    fragments: list[str] = []
    for idx, (label_text, fact, key_tag) in enumerate(claim_specs, start=1):
        cid = f"{section_id}_{key_tag}_{idx}"
        claim = build_claim_from_fact(
            fact,
            claim_id=cid,
            stage_id=stage_id,
            agent_id=agent_id,
        )
        claims.append(claim)
        if claim.evidence_id not in evidence_ids:
            evidence_ids.append(claim.evidence_id)
        h_prefix = f"{fact.horizon_code} " if fact.horizon_code else ""
        fragments.append(f"{h_prefix}{label_text}为 {{{{claim:{cid}}}}}")

    template = (
        f"[{agent_id}] {static_lead}"
        + "；".join(fragments)
        + "。研究记录严格锚定截止时点快照，不构成交易招揽或自动执行指令。"
    )
    rendered_md, errors = render_claim_placeholders(
        template,
        section_id=section_id,
        claims=claims,
        evidence_registry=registry,
    )
    if errors:
        raise ValueError(f"CRYPTO_CLAIM_RENDER_FAILED:{section_id}:{errors}")

    return ReportSection(
        section_id=section_id,
        title=title,
        markdown=rendered_md,
        evidence_ids=evidence_ids,
        claims=claims,
    )


def _select_section_claim_specs(
    *,
    section_id: str,
    primary_code: str,
    registry: EvidenceRegistry,
    disclosure_mode: DisclosureMode,
) -> tuple[str, str, list[tuple[str, EvidenceFactRecord, str]]]:
    """Select strictly verified domain facts for one crypto chapter under active disclosure mode."""
    if disclosure_mode == "REGION_RESTRICTED":
        return (
            "当前服务辖区执行受限披露治理，方向观点与多期限概率分位分布已隐藏。",
            "仅保留数据来源与合规状态说明，不展示价格目标或衍生品定量投影。",
            [],
        )

    specs: list[tuple[str, EvidenceFactRecord, str]] = []
    short_horizons = ("7d", "30d", "1d", "90d")
    long_horizons = ("180d", "365d")

    if section_id == "identity_product":
        ref_fact = _first_available_fact(
            registry,
            metric_codes=(f"{primary_code}.base_reference_value",),
            horizons=("1d", "7d", "30d"),
        )
        if ref_fact is not None:
            specs.append(("基准参考现货价", ref_fact, "base_px"))
        return (
            "已核验标的链上合约与现货计价基准物理隔离边界：",
            "当前快照未登记可公开基准现货参考价，保持置空。",
            specs,
        )

    if section_id in {"market", "microstructure"}:
        p50_short = _first_available_fact(
            registry,
            metric_codes=(f"{primary_code}.return_p50", primary_code),
            horizons=short_horizons,
            expected_unit="ratio",
        )
        px_short = _first_available_fact(
            registry,
            metric_codes=(f"{primary_code}.price_p50",),
            horizons=short_horizons,
        )
        spread_obs = _first_available_fact(
            registry,
            metric_codes=("crypto.spread_bps", "crypto.bid_ask_spread_bps"),
            horizons=(None, "1d", "30d"),
            expected_unit="bps",
        )
        if section_id == "market":
            if p50_short is not None:
                specs.append(("现货回报中位分位值", p50_short, "spot_p50"))
            if px_short is not None:
                specs.append(("现货等价情景中位值", px_short, "spot_px50"))
        else:
            if spread_obs is not None:
                specs.append(("跨所双边盘口价差", spread_obs, "spread_bps"))
            elif p50_short is not None:
                tau_fact = _first_available_fact(
                    registry,
                    metric_codes=(f"{primary_code}.neutral_band_tau",),
                    horizons=short_horizons,
                    expected_unit="ratio",
                )
                if tau_fact is not None:
                    specs.append(("扣费中性带阈值", tau_fact, "tau"))
        return (
            "跨场所现货流动性与微观结构核验：",
            "盘口深度属于前向归档特征，历史缺失项保持置空不补零。",
            specs,
        )

    if section_id == "derivatives":
        for h_code in ("7d", "30d", "180d"):
            fund_fact = registry.find_fact(
                metric_code=AUX_PERP_FUNDING_CODE,
                horizon_code=h_code,
                unit="ratio",
            )
            if fund_fact is not None:
                specs.append(("永续资金费累计率中位投影", fund_fact, f"funding_{h_code}"))
                if len(specs) >= 2:
                    break
        fund_p90 = _first_available_fact(
            registry,
            metric_codes=(f"{AUX_PERP_FUNDING_CODE}.p90",),
            horizons=("30d", "7d"),
            expected_unit="ratio",
        )
        if fund_p90 is not None:
            specs.append(("永续资金费累计率上分位边界", fund_p90, "funding_p90"))
        return (
            "衍生品资金费率与期现基差脆弱度归因：",
            "当前快照无已验证永续资金费率源，保持缺测披露。",
            specs,
        )

    if section_id in {"onchain", "tokenomics"}:
        obs_candidates = (
            ("crypto.active_addresses_count", "count", "链上活跃地址规模")
            if section_id == "onchain"
            else ("crypto.unlock_supply_ratio", "ratio", "周期解锁流通占比")
        )
        fact = _first_available_fact(
            registry,
            metric_codes=(obs_candidates[0],),
            horizons=(None, "30d"),
            expected_unit=obs_candidates[1],
        )
        if fact is not None:
            specs.append((obs_candidates[2], fact, "onchain_obs"))
        return (
            "链上供给结构与代币迁移解锁排期审视：",
            "前向归档窗口外不回填历史链上或解锁数值，维持定性治理边界。",
            specs,
        )

    if section_id in {"events", "custody_risk"}:
        for h_code in ("7d", "30d", "180d"):
            depeg_fact = registry.find_fact(
                metric_code=AUX_STABLECOIN_DEPEG_CODE,
                horizon_code=h_code,
                unit="bps",
            )
            if depeg_fact is not None:
                specs.append(("稳定币汇率偏离基点中位投影", depeg_fact, f"depeg_{h_code}"))
                if section_id == "events":
                    break
                if len(specs) >= 2:
                    break
        if section_id == "custody_risk":
            depeg_p90 = _first_available_fact(
                registry,
                metric_codes=(f"{AUX_STABLECOIN_DEPEG_CODE}.p90",),
                horizons=("30d", "7d"),
                expected_unit="bps",
            )
            if depeg_p90 is not None:
                specs.append(("稳定币脱锚压力上界", depeg_p90, "depeg_p90"))
        return (
            "稳定币锚定偏离、托管场所与跨链预言机风险核查：",
            "未获取到稳定币汇率偏离定量观测，维持风险警示。",
            specs,
        )

    if section_id in {"source_quality", "history"}:
        target_horizons = ("30d", "180d", "365d") if section_id == "history" else ("1d", "365d")
        for h_code in target_horizons:
            neff_fact = registry.find_fact(
                metric_code=f"{primary_code}.n_eff",
                horizon_code=h_code,
                unit="count",
            )
            if neff_fact is not None:
                specs.append(("活跃日期桶有效样本量", neff_fact, f"neff_{h_code}"))
        return (
            "多期限活跃成熟日期桶有效样本量与校准门禁审计：",
            "有效样本不足门槛的期限仅保留情景区间，不输出方向概率。",
            specs,
        )

    if section_id == "public_decision":
        cost_fact = _first_available_fact(
            registry,
            metric_codes=(f"{primary_code}.cost_rate_assumed",),
            horizons=("30d", "7d", "1d"),
            expected_unit="ratio",
        )
        if cost_fact is not None:
            specs.append(("双边假设摩擦成本率", cost_fact, "cost_rate"))
        lead = (
            "客观分布披露模式（锁定非方向性研究观察，不输出买卖倾向）："
            if disclosure_mode == "RESEARCH_DISTRIBUTION_ONLY"
            else "综合领域证据与校准分布形成公开研究摘要："
        )
        return (lead, "维持非执行研究记录。", specs)

    # `scenarios`: bind primary return cone (`p10/p50/p90`) + directional probability ONLY if registered (`N_eff >= 10`)
    for h_code in ("30d", *long_horizons):
        q10 = registry.find_fact(
            metric_code=f"{primary_code}.return_p10",
            horizon_code=h_code,
            unit="ratio",
        )
        q50 = registry.find_fact(
            metric_code=f"{primary_code}.return_p50",
            horizon_code=h_code,
            unit="ratio",
        )
        q90 = registry.find_fact(
            metric_code=f"{primary_code}.return_p90",
            horizon_code=h_code,
            unit="ratio",
        )
        up_p = registry.find_fact(
            metric_code=f"{primary_code}.up_probability",
            horizon_code=h_code,
            unit="ratio",
        )
        if q10 is not None and q50 is not None and q90 is not None:
            specs.append(("现货回报下分位边界", q10, f"q10_{h_code}"))
            specs.append(("现货回报中位情景", q50, f"q50_{h_code}"))
            specs.append(("现货回报上分位边界", q90, f"q90_{h_code}"))
            if up_p is not None:
                specs.append(("扣费净上行概率", up_p, f"upp_{h_code}"))
            if len(specs) >= 7:
                break
    return (
        "短中期与长周期情景分位锥及风险预算综合（低有效样本期限自动省略概率）：",
        "当前无可用情景分位数事实。",
        specs,
    )


def build_crypto_attributed_report_bundle(
    *,
    snapshot: RawAssetSnapshot,
    published_decision: ResearchDecision,
    term_forecasts: Sequence[Mapping[str, Any] | Any],
    compliance_policy: AssetResearchCompliancePolicy,
    depth_tier: str = "DEEP",
    extra_facts: Sequence[EvidenceFactRecord] = (),
) -> CryptoAttributedReportBundle:
    """Build and externally verify all 12 crypto chapters across 4 specialists and dual compliance states."""
    if snapshot.identity.asset_type != "crypto":
        raise ValueError(f"EXPECTED_CRYPTO_SNAPSHOT:{snapshot.identity.asset_type}")

    disclosure_mode = compliance_policy.disclosure_mode(
        asset_type="crypto",
        source_manifest=snapshot.source_manifest,
    )
    sanitized_dec_dict = sanitize_decision_for_disclosure_mode(
        published_decision.model_dump(mode="json"),
        disclosure_mode=disclosure_mode,
    )
    sanitized_decision = ResearchDecision.model_validate(sanitized_dec_dict)

    outline = asset_report_outline("crypto")
    required_ids = tuple(sec_id for sec_id, _ in outline)
    plan = resolve_four_stage_plan(asset_type="crypto", depth_tier=depth_tier)

    registry = build_evidence_registry(
        snapshot=snapshot,
        published_decision=sanitized_decision,
        required_section_ids=required_ids,
        disclosure_mode=disclosure_mode,
        jurisdiction_policy_version=compliance_policy.POLICY_VERSION,
        term_forecasts=term_forecasts,
        extra_facts=extra_facts,
    )
    primary_code = _resolve_primary_metric_code(registry, term_forecasts)

    sections: list[ReportSection] = []
    for section_id, title in outline:
        stage_id, agent_id = plan.section_provenance[section_id]
        lead, empty_note, claim_specs = _select_section_claim_specs(
            section_id=section_id,
            primary_code=primary_code,
            registry=registry,
            disclosure_mode=disclosure_mode,
        )
        sections.append(
            _build_section_from_specs(
                section_id=section_id,
                title=title,
                stage_id=stage_id,
                agent_id=agent_id,
                registry=registry,
                claim_specs=claim_specs,
                static_lead=lead,
                fallback_empty_note=empty_note,
            )
        )

    tf_json_list = [
        (
            tf.model_dump(mode="json")
            if hasattr(tf, "model_dump")
            else (dict(tf) if isinstance(tf, Mapping) else {})
        )
        for tf in term_forecasts
    ]
    public_payload = build_report_payload(
        identity=snapshot.identity,
        published_decision=sanitized_decision,
        sections=sections,
        disclosure_mode=disclosure_mode,
        term_forecasts=tf_json_list,
    )
    verification = verify_public_payload(
        public_payload,
        evidence_registry=registry,
        require_external_registry=True,
        required_section_ids=required_ids,
        disclosure_mode=disclosure_mode,
    )
    return CryptoAttributedReportBundle(
        disclosure_mode=disclosure_mode,
        sanitized_decision=sanitized_decision,
        evidence_registry=registry,
        sections=tuple(sections),
        section_provenance=dict(plan.section_provenance),
        public_payload=public_payload,
        verification=verification,
    )


def make_crypto_domain_agent_responder(registry: EvidenceRegistry):
    """Return an async stage responder binding crypto primary/aux claims for `DomainMultiAgentEngine`."""
    primary_code = _resolve_primary_metric_code(registry, ())

    async def _respond(prompt_json: str) -> str:
        req = json.loads(prompt_json)
        stage_id = str(req["stage_id"])
        agent_id = str(req["agent_id"])
        disclosure_mode: DisclosureMode = req["disclosure_mode"]
        targets = req.get("target_sections") or []

        rendered_sections: list[dict[str, Any]] = []
        for target in targets:
            sec_id = str(target["section_id"])
            title = str(target["title"])
            lead, empty_note, claim_specs = _select_section_claim_specs(
                section_id=sec_id,
                primary_code=primary_code,
                registry=registry,
                disclosure_mode=disclosure_mode,
            )
            sec_obj = _build_section_from_specs(
                section_id=sec_id,
                title=title,
                stage_id=stage_id,
                agent_id=agent_id,
                registry=registry,
                claim_specs=claim_specs,
                static_lead=lead,
                fallback_empty_note=empty_note,
            )
            rendered_sections.append(sec_obj.model_dump(mode="json"))

        return json.dumps(
            {
                "notes": f"{stage_id}:{agent_id}:verified_crypto_attribution",
                "sections": rendered_sections,
            },
            ensure_ascii=False,
        )

    return _respond
