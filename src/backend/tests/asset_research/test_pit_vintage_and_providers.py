"""Adversarial & unit tests for IT209-03 multi-version PIT vintages and 6-asset providers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd
import pytest

from app.schemas.asset_research import (
    BondIdentityDetails,
    CryptoProductIdentityDetails,
    FundIdentityDetails,
    FxIdentityDetails,
    InstrumentIdentity,
    OptionIdentityDetails,
    RawAssetSnapshot,
)
from app.services.asset_research.data import StrictMarketDataAdapter
from app.services.asset_research.providers import akshare as akshare_providers
from app.services.asset_research.providers.akshare_parts.pit_vintage import (
    build_observed_fact,
    select_pit_vintage_facts,
)
from app.services.asset_research.registry import DEFAULT_ASSET_RESEARCH_REGISTRY


def _fund_identity() -> InstrumentIdentity:
    return InstrumentIdentity(
        asset_type="fund",
        identity_level="PRODUCT",
        canonical_id="fund:SSE:510300:CNY",
        display_symbol="510300",
        name="沪深300ETF",
        venue="SSE",
        currency="CNY",
        timezone="Asia/Shanghai",
        identifier_type="LISTING_CODE",
        identifier_value="510300",
        product_type="ETF",
        metadata_version="pit-test-v1",
        details=FundIdentityDetails(
            fund_identity_kind="LISTING",
            fund_id="510300",
            share_class_id="510300-A",
            official_benchmark_id="000300.SH",
            nav_calendar_id="SSE_FUND",
        ),
    )


def _bond_identity() -> InstrumentIdentity:
    return InstrumentIdentity(
        asset_type="bond",
        identity_level="PRODUCT",
        canonical_id="bond:SSE:sh110085:CNY",
        display_symbol="sh110085",
        name="通22转债",
        venue="SSE",
        currency="CNY",
        timezone="Asia/Shanghai",
        identifier_type="SECURITY_CODE",
        identifier_value="110085",
        product_type="CONVERTIBLE_BOND",
        metadata_version="pit-test-v1",
        details=BondIdentityDetails(
            bond_identity_kind="LISTING",
            issuer_id="CN600438",
            maturity_date="2028-02-24",
            is_perpetual=False,
            settlement_calendar_id="SSE_BOND",
        ),
    )


def _fx_identity() -> InstrumentIdentity:
    return InstrumentIdentity(
        asset_type="fx",
        identity_level="PRODUCT",
        canonical_id="fx:SPOT:USDCNY",
        display_symbol="USDCNY",
        name="美元兑人民币",
        venue="SPOT",
        currency="CNY",
        timezone="Asia/Shanghai",
        identifier_type="PAIR_CODE",
        identifier_value="USDCNY",
        product_type="SPOT",
        metadata_version="pit-test-v1",
        details=FxIdentityDetails(
            base_currency="USD",
            quote_currency="CNY",
            settlement_type="SPOT",
            settlement_currency="CNY",
            calendar_id="FX",
            price_convention="USD_PER_CNY",
        ),
    )


def _option_identity() -> InstrumentIdentity:
    return InstrumentIdentity(
        asset_type="option",
        identity_level="CONTRACT",
        canonical_id="option:SSE:10007502:CNY",
        display_symbol="10007502",
        name="50ETF购9月2500",
        venue="SSE",
        currency="CNY",
        timezone="Asia/Shanghai",
        identifier_type="OPTION_CONTRACT_CODE",
        identifier_value="10007502",
        product_type="OPTION",
        metadata_version="pit-test-v1",
        details=OptionIdentityDetails(
            option_contract_id="10007502",
            exchange="SSE",
            underlying_instrument_id="510050",
            underlying_contract_id="510050",
            expiry_at=datetime(2026, 9, 23, 7, 0, tzinfo=UTC),
            last_trade_at=datetime(2026, 9, 23, 7, 0, tzinfo=UTC),
            strike=Decimal("2.50"),
            option_right="CALL",
            exercise_style="EUROPEAN",
            contract_multiplier=Decimal("10000"),
            settlement_type="PHYSICAL",
            deliverable="10000 shares 510050",
            quote_unit="CNY_PER_SHARE",
            tick_size=Decimal("0.0001"),
            trading_calendar_id="SSE_OPTION",
            automatic_exercise_rule="EXERCISE_IF_ITM",
            position_limit_rule="SSE_OPTION_V1",
            margin_rule_version="SSE_MARGIN_V1",
        ),
    )


def _crypto_identity(symbol: str = "BTC-USDT") -> InstrumentIdentity:
    base, quote = symbol.split("-", maxsplit=1)
    return InstrumentIdentity(
        asset_type="crypto",
        identity_level="PRODUCT",
        canonical_id=f"crypto:OKX:{symbol}",
        display_symbol=symbol,
        name=symbol,
        venue="OKX",
        currency=quote,
        timezone="UTC",
        identifier_type="VENUE_SYMBOL",
        identifier_value=symbol,
        product_type="SPOT",
        metadata_version="pit-test-v1",
        details=CryptoProductIdentityDetails(
            base_asset_id=base.lower(),
            quote_asset_id=quote.lower(),
            market_type="SPOT",
            linear_or_inverse="NOT_APPLICABLE",
        ),
    )


@pytest.mark.asyncio
async def test_fund_nav_revision_replay_selects_1_00_before_correction_and_0_98_after() -> None:
    """Initial fund NAV 1.00 revised next day to 0.98 must never leak backward."""
    obs_at = datetime(2026, 8, 5, 7, 0, tzinfo=UTC)
    v1_pub = datetime(2026, 8, 5, 13, 0, tzinfo=UTC)
    v2_pub = datetime(2026, 8, 6, 2, 0, tzinfo=UTC)

    fact_v1 = build_observed_fact(
        field_path="fund.official_nav",
        value=1.00,
        source_id="pit-fund-warehouse",
        observed_at=obs_at,
        first_published_at=v1_pub,
        vintage_published_at=v1_pub,
        first_ingested_at=v1_pub,
        vintage_seq=1,
    )
    fact_v2 = build_observed_fact(
        field_path="fund.official_nav",
        value=0.98,
        source_id="pit-fund-warehouse",
        observed_at=obs_at,
        first_published_at=v1_pub,
        vintage_published_at=v2_pub,
        first_ingested_at=v2_pub,
        vintage_seq=2,
    )

    before_cutoff = datetime(2026, 8, 5, 16, 0, tzinfo=UTC)
    after_cutoff = datetime(2026, 8, 6, 3, 0, tzinfo=UTC)

    selected_before = select_pit_vintage_facts(
        [fact_v1, fact_v2],
        requested_cutoff_at=before_cutoff,
        mode="HISTORICAL",
    )
    selected_after = select_pit_vintage_facts(
        [fact_v1, fact_v2],
        requested_cutoff_at=after_cutoff,
        mode="HISTORICAL",
    )
    assert selected_before["fund.official_nav"].value == 1.00
    assert selected_before["fund.official_nav"].vintage_seq == 1
    assert selected_after["fund.official_nav"].value == 0.98
    assert selected_after["fund.official_nav"].vintage_seq == 2

    class _VintageFundService:
        async def lookup(self, **_: object) -> dict[str, object]:
            return {
                "asset_type": "fund",
                "symbol": "510300",
                "market": "SSE",
                "source_id": "pit-fund-warehouse",
                "snapshot": {"price": 1.00},
                "fund": {"benchmark": "000300.SH"},
                "history": {"rows": []},
                "observations": {
                    "snapshot.price": {"available_at": "2026-08-05T07:00:00+00:00"},
                    "fund.benchmark": {"available_at": "2026-08-05T07:00:00+00:00"},
                },
                "vintages": [fact_v1, fact_v2],
            }

    adapter = StrictMarketDataAdapter(
        _VintageFundService(), declared_source_id="pit-fund-warehouse"
    )
    snap_before = await adapter.collect(_fund_identity(), cutoff_at=before_cutoff)
    snap_after = await adapter.collect(_fund_identity(), cutoff_at=after_cutoff)

    assert snap_before.cutoff_at == before_cutoff
    assert snap_before.raw_fields["fund"]["official_nav"] == 1.00
    assert snap_before.source_manifest["point_in_time_status"] == "VERIFIED"

    assert snap_after.cutoff_at == after_cutoff
    assert snap_after.raw_fields["fund"]["official_nav"] == 0.98
    assert snap_after.source_manifest["point_in_time_status"] == "VERIFIED"


@pytest.mark.asyncio
async def test_intraday_unclosed_daily_bar_is_filtered_until_session_close(monkeypatch) -> None:
    """Shanghai 15:00+08:00 (07:00 UTC) daily bar must not leak at 05:30 UTC (13:30+08:00)."""

    class _IntradayBondAk:
        @staticmethod
        def tool_trade_date_hist_sina():
            return pd.DataFrame({"trade_date": ["2026-08-06", "2026-08-07", "2026-08-10"]})

        @staticmethod
        def bond_zh_hs_cov_spot():
            return pd.DataFrame(
                [
                    {
                        "symbol": "sh110085",
                        "trade": 118.10,
                        "buy": 118.08,
                        "sell": 118.12,
                        "ticktime": "13:25:00",
                    }
                ]
            )

        @staticmethod
        def bond_cb_profile_sina(symbol: str):
            return pd.DataFrame(
                {
                    "item": [
                        "债券面值（元）",
                        "起息日期",
                        "到期日",
                        "付息日期",
                        "年付息次数",
                        "票面利率（%）",
                    ],
                    "value": ["100", "2022-02-24", "2028-02-24", "02-24", "1", "1.5"],
                }
            )

        @staticmethod
        def bond_zh_hs_daily(symbol: str):
            return pd.DataFrame(
                [
                    {
                        "date": "2026-08-06",
                        "open": 117.0,
                        "high": 118.0,
                        "low": 116.9,
                        "close": 117.8,
                        "volume": 500,
                    },
                    {
                        "date": "2026-08-07",
                        "open": 117.8,
                        "high": 119.5,
                        "low": 117.7,
                        "close": 119.2,
                        "volume": 900,
                    },
                ]
            )

        @staticmethod
        def bond_china_yield(start_date: str, end_date: str):
            return pd.DataFrame(
                [{"曲线名称": "中债国债收益率曲线", "日期": "2026-08-06", "10年": 1.70}]
            )

    intraday_cutoff = datetime(2026, 8, 7, 5, 30, tzinfo=UTC)  # 13:30+08:00
    after_close_cutoff = datetime(2026, 8, 7, 7, 5, tzinfo=UTC)  # 15:05+08:00

    monkeypatch.setattr(akshare_providers, "_akshare_module", lambda: _IntradayBondAk())
    monkeypatch.setattr(akshare_providers, "_now_utc", lambda: intraday_cutoff)

    intraday_snap = await akshare_providers.AkShareBondProvider().collect(
        _bond_identity(),
        cutoff_at=intraday_cutoff,
    )
    assert [row["date"] for row in intraday_snap.history_rows] == ["2026-08-06"]
    assert "history:2026-08-07.close" not in intraday_snap.observations

    monkeypatch.setattr(akshare_providers, "_now_utc", lambda: after_close_cutoff)
    closed_snap = await akshare_providers.AkShareBondProvider().collect(
        _bond_identity(),
        cutoff_at=after_close_cutoff,
    )
    assert [row["date"] for row in closed_snap.history_rows] == ["2026-08-06", "2026-08-07"]
    assert "history:2026-08-07.close" in closed_snap.observations


def test_empty_snapshot_and_stale_freshness_sla_fail_closed() -> None:
    cutoff = datetime(2026, 8, 7, 12, 0, tzinfo=UTC)
    plugin = DEFAULT_ASSET_RESEARCH_REGISTRY.get("crypto")

    empty_snap = RawAssetSnapshot(
        identity=_crypto_identity("BTC-USDT"),
        cutoff_at=cutoff,
        retrieved_at=cutoff,
        raw_schema_version="test-v1",
        raw_fields={"snapshot": {}, "crypto": {"venue_verified": True, "depth_1pct": 500_000}},
        history_rows=[],
        source_manifest={"license_status": "APPROVED", "capabilities": ["price", "venue"]},
        license_tags=["APPROVED"],
        content_hash="1" * 64,
    )
    empty_quality = plugin.assess_quality(empty_snap)
    assert empty_quality.status == "REJECTED"
    assert "COMMON.SNAPSHOT_EMPTY" in empty_quality.reason_codes

    stale_snap = RawAssetSnapshot(
        identity=_crypto_identity("BTC-USDT"),
        cutoff_at=cutoff,
        retrieved_at=cutoff,
        raw_schema_version="test-v1",
        raw_fields={
            "snapshot": {
                "price": 62000.0,
                "bid": 61995.0,
                "ask": 62005.0,
                "quote_at": (cutoff - timedelta(hours=3)).isoformat(),
            },
            "crypto": {"venue_verified": True, "depth_1pct": 500_000},
        },
        history_rows=[{"date": "2026-08-06", "close": 61500.0}],
        source_manifest={
            "license_status": "APPROVED",
            "capabilities": ["price", "venue"],
            "freshness_sla": {"crypto": {"max_age_seconds": 600}},
        },
        license_tags=["APPROVED"],
        content_hash="2" * 64,
    )
    stale_quality = plugin.assess_quality(stale_snap)
    assert stale_quality.status == "REJECTED"
    assert "COMMON.SNAPSHOT_STALE" in stale_quality.reason_codes


@pytest.mark.asyncio
async def test_six_provider_bug_fixes_bond_fx_option_crypto_and_capability_codes(
    monkeypatch,
) -> None:
    # 1. Crypto BTC-USDT must NOT be flagged as USD stablecoin; USDC-USDT & USDT-USD MUST be "USD".
    assert akshare_providers.AkShareCryptoProvider._detect_stablecoin_peg("BTC-USDT") is None
    assert akshare_providers.AkShareCryptoProvider._detect_stablecoin_peg("ETH/USDC") is None
    assert akshare_providers.AkShareCryptoProvider._detect_stablecoin_peg("USDC-USDT") == "USD"
    assert akshare_providers.AkShareCryptoProvider._detect_stablecoin_peg("USDT-USD") == "USD"

    # 2. Missing capability reason codes must not masquerade as domain payload defects.
    for asset_type, identity, expected_code in (
        ("option", _option_identity(), "OPTION.REQUIRED_SOURCE_CAPABILITY_MISSING"),
        ("fx", _fx_identity(), "FX.REQUIRED_SOURCE_CAPABILITY_MISSING"),
        ("crypto", _crypto_identity(), "CRYPTO.REQUIRED_SOURCE_CAPABILITY_MISSING"),
    ):
        cap_snap = RawAssetSnapshot(
            identity=identity,
            cutoff_at=datetime(2026, 8, 7, 12, 0, tzinfo=UTC),
            retrieved_at=datetime(2026, 8, 7, 12, 0, tzinfo=UTC),
            raw_schema_version="test-v1",
            raw_fields={"snapshot": {"price": 10.0, "bid": 9.9, "ask": 10.1}},
            history_rows=[{"date": "2026-08-06", "close": 10.0}],
            source_manifest={"license_status": "APPROVED", "capabilities": ["price"]},
            license_tags=["APPROVED"],
            content_hash="3" * 64,
        )
        cap_quality = DEFAULT_ASSET_RESEARCH_REGISTRY.get(asset_type).assess_quality(cap_snap)  # type: ignore[arg-type]
        assert expected_code in cap_quality.reason_codes

    # 3. Bond historical replay (< now_utc) uses finalized historical close, never maturity_date 2028-02-24!
    now_utc = datetime(2026, 8, 15, 10, 0, tzinfo=UTC)
    hist_cutoff = datetime(2026, 8, 7, 10, 0, tzinfo=UTC)

    class _ReplayAk:
        @staticmethod
        def tool_trade_date_hist_sina():
            return pd.DataFrame({"trade_date": ["2026-08-06", "2026-08-07", "2026-08-10"]})

        @staticmethod
        def bond_zh_hs_cov_spot():
            return pd.DataFrame(
                [
                    {
                        "symbol": "sh110085",
                        "trade": 125.0,
                        "buy": 124.9,
                        "sell": 125.1,
                        "ticktime": "14:00:00",
                    }
                ]
            )

        @staticmethod
        def bond_cb_profile_sina(symbol: str):
            return pd.DataFrame(
                {
                    "item": [
                        "债券面值（元）",
                        "起息日期",
                        "到期日",
                        "付息日期",
                        "年付息次数",
                        "票面利率（%）",
                    ],
                    "value": ["100", "2022-02-24", "2028-02-24", "02-24", "1", "1.5"],
                }
            )

        @staticmethod
        def bond_zh_hs_daily(symbol: str):
            return pd.DataFrame(
                [
                    {
                        "date": "2026-08-07",
                        "open": 117.8,
                        "high": 118.4,
                        "low": 117.7,
                        "close": 118.2,
                        "volume": 800,
                    }
                ]
            )

        @staticmethod
        def bond_china_yield(start_date: str, end_date: str):
            return pd.DataFrame(
                [{"曲线名称": "中债国债收益率曲线", "日期": "2026-08-07", "10年": 1.72}]
            )

        @staticmethod
        def forex_spot_em():
            raise RuntimeError("upstream live spot unavailable")

        @staticmethod
        def currency_boc_sina():
            return pd.DataFrame(
                [{"货币名称": "美元", "中行折算价": 715.2, "发布日期": "2026-08-07"}]
            )

        @staticmethod
        def forex_hist_em(symbol: str):
            return pd.DataFrame([{"日期": "2026-08-06", "最新价": 7.1520}])

        @staticmethod
        def option_sina_sse_spot_price(symbol: str):
            # First row is a DIFFERENT contract; target contract 10007502 is row 2!
            return pd.DataFrame(
                [
                    {
                        "合约代码": "10009999",
                        "最新价": 0.9999,
                        "买价": 0.9990,
                        "卖价": 1.0010,
                        "quote_at": "2026-08-07T06:55:00+00:00",
                    },
                    {
                        "合约代码": "10007502",
                        "最新价": 0.0852,
                        "买价": 0.0850,
                        "卖价": 0.0855,
                        "quote_at": "2026-08-07T06:55:00+00:00",
                    },
                ]
            )

        @staticmethod
        def option_sina_sse_list(symbol: str):
            return pd.DataFrame([{"合约代码": "10007502", "行权价": 2.50, "到期日": "2026-09-23"}])

    monkeypatch.setattr(akshare_providers, "_akshare_module", lambda: _ReplayAk())
    monkeypatch.setattr(akshare_providers, "_now_utc", lambda: now_utc)

    bond_snap = await akshare_providers.AkShareBondProvider().collect(
        _bond_identity(),
        cutoff_at=hist_cutoff,
    )
    assert bond_snap.raw_fields["snapshot"]["official_valuation"] == 118.2
    assert bond_snap.source_manifest["point_in_time_status"] == "VERIFIED"
    assert bond_snap.raw_fields["bond"]["cost_snapshot"]["cost_source"] == "RESEARCH_ASSUMPTION"

    # 4. FX provider survives forex_spot_em failure without UnboundLocalError and falls back to closed bar.
    fx_snap = await akshare_providers.AkShareFxProvider().collect(
        _fx_identity(),
        cutoff_at=hist_cutoff,
    )
    assert fx_snap.raw_fields["snapshot"]["price"] == 7.1520
    assert fx_snap.raw_fields["fx"]["price_convention"] == "USD_PER_CNY"
    assert fx_snap.raw_fields["fx"]["cost_snapshot"]["cost_source"] == "RESEARCH_ASSUMPTION"

    # 5. Option provider matches target contract 10007502 (0.0852), NOT row 0 (0.9999), and reads details.strike!
    opt_snap = await akshare_providers.AkShareOptionProvider().collect(
        _option_identity(),
        cutoff_at=hist_cutoff,
    )
    assert opt_snap.raw_fields["snapshot"]["price"] == 0.0852
    assert opt_snap.raw_fields["option"]["strike"] == 2.50
    assert opt_snap.raw_fields["option"]["cost_snapshot"]["cost_source"] == "RESEARCH_ASSUMPTION"
