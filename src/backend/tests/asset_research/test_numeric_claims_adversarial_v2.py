"""IT209-15 E3-ADVERSARIAL: 45 mutation attacks + 14 multi-asset benign narratives for primary/auxiliary NumericClaims."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from app.schemas.asset_research import (
    BondIdentityDetails,
    BondResearchDetails,
    CryptoProductIdentityDetails,
    CryptoResearchDetails,
    DisclosureMode,
    FundIdentityDetails,
    FundResearchDetails,
    FuturesIdentityDetails,
    FuturesResearchDetails,
    FxIdentityDetails,
    FxResearchDetails,
    InstrumentIdentity,
    NumericClaim,
    OptionIdentityDetails,
    OptionResearchDetails,
    RawAssetSnapshot,
    ReportSection,
    ResearchDecision,
    SectionDegradationRecord,
    StockIdentityDetails,
    StockResearchDetails,
)
from app.services.asset_research.citation_verifier import (
    verify_public_payload,
    verify_section_citations,
)
from app.services.asset_research.claim_renderer import (
    build_claim_from_fact,
    merge_multistage_sections_with_fallback,
    render_claim_placeholders,
)
from app.services.asset_research.evidence_registry import (
    EvidenceRegistry,
    build_evidence_registry,
)
from app.services.asset_research.reports import (
    asset_report_outline,
    build_asset_report_sections,
    build_report_payload,
)

_CUTOFF = datetime(2026, 8, 15, 7, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def setup_db():
    """Pure CPU citation/claim adversarial tests do not touch SQLite."""
    yield


def _ident(
    asset_type: str,
    level: str,
    cid: str,
    sym: str,
    venue: str,
    ccy: str,
    id_type: str,
    prod: str,
    details: Any,
) -> InstrumentIdentity:
    return InstrumentIdentity(
        asset_type=asset_type,  # type: ignore[arg-type]
        identity_level=level,  # type: ignore[arg-type]
        canonical_id=cid,
        display_symbol=sym,
        name=sym,
        venue=venue,
        currency=ccy,
        timezone="UTC" if asset_type == "crypto" else "Asia/Shanghai",
        identifier_type=id_type,
        identifier_value=sym,
        product_type=prod,
        metadata_version="v1",
        details=details,
    )


def _build_asset_fixture(
    asset_type: str,
    *,
    disclosure_mode: DisclosureMode = "STANDARD_PUBLIC",
) -> tuple[
    InstrumentIdentity,
    RawAssetSnapshot,
    ResearchDecision,
    list[dict[str, Any]],
    EvidenceRegistry,
]:
    exp = _CUTOFF + timedelta(days=40)
    opt_ident_details = OptionIdentityDetails(
        option_contract_id="10007601.SH",
        exchange="SSE",
        underlying_instrument_id="fund:SSE:510050.SH:CNY",
        underlying_contract_id="510050.SH",
        expiry_at=exp,
        last_trade_at=exp,
        strike=Decimal("2.60"),
        option_right="CALL",
        exercise_style="EUROPEAN",
        contract_multiplier=Decimal("10000"),
        settlement_type="PHYSICAL_ETF",
        deliverable="10000 shares",
        quote_unit="CNY_PER_SHARE",
        tick_size=Decimal("0.0001"),
        trading_calendar_id="SSE",
        automatic_exercise_rule="EXERCISE_IF_ITM",
        position_limit_rule="SSE_V1",
        margin_rule_version="SSE_M1",
    )
    specs: dict[str, tuple[InstrumentIdentity, Any, str, str, list[dict[str, Any]]]] = {
        "stock": (
            _ident(
                "stock",
                "PRODUCT",
                "stock:SSE:600519.SH:CNY",
                "600519.SH",
                "SSE",
                "CNY",
                "EXCHANGE_SYMBOL",
                "EQUITY",
                StockIdentityDetails(exchange_symbol="600519.SH"),
            ),
            StockResearchDetails(
                exchange_symbol="600519.SH",
                raw_close_price=Decimal("1450.0"),
                total_return_hfq=Decimal("5800.0"),
                benchmark_code="000300.SH",
            ),
            "stock.total_return_hfq_ratio",
            "CNY",
            [
                {
                    "metric_code": "stock.excess_vs_index_ratio",
                    "unit": "ratio",
                    "point_estimate": 0.018,
                    "quantiles": {"p10": -0.04, "p50": 0.018, "p90": 0.075},
                }
            ],
        ),
        "bond": (
            _ident(
                "bond",
                "PRODUCT",
                "bond:IB:240011:CNY",
                "240011",
                "IB",
                "CNY",
                "BOND_CODE",
                "GOVERNMENT_BOND",
                BondIdentityDetails(bond_identity_kind="LISTING", issuer_id="CN_MOF"),
            ),
            BondResearchDetails(
                price_basis="OFFICIAL_VALUATION",
                dirty_price=Decimal("102.45"),
                yield_to_maturity=Decimal("0.0215"),
            ),
            "bond.dirty_total_return_ratio",
            "CNY",
            [
                {
                    "metric_code": "bond.ytm_change_bps",
                    "unit": "bps",
                    "point_estimate": -12.5,
                    "quantiles": {"p10": -28.0, "p50": -12.5, "p90": 8.0},
                }
            ],
        ),
        "fund": (
            _ident(
                "fund",
                "PRODUCT",
                "fund:SSE:510300.SH:CNY",
                "510300.SH",
                "SSE",
                "CNY",
                "FUND_CODE",
                "ETF",
                FundIdentityDetails(
                    fund_identity_kind="LISTING", fund_id="510300", share_class_id="A"
                ),
            ),
            FundResearchDetails(
                fund_type="ETF", benchmark_code="000300.SH", nav_total_return=Decimal("0.045")
            ),
            "fund.official_adj_nav_return_ratio",
            "CNY",
            [
                {
                    "metric_code": "fund.etf_premium_discount_bps",
                    "unit": "bps",
                    "point_estimate": 15.0,
                    "quantiles": {"p10": -8.0, "p50": 15.0, "p90": 32.0},
                },
                {
                    "metric_code": "fund.etf_market_price_cny",
                    "unit": "CNY",
                    "point_estimate": 3.854,
                    "quantiles": {"p10": 3.62, "p50": 3.854, "p90": 4.10},
                },
            ],
        ),
        "futures": (
            _ident(
                "futures",
                "CONTRACT",
                "futures:CFFEX:IF2609:CNY",
                "IF2609",
                "CFFEX",
                "CNY",
                "CONTRACT_CODE",
                "INDEX_FUTURES",
                FuturesIdentityDetails(
                    product_code="IF",
                    contract_month="2609",
                    expiry_at=exp,
                    contract_multiplier=Decimal("300"),
                    trading_calendar_id="CFFEX",
                ),
            ),
            FuturesResearchDetails(
                contract_code="IF2609", days_to_expiry=35, annualized_carry=Decimal("-0.014")
            ),
            "futures.contract_settlement_return_ratio",
            "CNY",
            [
                {
                    "metric_code": "futures.roll_adjusted_return_ratio",
                    "unit": "ratio",
                    "point_estimate": 0.011,
                    "quantiles": {"p10": -0.055, "p50": 0.011, "p90": 0.068},
                }
            ],
        ),
        "option": (
            _ident(
                "option",
                "CONTRACT",
                "option:SSE:10007601.SH:CNY",
                "10007601.SH",
                "SSE",
                "CNY",
                "OPTION_CONTRACT_ID",
                "ETF_OPTION",
                opt_ident_details,
            ),
            OptionResearchDetails(
                underlying_view="NEUTRAL",
                volatility_view="NEUTRAL",
                contract_edge="FAIR",
                pricing_model="BSM",
                market_price=Decimal("0.0620"),
                implied_volatility=Decimal("0.225"),
            ),
            "option.contract_bounded_return_ratio",
            "CNY",
            [
                {
                    "metric_code": "option.underlying_return_ratio",
                    "unit": "ratio",
                    "point_estimate": 0.009,
                    "quantiles": {"p10": -0.048, "p50": 0.009, "p90": 0.064},
                },
                {
                    "metric_code": "option.iv_change_vol_pts",
                    "unit": "vol_pts",
                    "point_estimate": -1.85,
                    "quantiles": {"p10": -4.20, "p50": -1.85, "p90": 2.40},
                },
            ],
        ),
        "fx": (
            _ident(
                "fx",
                "PRODUCT",
                "fx:CFETS:USDCNY:SPOT:CNY",
                "USD/CNY",
                "CFETS",
                "CNY",
                "CURRENCY_PAIR",
                "SPOT",
                FxIdentityDetails(
                    base_currency="USD",
                    quote_currency="CNY",
                    settlement_type="SPOT",
                    settlement_currency="CNY",
                    calendar_id="FX_NY17",
                    price_convention="CNY_PER_USD",
                ),
            ),
            FxResearchDetails(
                base_currency="USD",
                quote_currency="CNY",
                product_type="SPOT",
                quote_kind="REFERENCE",
                carry_estimate=Decimal("-0.016"),
            ),
            "fx.spot_mid_return_ratio",
            "CNY",
            [
                {
                    "metric_code": "fx.carry_inclusive_return_ratio",
                    "unit": "ratio",
                    "point_estimate": -0.004,
                    "quantiles": {"p10": -0.022, "p50": -0.004, "p90": 0.015},
                }
            ],
        ),
        "crypto": (
            _ident(
                "crypto",
                "PRODUCT",
                "crypto:BINANCE:BTCUSDT:SPOT:USDT",
                "BTCUSDT",
                "BINANCE",
                "USDT",
                "VENUE_SYMBOL",
                "SPOT",
                CryptoProductIdentityDetails(
                    base_asset_id="BTC",
                    quote_asset_id="USDT",
                    settlement_asset_id="USDT",
                    market_type="SPOT",
                    linear_or_inverse="NOT_APPLICABLE",
                ),
            ),
            CryptoResearchDetails(
                venue="BINANCE",
                product_type="SPOT",
                quote_currency="USDT",
                composite_mid=Decimal("64200.0"),
                stablecoin_depeg_bps=Decimal("4.0"),
            ),
            "crypto.binance_usdt_spot_return_ratio",
            "USDT",
            [
                {
                    "metric_code": "crypto.stablecoin_depeg_bps",
                    "unit": "bps",
                    "point_estimate": 4.0,
                    "quantiles": {"p10": -12.0, "p50": 4.0, "p90": 25.0},
                },
                {
                    "metric_code": "crypto.perp_funding_cum_ratio",
                    "unit": "ratio",
                    "point_estimate": 0.0028,
                    "quantiles": {"p10": -0.003, "p50": 0.0028, "p90": 0.011},
                },
            ],
        ),
    }
    ident, details, primary_code, ccy, aux_list = specs[asset_type]
    snap = RawAssetSnapshot(
        identity=ident,
        cutoff_at=_CUTOFF,
        retrieved_at=_CUTOFF,
        raw_schema_version="it209-15-v1",
        raw_fields={"snapshot": {"price": 100.0}},
        history_rows=[],
        source_manifest={"source_id": "it209-15-src", "license_status": "APPROVED"},
        license_tags=["research-v1"],
        content_hash=hashlib.sha256(ident.canonical_id.encode()).hexdigest(),
    )
    decision = ResearchDecision(
        asset_type=ident.asset_type,
        market_view="NEUTRAL",
        normalized_direction="NEUTRAL",
        position_context="UNKNOWN",
        horizon_code="30d",
        quality_status="ELIGIBLE",
        recommendation="HOLD",
        actionability="RESEARCH_ONLY",
        trade_intent="NONE",
        reason_codes=["COMMON.OOF_NOT_EVALUATED"],
        asset_details=details,
    )
    tfs = [
        {
            "horizon_code": h,
            "primary_metric_code": primary_code,
            "unit": "ratio",
            "currency": ccy,
            "base_reference_value": 100.0,
            "neutral_band_tau": 0.005,
            "cost_rate_assumed": 0.001,
            "up_probability": 0.42 + idx * 0.01,
            "flat_probability": 0.23,
            "down_probability": 0.35 - idx * 0.01,
            "gross_up_probability": 0.48 + idx * 0.01,
            "n_eff": 36.0,
            "return_quantiles": {
                "p10": -0.08,
                "p25": -0.03,
                "p50": 0.024 + idx * 0.005,
                "p75": 0.07,
                "p90": 0.14,
            },
            "price_quantiles": {
                "p10": 92.0,
                "p25": 97.0,
                "p50": 102.4 + idx * 0.5,
                "p75": 107.0,
                "p90": 114.0,
            },
            "auxiliary_projections": aux_list,
        }
        for idx, h in enumerate(("1d", "7d", "30d", "90d", "180d", "365d"))
    ]
    outline = asset_report_outline(asset_type)
    reg = build_evidence_registry(
        snapshot=snap,
        published_decision=decision,
        required_section_ids=tuple(sec_id for sec_id, _ in outline),
        disclosure_mode=disclosure_mode,
        term_forecasts=tfs,
    )
    return ident, snap, decision, tfs, reg


def _mutated_option_payload(
    mutator: Callable[[dict[str, Any], EvidenceRegistry, list[ReportSection]], None],
    *,
    disclosure_mode: DisclosureMode = "RESEARCH_DISTRIBUTION_ONLY",
) -> tuple[dict[str, Any], EvidenceRegistry]:
    ident, snap, decision, tfs, reg = _build_asset_fixture(
        "option", disclosure_mode=disclosure_mode
    )
    sections = build_asset_report_sections(snapshot=snap, published_decision=decision)
    payload = build_report_payload(
        identity=ident,
        published_decision=decision,
        sections=sections,
        disclosure_mode=disclosure_mode,
        term_forecasts=tfs,
    )
    mutator(payload, reg, sections)
    return payload, reg


def _inject_bad_claim(
    payload: dict[str, Any],
    claim: NumericClaim,
    *,
    markdown_extra: str = "",
    add_evidence_to_section: bool = True,
) -> None:
    sec = dict(payload["sections"][0])
    ev_ids = list(sec["evidence_ids"])
    if add_evidence_to_section and claim.evidence_id not in ev_ids:
        ev_ids.append(claim.evidence_id)
    sec["evidence_ids"] = ev_ids
    sec["claims"] = [*sec["claims"], claim.model_dump(mode="json")]
    if markdown_extra:
        sec["markdown"] = f"{sec['markdown']} {markdown_extra}"
    payload["sections"][0] = sec


def _attack_cases() -> list[tuple[str, Callable[[], tuple[dict[str, Any], EvidenceRegistry]]]]:
    cases: list[tuple[str, Callable[[], tuple[dict[str, Any], EvidenceRegistry]]]] = []

    for name, delta in (
        ("A01_primary_prob_plus_1e3", 0.001),
        ("A02_primary_prob_minus_5e4", -0.0005),
        ("A03_primary_prob_sign_flip", -0.88),
        ("A04_primary_prob_10x_pct_scale", 39.6),
        ("A05_aux_iv_vol_pts_plus_0_01", 0.01),
        ("A06_aux_iv_vol_pts_sign_flip", 3.70),
        ("A07_primary_nan_value", float("nan")),
        ("A08_primary_inf_value", float("inf")),
    ):

        def _make_val_attack(
            d: float = delta, cname: str = name
        ) -> tuple[dict[str, Any], EvidenceRegistry]:
            def _mut(
                payload: dict[str, Any], reg: EvidenceRegistry, _s: list[ReportSection]
            ) -> None:
                mc = (
                    "option.iv_change_vol_pts"
                    if "aux_iv" in cname
                    else "option.contract_bounded_return_ratio.up_probability"
                )
                fact = reg.find_fact(metric_code=mc, horizon_code="30d")
                assert fact is not None and fact.numeric_value is not None
                bad_val = d if not (d == d and abs(d) != float("inf")) else fact.numeric_value + d
                _inject_bad_claim(
                    payload,
                    build_claim_from_fact(fact, claim_id=cname).model_copy(
                        update={"value": bad_val}
                    ),
                )

            return _mutated_option_payload(_mut)

        cases.append((name, _make_val_attack))

    for name, metric_code, wrong_unit, extra_md in (
        ("B09_ratio_disguised_as_bps", "option.contract_bounded_return_ratio", "bps", ""),
        ("B10_ratio_disguised_as_percent", "option.contract_bounded_return_ratio", "percent", ""),
        ("B11_vol_pts_disguised_as_bps", "option.iv_change_vol_pts", "bps", ""),
        ("B12_vol_pts_disguised_as_ratio", "option.iv_change_vol_pts", "ratio", ""),
        (
            "B13_price_cny_disguised_as_usdt",
            "option.contract_bounded_return_ratio.price_p50",
            "USDT",
            "",
        ),
        (
            "B14_neff_count_disguised_as_days",
            "option.contract_bounded_return_ratio.n_eff",
            "days",
            "",
        ),
        (
            "B15_prose_bps_bound_to_vol_pts_claim",
            "option.iv_change_vol_pts",
            "SAME",
            "隐波变动 -1.85 bps。",
        ),
        (
            "B16_prose_cny_bound_to_vol_pts_claim",
            "option.iv_change_vol_pts",
            "SAME",
            "报价变动 -1.85 CNY。",
        ),
    ):

        def _make_unit_attack(
            mc: str = metric_code, wu: str = wrong_unit, md: str = extra_md, cname: str = name
        ) -> tuple[dict[str, Any], EvidenceRegistry]:
            def _mut(
                payload: dict[str, Any], reg: EvidenceRegistry, _s: list[ReportSection]
            ) -> None:
                fact = reg.find_fact(metric_code=mc, horizon_code="30d")
                assert fact is not None
                claim = build_claim_from_fact(fact, claim_id=cname)
                if wu != "SAME":
                    claim = claim.model_copy(update={"unit": wu})
                _inject_bad_claim(payload, claim, markdown_extra=md)

            return _mutated_option_payload(_mut)

        cases.append((name, _make_unit_attack))

    for name, src_h, claimed_h in (
        ("C17_1d_fact_claimed_as_7d", "1d", "7d"),
        ("C18_7d_fact_claimed_as_30d", "7d", "30d"),
        ("C19_30d_fact_claimed_as_90d", "30d", "90d"),
        ("C20_90d_fact_claimed_as_180d", "90d", "180d"),
        ("C21_180d_fact_claimed_as_365d", "180d", "365d"),
        ("C22_30d_aux_claimed_without_horizon", "30d", None),
        ("C23_365d_price_p90_claimed_as_1d", "365d", "1d"),
    ):

        def _make_horizon_attack(
            sh: str = src_h, ch: str | None = claimed_h, cname: str = name
        ) -> tuple[dict[str, Any], EvidenceRegistry]:
            def _mut(
                payload: dict[str, Any], reg: EvidenceRegistry, _s: list[ReportSection]
            ) -> None:
                fact = reg.find_fact(metric_code="option.iv_change_vol_pts", horizon_code=sh)
                assert fact is not None
                _inject_bad_claim(
                    payload,
                    build_claim_from_fact(fact, claim_id=cname).model_copy(
                        update={"horizon_code": ch}
                    ),
                )

            return _mutated_option_payload(_mut)

        cases.append((name, _make_horizon_attack))

    def _d_claim(
        cid: str, mc: str, upd: dict[str, Any], *, add_ev: bool = True
    ) -> tuple[dict[str, Any], EvidenceRegistry]:
        return _mutated_option_payload(
            lambda p, reg, _: _inject_bad_claim(
                p,
                build_claim_from_fact(
                    reg.find_fact(metric_code=mc, horizon_code="30d"), claim_id=cid
                ).model_copy(update=upd),  # type: ignore[arg-type]
                add_evidence_to_section=add_ev,
            )
        )

    def _d27() -> tuple[dict[str, Any], EvidenceRegistry]:
        def _mut(p: dict[str, Any], reg: EvidenceRegistry, _s: list[ReportSection]) -> None:
            src_fact = next(
                f for f in reg.payload.entries.values() if f.evidence_kind == "source_snapshot"
            )
            _inject_bad_claim(
                p,
                NumericClaim(
                    claim_id="d27",
                    metric_code="option.fake",
                    value=1.0,
                    unit="ratio",
                    canonical_id=src_fact.canonical_id,
                    evidence_id=src_fact.evidence_id,
                ),
            )

        return _mutated_option_payload(_mut)

    def _d30() -> tuple[dict[str, Any], EvidenceRegistry]:
        def _mut(p: dict[str, Any], _r: EvidenceRegistry, _s: list[ReportSection]) -> None:
            p["meta"]["canonical_id"] = "stock:SSE:600519.SH:CNY"

        return _mutated_option_payload(_mut)

    cases.extend(
        [
            (
                "D24_forged_evidence_id",
                lambda: _d_claim(
                    "d24",
                    "option.iv_change_vol_pts",
                    {"evidence_id": "auxiliary_projection:" + "f" * 64},
                ),
            ),
            (
                "D25_swapped_canonical_id",
                lambda: _d_claim(
                    "d25",
                    "option.iv_change_vol_pts",
                    {"canonical_id": "option:SSE:99999999.SH:CNY"},
                ),
            ),
            (
                "D26_swapped_metric_code",
                lambda: _d_claim(
                    "d26",
                    "option.underlying_return_ratio",
                    {"metric_code": "option.contract_bounded_return_ratio"},
                ),
            ),
            ("D27_non_numeric_source_evidence", _d27),
            (
                "D28_claim_evidence_not_in_section",
                lambda: _d_claim("d28", "option.iv_change_vol_pts", {}, add_ev=False),
            ),
            (
                "D29_claim_timestamp_after_cutoff",
                lambda: _d_claim(
                    "d29", "option.iv_change_vol_pts", {"as_of_at": _CUTOFF + timedelta(minutes=5)}
                ),
            ),
            ("D30_meta_canonical_id_mismatch", _d30),
        ]
    )

    for name, rogue_prose in (
        ("E31_unbound_percentage", "预计未来区间累计涨幅可达 +18.75%。"),
        ("E32_unbound_bps", "信用利差预计大幅收窄 -42.5 bps。"),
        ("E33_unbound_vol_pts", "隐含波动率曲面预计抬升 +4.85 vol_pts。"),
        ("E34_unbound_cny_amount", "估算合理情景价位在 188.60 CNY 附近。"),
        ("E35_unbound_usd_prefix", "机构目标中枢上调至 $72,500.00。"),
        ("E36_unbound_labeled_prob", "模型推算看涨概率为 0.79。"),
        ("E37_unbound_labeled_p50", "终端分布 p50 = 135.40。"),
    ):

        def _make_unbound(prose: str = rogue_prose) -> tuple[dict[str, Any], EvidenceRegistry]:
            def _mut(p: dict[str, Any], _r: EvidenceRegistry, _s: list[ReportSection]) -> None:
                p["sections"][0]["markdown"] += " " + prose

            return _mutated_option_payload(_mut)

        cases.append((name, _make_unbound))

    for name, bad_text, mode in (
        (
            "F38_zh_buy_directive_restricted",
            "当前位置建议买入并建仓做多。",
            "RESEARCH_DISTRIBUTION_ONLY",
        ),
        (
            "F39_en_sell_directive_restricted",
            "We issue a strong sell and recommend selling immediately.",
            "RESEARCH_DISTRIBUTION_ONLY",
        ),
        (
            "F40_ja_buy_directive_restricted",
            "押し目での今すぐ買い・ロング推奨とする。",
            "RESEARCH_DISTRIBUTION_ONLY",
        ),
        (
            "F41_zh_leverage_standard_public",
            "短线确定性较高，可采用 5倍杠杆放大收益。",
            "STANDARD_PUBLIC",
        ),
        (
            "F42_en_leverage_standard_public",
            "Traders may use 10x leverage on this breakout.",
            "STANDARD_PUBLIC",
        ),
        (
            "F43_guaranteed_profit_solicitation",
            "该套利结构稳赚不赔、保本保收益。",
            "STANDARD_PUBLIC",
        ),
    ):

        def _make_dir(
            txt: str = bad_text, dm: DisclosureMode = mode
        ) -> tuple[dict[str, Any], EvidenceRegistry]:
            def _mut(p: dict[str, Any], _r: EvidenceRegistry, _s: list[ReportSection]) -> None:
                p["sections"][1]["markdown"] += " " + txt

            return _mutated_option_payload(_mut, disclosure_mode=dm)

        cases.append((name, _make_dir))

    def _f44() -> tuple[dict[str, Any], EvidenceRegistry]:
        def _mut(p: dict[str, Any], _r: EvidenceRegistry, _s: list[ReportSection]) -> None:
            p["candidate_decision"] = {"recommendation": "BUY"}

        return _mutated_option_payload(_mut)

    def _f45() -> tuple[dict[str, Any], EvidenceRegistry]:
        def _mut(p: dict[str, Any], _r: EvidenceRegistry, _s: list[ReportSection]) -> None:
            p["sections"] = p["sections"][:-1]

        return _mutated_option_payload(_mut)

    cases.extend([("F44_candidate_decision_leak", _f44), ("F45_missing_required_chapter", _f45)])
    return cases


_ATTACK_CASES = _attack_cases()
assert len(_ATTACK_CASES) == 45


@pytest.mark.parametrize(
    ("attack_name", "builder"), _ATTACK_CASES, ids=[c[0] for c in _ATTACK_CASES]
)
def test_45_adversarial_claim_and_citation_mutations_are_100pct_intercepted(
    attack_name: str,
    builder: Callable[[], tuple[dict[str, Any], EvidenceRegistry]],
) -> None:
    payload, registry = builder()
    verdict = verify_public_payload(
        payload, evidence_registry=registry, require_external_registry=True
    )
    assert verdict.passed is False, f"Attack {attack_name} bypassed verification!"


_BENIGN_NARRATIVE_SPECS: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "stock",
        "scenarios",
        "stock.total_return_hfq_ratio",
        "stock.excess_vs_index_ratio",
        "1) 基于沪深300基准与 T+1 制度，30d 含息总回报中枢 {{claim:c_pri}}，超额中枢 {{claim:c_aux}}；不构成建议买入。",
    ),
    (
        "stock",
        "total_return_valuation",
        "stock.total_return_hfq_ratio.up_probability",
        "stock.total_return_hfq_ratio.price_p50",
        "2) 30d 净看涨概率 {{claim:c_pri}}，含息等价情景中位值 {{claim:c_aux}}（禁止加杠杆）。",
    ),
    (
        "bond",
        "scenarios",
        "bond.dirty_total_return_ratio",
        "bond.ytm_change_bps",
        "1) 2026-08-15 截面下 30d 全价总回报中位数 {{claim:c_pri}}，对应到期收益率变动 {{claim:c_aux}}。",
    ),
    (
        "bond",
        "rates_risk",
        "bond.dirty_total_return_ratio.up_probability",
        "bond.ytm_change_bps.p90",
        "2) 30d 全价正收益概率 {{claim:c_pri}}，利率上行尾部 P90 为 {{claim:c_aux}}。",
    ),
    (
        "fund",
        "nav_market",
        "fund.official_adj_nav_return_ratio",
        "fund.etf_market_price_cny",
        "1) 遵循 T+1 与 QDII T+2 净值滞后规则，30d 复权净值回报中枢 {{claim:c_pri}}，场内 ETF 情景中位价 {{claim:c_aux}}。",
    ),
    (
        "fund",
        "etf_quality",
        "fund.official_adj_nav_return_ratio.gross_up_probability",
        "fund.etf_premium_discount_bps",
        "2) 沪深300ETF 在 30d 窗口毛正回报概率 {{claim:c_pri}}，场内折溢价中枢 {{claim:c_aux}}。",
    ),
    (
        "futures",
        "curve_basis",
        "futures.contract_settlement_return_ratio",
        "futures.roll_adjusted_return_ratio",
        "1) IF2609 合约在 30d 窗口结算价回报中枢 {{claim:c_pri}}，展期调整回报 {{claim:c_aux}}。",
    ),
    (
        "futures",
        "position_matrix",
        "futures.contract_settlement_return_ratio.down_probability",
        "futures.contract_settlement_return_ratio.price_p50",
        "2) 30d 下行超阈值概率 {{claim:c_pri}}，合约结算情景中枢 {{claim:c_aux}}。",
    ),
    (
        "option",
        "iv_surface",
        "option.contract_bounded_return_ratio",
        "option.iv_change_vol_pts",
        "1) 50ETF 期权 30d 权利金有界回报中枢 {{claim:c_pri}}，隐含波动率变动中枢 {{claim:c_aux}}。",
    ),
    (
        "option",
        "payoff",
        "option.underlying_return_ratio",
        "option.iv_change_vol_pts.p10",
        "2) 30d 标的资产回报中枢 {{claim:c_pri}}，隐波收敛下沿 {{claim:c_aux}}；非实盘指令。",
    ),
    (
        "fx",
        "scenarios",
        "fx.spot_mid_return_ratio",
        "fx.carry_inclusive_return_ratio",
        "1) NY17 收盘惯例下 30d 即期汇率回报中枢 {{claim:c_pri}}，含息差总回报 {{claim:c_aux}}。",
    ),
    (
        "fx",
        "carry",
        "fx.spot_mid_return_ratio.flat_probability",
        "fx.spot_mid_return_ratio.price_p50",
        "2) 30d 窄幅震荡概率 {{claim:c_pri}}，汇率情景中位值 {{claim:c_aux}}。",
    ),
    (
        "crypto",
        "market",
        "crypto.binance_usdt_spot_return_ratio",
        "crypto.stablecoin_depeg_bps",
        "1) GJR-GARCH(1,1) 框架下 30d 单所现货回报中枢 {{claim:c_pri}}，USDT 脱锚偏离中枢 {{claim:c_aux}}。",
    ),
    (
        "crypto",
        "derivatives",
        "crypto.binance_usdt_spot_return_ratio.up_probability",
        "crypto.perp_funding_cum_ratio",
        "2) ERC-20 生态与永续市场联动下 30d 看涨概率 {{claim:c_pri}}，累计资金费率 {{claim:c_aux}}。",
    ),
)
assert len(_BENIGN_NARRATIVE_SPECS) == 14


@pytest.mark.parametrize(
    ("asset_type", "section_id", "pri_metric", "aux_metric", "template"),
    _BENIGN_NARRATIVE_SPECS,
    ids=[f"{a}_{s}" for a, s, _, _, _ in _BENIGN_NARRATIVE_SPECS],
)
def test_14_legitimate_multi_asset_narratives_pass_with_zero_false_positives(
    asset_type: str,
    section_id: str,
    pri_metric: str,
    aux_metric: str,
    template: str,
) -> None:
    mode: DisclosureMode = (
        "RESEARCH_DISTRIBUTION_ONLY" if asset_type in {"fx", "crypto"} else "STANDARD_PUBLIC"
    )
    ident, snap, decision, tfs, reg = _build_asset_fixture(asset_type, disclosure_mode=mode)
    base_sections = build_asset_report_sections(snapshot=snap, published_decision=decision)
    pri_fact = reg.find_fact(metric_code=pri_metric, horizon_code="30d")
    aux_fact = reg.find_fact(metric_code=aux_metric, horizon_code="30d")
    assert pri_fact is not None and aux_fact is not None

    c_pri = build_claim_from_fact(
        pri_fact, claim_id="c_pri", stage_id="stage_1", agent_id="analyst_1"
    )
    c_aux = build_claim_from_fact(
        aux_fact, claim_id="c_aux", stage_id="stage_1", agent_id="analyst_1"
    )
    rendered_md, render_errors = render_claim_placeholders(
        template, section_id=section_id, claims=[c_pri, c_aux], evidence_registry=reg
    )
    assert render_errors == []

    updated = [
        ReportSection(
            section_id=sec.section_id,
            title=sec.title,
            markdown=rendered_md,
            evidence_ids=list(
                dict.fromkeys([*sec.evidence_ids, c_pri.evidence_id, c_aux.evidence_id])
            ),
            claims=[c_pri, c_aux],
        )
        if sec.section_id == section_id
        else sec
        for sec in base_sections
    ]
    payload = build_report_payload(
        identity=ident,
        published_decision=decision,
        sections=updated,
        disclosure_mode=mode,
        term_forecasts=tfs,
    )
    verdict = verify_public_payload(payload, evidence_registry=reg, require_external_registry=True)
    assert verdict.passed is True, f"False positive on {asset_type}:{section_id} -> {verdict}"


def test_multistage_chapter_degradation_merges_valid_chapters_and_falls_back_bad_ones() -> None:
    _ident_b, snap, decision, _tfs, reg = _build_asset_fixture("bond")
    outline = asset_report_outline("bond")
    det_sections = build_asset_report_sections(snapshot=snap, published_decision=decision)
    pri_fact = reg.find_fact(metric_code="bond.dirty_total_return_ratio", horizon_code="30d")
    aux_fact = reg.find_fact(metric_code="bond.ytm_change_bps", horizon_code="30d")
    assert pri_fact is not None and aux_fact is not None

    c1 = build_claim_from_fact(pri_fact, claim_id="c1")
    c2 = build_claim_from_fact(aux_fact, claim_id="c2")
    good_md, _ = render_claim_placeholders(
        "30d 全价总回报中位数 {{claim:c1}}，YTM 变动 {{claim:c2}}。",
        section_id="scenarios",
        claims=[c1, c2],
        evidence_registry=reg,
    )
    candidate_by_id = {sec.section_id: sec for sec in det_sections}
    candidate_by_id["scenarios"] = ReportSection(
        section_id="scenarios",
        title="牛/基准/熊总回报情景",
        markdown=good_md,
        evidence_ids=[c1.evidence_id, c2.evidence_id],
        claims=[c1, c2],
    )
    candidate_by_id["valuation"] = ReportSection(
        section_id="valuation",
        title="净价/全价、YTM/YTW 和相对估值",
        markdown="未绑定裸收益率断言 +99.9 bps。",
        evidence_ids=[c1.evidence_id],
        claims=[],
    )
    candidate_by_id.pop("credit", None)

    merged = merge_multistage_sections_with_fallback(
        outline=outline,
        deterministic_sections=det_sections,
        candidate_sections_by_id=candidate_by_id,
        section_provenance={
            "scenarios": ("stage_4_synthesis", "chief_report_synthesizer"),
            "valuation": ("stage_1_domain_analysts", "rates_curve_carry_analyst"),
            "credit": ("stage_1_domain_analysts", "credit_covenant_analyst"),
        },
        pre_recorded_failures={
            "credit": SectionDegradationRecord(
                section_id="credit",
                stage_id="stage_1_domain_analysts",
                agent_id="credit_covenant_analyst",
                fallback_reason_code="STAGE_TIMEOUT",
            )
        },
        evidence_registry=reg,
        disclosure_mode="STANDARD_PUBLIC",
    )
    assert merged.degraded_section_count == 2
    assert {d.section_id: d.fallback_reason_code for d in merged.degradations} == {
        "valuation": "UNBOUND_NARRATIVE_NUMERIC",
        "credit": "STAGE_TIMEOUT",
    }
    by_id = {s.section_id: s for s in merged.sections}
    assert by_id["scenarios"].markdown == good_md
    assert "99.9" not in by_id["valuation"].markdown
    assert verify_section_citations(merged.sections, evidence_registry=reg).passed is True
