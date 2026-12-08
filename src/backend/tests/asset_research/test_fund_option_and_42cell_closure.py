"""IT209-14 E2-CONTRACT: Fund adjusted NAV, Option bounded payoff & full 7x6 = 42 cells closure."""

from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select

from app.db.database import async_session_maker
from app.models.asset_forecast import AssetTermForecast, AssetTermMetricProjection
from app.models.asset_research import (
    AssetDataSourceRegistry,
    AssetSignalOutcome,
    AssetSignalPrediction,
)
from app.models.user import User
from app.schemas.asset_research import (
    AssetAnalysisCreateRequest,
    BondIdentityDetails,
    CryptoProductIdentityDetails,
    FundIdentityDetails,
    FuturesIdentityDetails,
    FxIdentityDetails,
    InstrumentIdentity,
    OptionIdentityDetails,
    RawAssetSnapshot,
    StockIdentityDetails,
)
from app.services.asset_research.calendar import STANDARD_HORIZON_CODES
from app.services.asset_research.compliance import AssetResearchCompliancePolicy
from app.services.asset_research.orchestrator import AssetResearchOrchestrator
from app.services.asset_research.plugins.fund.plugin import FundAssetResearchPlugin
from app.services.asset_research.plugins.option.costs import (
    normalize_per_contract_fee_to_rate,
    parse_option_cost_snapshot,
)
from app.services.asset_research.plugins.option.pricing import (
    OptionPricingInput,
    calculate_option_analytics,
)
from app.services.asset_research.registry import DEFAULT_ASSET_RESEARCH_REGISTRY

CLOSURE_SOURCE_ID = "it209-14-42cell-fixture"

EXPECTED_PRIMARY_METRICS: dict[str, str] = {
    "stock": "stock.total_return_hfq_ratio",
    "bond": "bond.dirty_total_return_ratio",
    "fund": "fund.official_adj_nav_return_ratio",
    "futures": "futures.contract_settlement_return_ratio",
    "option": "option.contract_bounded_return_ratio",
    "fx": "fx.spot_mid_return_ratio",
    "crypto": "crypto.binance_usdt_spot_return_ratio",
}


def _sessions(cutoff: datetime, *, calendar_id: str, hour_utc: int = 7) -> dict[str, Any]:
    rows = []
    for idx in range(1, 420):
        close_dt = (cutoff + timedelta(days=idx)).replace(
            hour=hour_utc, minute=0, second=0, microsecond=0
        )
        rows.append(
            {
                "trading_date": close_dt.date().isoformat(),
                "event_start": (close_dt - timedelta(hours=6)).isoformat(),
                "close_at": close_dt.isoformat(),
            }
        )
    return {
        "calendar_id": calendar_id,
        "official_coverage_end_at": (cutoff + timedelta(days=400)).isoformat(),
        "calendar_version": f"{calendar_id}_2026_V1",
        "sessions": rows,
    }


def _bars(cutoff: datetime, *, end_val: float, count: int = 120) -> list[dict[str, Any]]:
    rows = []
    for offset in range(count - 1, -1, -1):
        ts = cutoff - timedelta(days=offset)
        val = round(end_val * math.exp(-0.0003 * offset + 0.007 * math.sin(offset * 0.4)), 6)
        rows.append(
            {
                "date": ts.date().isoformat(),
                "close_at": ts.isoformat(),
                "vintage_available_at": ts.isoformat(),
                "close": val,
                "high": round(val * 1.006, 6),
                "low": round(val * 0.994, 6),
            }
        )
    return rows


def _option_chain_payload(cutoff: datetime, *, underlying_price: float = 2.50) -> dict[str, Any]:
    policy: dict[str, float | int | str] = {
        "version": "it209-14-chain-v1",
        "min_expiries": 2,
        "min_strikes_per_expiry": 3,
        "min_calendar_pairs": 2,
        "max_quote_age_seconds": 300.0,
        "max_underlying_lag_seconds": 300.0,
        "max_relative_spread": 0.25,
        "min_visible_size": 1.0,
        "min_volume": 1.0,
        "min_open_interest": 1.0,
        "parity_tolerance": 0.05,
        "static_arbitrage_tolerance": 1e-6,
    }
    expiries = (
        (cutoff + timedelta(days=14)).replace(hour=7, minute=0, second=0, microsecond=0),
        (cutoff + timedelta(days=45)).replace(hour=7, minute=0, second=0, microsecond=0),
    )
    records: list[dict[str, float | str]] = []
    for idx, exp_at in enumerate(expiries):
        t_years = (exp_at - cutoff).total_seconds() / (365.0 * 86400.0)
        base_vol = 0.36 + 0.02 * idx
        for strike in (2.40, 2.60, 2.80):
            for right in ("CALL", "PUT"):
                bid_ana = calculate_option_analytics(
                    OptionPricingInput(
                        model="BSM",
                        option_right=right,
                        underlying_price=underlying_price,
                        strike=strike,
                        time_to_expiry_years=t_years,
                        risk_free_rate=0.02,
                        dividend_yield=0.0,
                        volatility=base_vol - 0.004,
                    )
                )
                ask_ana = calculate_option_analytics(
                    OptionPricingInput(
                        model="BSM",
                        option_right=right,
                        underlying_price=underlying_price,
                        strike=strike,
                        time_to_expiry_years=t_years,
                        risk_free_rate=0.02,
                        dividend_yield=0.0,
                        volatility=base_vol + 0.004,
                    )
                )
                assert bid_ana.theoretical_value is not None
                assert ask_ana.theoretical_value is not None
                records.append(
                    {
                        "expiry_at": exp_at.isoformat(),
                        "strike": strike,
                        "option_right": right,
                        "bid": float(bid_ana.theoretical_value),
                        "ask": float(ask_ana.theoretical_value),
                        "bid_size": 50.0,
                        "ask_size": 50.0,
                        "volume": 300.0,
                        "open_interest": 1200.0,
                        "quote_at": cutoff.isoformat(),
                    }
                )
    return {
        "chain_quality_policy": policy,
        "underlying_quote_at": cutoff.isoformat(),
        "chain": records,
    }


def _seven_identities(cutoff: datetime) -> dict[str, InstrumentIdentity]:
    opt_exp = (cutoff + timedelta(days=14)).replace(hour=7, minute=0, second=0, microsecond=0)
    return {
        "stock": InstrumentIdentity(
            asset_type="stock",
            identity_level="PRODUCT",
            canonical_id="stock:SSE:600036.SH:CNY",
            display_symbol="600036.SH",
            name="招商银行",
            venue="SSE",
            currency="CNY",
            timezone="Asia/Shanghai",
            identifier_type="EXCHANGE_SYMBOL",
            identifier_value="600036.SH",
            product_type="EQUITY",
            metadata_version="it209-14-v1",
            details=StockIdentityDetails(exchange_symbol="600036.SH"),
        ),
        "bond": InstrumentIdentity(
            asset_type="bond",
            identity_level="PRODUCT",
            canonical_id="bond:IB:240015:CNY",
            display_symbol="240015.IB",
            name="24附息国债15",
            venue="IB",
            currency="CNY",
            timezone="Asia/Shanghai",
            identifier_type="BOND_CODE",
            identifier_value="240015",
            product_type="GOVERNMENT_BOND",
            metadata_version="it209-14-v1",
            details=BondIdentityDetails(
                bond_identity_kind="LISTING",
                issuer_id="CN_MOF",
                maturity_date=(cutoff + timedelta(days=365 * 5)).date(),
                settlement_calendar_id="IB_CN_BOND",
            ),
        ),
        "fund": InstrumentIdentity(
            asset_type="fund",
            identity_level="PRODUCT",
            canonical_id="fund:SSE:510300.SH:CNY",
            display_symbol="510300.SH",
            name="沪深300ETF",
            venue="SSE",
            currency="CNY",
            timezone="Asia/Shanghai",
            identifier_type="FUND_CODE",
            identifier_value="510300.SH",
            product_type="ETF",
            metadata_version="it209-14-v1",
            details=FundIdentityDetails(
                fund_identity_kind="LISTING",
                fund_id="510300",
                share_class_id="ETF_SH",
                nav_calendar_id="SSE_FUND_NAV",
                official_benchmark_id="000300.SH",
            ),
        ),
        "futures": InstrumentIdentity(
            asset_type="futures",
            identity_level="CONTRACT",
            canonical_id="futures:CFFEX:IF2612:CNY",
            display_symbol="IF2612",
            name="沪深300期货2612",
            venue="CFFEX",
            currency="CNY",
            timezone="Asia/Shanghai",
            identifier_type="CONTRACT_CODE",
            identifier_value="IF2612",
            product_type="FUTURE",
            metadata_version="it209-14-v1",
            details=FuturesIdentityDetails(
                product_code="IF",
                contract_month="2612",
                expiry_at=cutoff + timedelta(days=60),
                contract_multiplier=Decimal("300"),
                trading_calendar_id="CFFEX",
            ),
        ),
        "option": InstrumentIdentity(
            asset_type="option",
            identity_level="CONTRACT",
            canonical_id="option:SSE:10007501.SH:CNY",
            display_symbol="10007501.SH",
            name="50ETF购7月2800",
            venue="SSE",
            currency="CNY",
            timezone="Asia/Shanghai",
            identifier_type="OPTION_CONTRACT_ID",
            identifier_value="10007501.SH",
            product_type="ETF_OPTION",
            metadata_version="it209-14-v1",
            details=OptionIdentityDetails(
                option_contract_id="10007501.SH",
                exchange="SSE",
                underlying_instrument_id="fund:SSE:510050.SH:CNY",
                underlying_contract_id="510050.SH",
                expiry_at=opt_exp,
                last_trade_at=opt_exp,
                strike=Decimal("2.80"),
                option_right="CALL",
                exercise_style="EUROPEAN",
                contract_multiplier=Decimal("10000"),
                settlement_type="PHYSICAL_ETF",
                deliverable="10000 shares 510050.SH",
                quote_unit="CNY_PER_SHARE",
                tick_size=Decimal("0.0001"),
                trading_calendar_id="SSE",
                automatic_exercise_rule="EXERCISE_IF_ITM",
                position_limit_rule="SSE_ETF_OPT_V1",
                margin_rule_version="SSE_MARGIN_V1",
            ),
        ),
        "fx": InstrumentIdentity(
            asset_type="fx",
            identity_level="PRODUCT",
            canonical_id="fx:CFETS:USDCNY:SPOT:CNY",
            display_symbol="USD/CNY",
            name="美元兑人民币即期",
            venue="CFETS",
            currency="CNY",
            timezone="America/New_York",
            identifier_type="CURRENCY_PAIR",
            identifier_value="USD/CNY",
            product_type="SPOT",
            metadata_version="it209-14-v1",
            details=FxIdentityDetails(
                base_currency="USD",
                quote_currency="CNY",
                settlement_type="SPOT",
                settlement_currency="CNY",
                calendar_id="FX_NY17",
                price_convention="CNY_PER_USD",
            ),
        ),
        "crypto": InstrumentIdentity(
            asset_type="crypto",
            identity_level="PRODUCT",
            canonical_id="crypto:BINANCE:ETHUSDT:SPOT:USDT",
            display_symbol="ETHUSDT",
            name="Ethereum Spot USDT",
            venue="BINANCE",
            currency="USDT",
            timezone="UTC",
            identifier_type="VENUE_SYMBOL",
            identifier_value="ETHUSDT",
            product_type="SPOT",
            metadata_version="it209-14-v1",
            details=CryptoProductIdentityDetails(
                base_asset_id="ETH",
                quote_asset_id="USDT",
                settlement_asset_id="USDT",
                market_type="SPOT",
                linear_or_inverse="NOT_APPLICABLE",
            ),
        ),
    }


class _Full42CellAdapter:
    """Deterministic adapter for all 7 asset classes including dividend ETF & worthless-expiry OTM option."""

    declared_source_ids = (CLOSURE_SOURCE_ID,)

    def __init__(self, *, entry_cutoff: datetime) -> None:
        self.entry_cutoff = entry_cutoff

    async def collect(
        self, identity: InstrumentIdentity, *, cutoff_at: datetime
    ) -> RawAssetSnapshot:
        is_matured = cutoff_at > self.entry_cutoff
        at = identity.asset_type
        generic_cost = {
            "cost_model_version": "it209-14-cost-v1",
            "cost_source": "RESEARCH_ASSUMPTION",
            "total_cost_rate": 0.0010,
        }

        if at == "fund":
            # Entry: T-1 official_nav = 4.00, official_adj_nav = 4.80, ETF market price = 4.012 (+30 bps premium).
            # Include an unrevealed T+0 NAV trap (vintage_available_at = cutoff + 6h) of 9.99 -> MUST NOT leak!
            # Maturity (after cash dividend): unit_nav drops to 3.92, but official_adj_nav rises to 4.944 (+3.00%!),
            # ETF market price = 3.92392 (+10 bps premium).
            unit_nav = 3.92 if is_matured else 4.00
            adj_nav = 4.944 if is_matured else 4.80
            mkt_price = 3.92392 if is_matured else 4.012
            prem_bps = 10.0 if is_matured else 30.0
            hist = _bars(cutoff_at - timedelta(days=1), end_val=adj_nav, count=120)
            for r in hist:
                r["official_adj_nav"] = r["close"]
                r["official_nav"] = round(r["close"] / 1.2, 6)
            if not is_matured:
                # Unrevealed T+0 NAV published at T+1 21:00 CST (+6h after cutoff) -> PIT trap!
                hist.append(
                    {
                        "date": cutoff_at.date().isoformat(),
                        "close_at": cutoff_at.isoformat(),
                        "vintage_available_at": (cutoff_at + timedelta(hours=6)).isoformat(),
                        "official_nav": 9.99,
                        "official_adj_nav": 9.99,
                        "close": 9.99,
                    }
                )
            raw_fields: dict[str, Any] = {
                "snapshot": {
                    "price": mkt_price,
                    "bid": round(mkt_price - 0.001, 5),
                    "ask": round(mkt_price + 0.001, 5),
                    "session_close_at": cutoff_at.isoformat(),
                },
                "fund": {
                    "fund_type": "ETF",
                    "listed": True,
                    "official_nav": unit_nav,
                    "official_adj_nav": adj_nav,
                    "etf_market_price_cny": mkt_price,
                    "etf_premium_discount_bps": prem_bps,
                    "benchmark": "000300.SH",
                    "fee_schedule": "management=0.005,custodian=0.001",
                    "holdings_as_of": (cutoff_at - timedelta(days=10)).date().isoformat(),
                    "track_record_months": 72,
                    "cost_snapshot": generic_cost,
                },
                "calendar": _sessions(self.entry_cutoff, calendar_id="SSE_FUND_NAV"),
            }
            caps = ["official_nav", "benchmark", "price"]
        elif at == "option":
            # OTM CALL (S=2.50 vs K=2.80, 14d to expiry, vol=0.36).
            # Arbitrage-free BSM at t=0; at +14d expiry (S=2.45 < 2.80), expires worthless (official_settlement = 0.0)!
            opt_exp = (self.entry_cutoff + timedelta(days=14)).replace(
                hour=7, minute=0, second=0, microsecond=0
            )
            chain_bundle = _option_chain_payload(
                self.entry_cutoff,
                underlying_price=2.45 if is_matured else 2.50,
            )
            target_rec = next(
                r
                for r in chain_bundle["chain"]
                if r["strike"] == 2.80
                and r["option_right"] == "CALL"
                and r["expiry_at"] == opt_exp.isoformat()
            )
            if not is_matured:
                bid_p = float(target_rec["bid"])
                ask_p = float(target_rec["ask"])
                settle_val = None
            elif cutoff_at >= opt_exp:
                # Worthless OTM expiry!
                bid_p = 0.0
                ask_p = 0.0001
                settle_val = 0.0
            else:
                bid_p = round(float(target_rec["bid"]) * 0.5, 6)
                ask_p = round(float(target_rec["ask"]) * 0.5, 6)
                settle_val = None

            hist = _bars(cutoff_at, end_val=max(ask_p, 0.0020), count=120)
            raw_fields = {
                "snapshot": {
                    "price": ask_p
                    if not is_matured
                    else (settle_val if settle_val is not None else bid_p),
                    "bid": bid_p,
                    "ask": ask_p,
                    "quote_at": cutoff_at.isoformat(),
                    "session_close_at": cutoff_at.isoformat(),
                    **({"official_settlement": settle_val} if settle_val is not None else {}),
                },
                "option": {
                    "contract_terms": "10007501.SH:SSE:10000",
                    "underlying_price": 2.45 if is_matured else 2.50,
                    "underlying_kind": "SPOT",
                    "risk_free_rate": 0.02,
                    "dividend_yield": 0.0,
                    "implied_volatility": 0.34 if is_matured else 0.36,
                    "multiplier": 10000.0,
                    **chain_bundle,
                    "cost_snapshot": {
                        "cost_model_version": "sse-etf-option-per-contract-v1",
                        "cost_source": "RESEARCH_ASSUMPTION",
                        "per_contract_commission": 1.6,
                        "per_contract_exchange_fee": 0.3,
                        "entry_slippage_rate": 0.002,
                        "exit_slippage_rate": 0.002,
                        "funding_cost_rate": 0.0,
                        "exercise_settlement_cost_rate": 0.001,
                        "other_cost_rate": 0.0,
                        "reference_premium": float(target_rec["ask"]),
                        "contract_multiplier": 10000.0,
                    },
                },
                "calendar": _sessions(self.entry_cutoff, calendar_id="SSE"),
            }
            caps = ["price", "option_chain", "contract_terms"]
        elif at == "stock":
            p = 36.2 if is_matured else 35.0
            hist = _bars(cutoff_at, end_val=p * 3.0)
            for r in hist:
                r["total_return_hfq"] = r["close"]
                r["raw_close"] = round(r["close"] / 3.0, 4)
            raw_fields = {
                "snapshot": {
                    "price": p,
                    "raw_close": p,
                    "total_return_hfq": p * 3.0,
                    "session_close_at": cutoff_at.isoformat(),
                },
                "stock": {
                    "total_return_hfq": p * 3.0,
                    "raw_close": p,
                    "benchmark_code": "000300.SH",
                    "benchmark_level": 3550.0 if is_matured else 3500.0,
                    "cost_snapshot": generic_cost,
                },
                "calendar": _sessions(self.entry_cutoff, calendar_id="SSE"),
            }
            caps = ["price"]
        elif at == "bond":
            dirty = 102.8 if is_matured else 102.4
            hist = _bars(cutoff_at, end_val=dirty)
            raw_fields = {
                "snapshot": {
                    "price": dirty,
                    "official_valuation": dirty,
                    "bid": dirty - 0.02,
                    "ask": dirty + 0.02,
                    "session_close_at": cutoff_at.isoformat(),
                },
                "bond": {
                    "dirty_price": dirty,
                    "official_valuation": dirty,
                    "yield_to_maturity": 0.0225,
                    "modified_duration": 4.2,
                    "maturity_date": (self.entry_cutoff + timedelta(days=365 * 5))
                    .date()
                    .isoformat(),
                    "curve": "CN_TREASURY",
                    "benchmark": "CGB_5Y",
                    "cashflows": [{"date": "2031-07-01", "amount": 102.25}],
                    "cost_snapshot": generic_cost,
                },
                "calendar": _sessions(self.entry_cutoff, calendar_id="IB_CN_BOND", hour_utc=9),
            }
            caps = ["price", "official_valuation", "curve", "cashflows"]
        elif at == "futures":
            settle = 3850.0 if is_matured else 3810.0
            hist = _bars(cutoff_at, end_val=settle)
            raw_fields = {
                "snapshot": {
                    "price": settle,
                    "settlement": settle,
                    "bid": settle - 0.2,
                    "ask": settle + 0.2,
                    "session_close_at": cutoff_at.isoformat(),
                },
                "futures": {
                    "settlement": settle,
                    "annualized_carry": -0.015,
                    "contract_calendar": "CFFEX",
                    "contract_terms": "IF_300",
                    "cost_snapshot": generic_cost,
                },
                "calendar": _sessions(self.entry_cutoff, calendar_id="CFFEX"),
            }
            caps = ["price", "contract_calendar"]
        elif at == "fx":
            mid = 7.22 if is_matured else 7.20
            hist = _bars(cutoff_at, end_val=mid)
            raw_fields = {
                "snapshot": {
                    "price": mid,
                    "mid": mid,
                    "bid": mid - 0.0005,
                    "ask": mid + 0.0005,
                    "session_close_at": cutoff_at.isoformat(),
                },
                "fx": {
                    "completed_bar": True,
                    "price_convention": "CNY_PER_USD",
                    "carry_estimate": -0.015,
                    "cost_snapshot": generic_cost,
                },
                "calendar": _sessions(self.entry_cutoff, calendar_id="FX_NY17", hour_utc=21),
            }
            caps = ["price", "calendar", "price_convention"]
        else:
            spot = 3450.0 if is_matured else 3400.0
            hist = _bars(cutoff_at, end_val=spot)
            raw_fields = {
                "snapshot": {
                    "price": spot,
                    "bid": spot - 0.5,
                    "ask": spot + 0.5,
                    "session_close_at": cutoff_at.isoformat(),
                },
                "crypto": {
                    "price": spot,
                    "venue_verified": True,
                    "depth_1pct": 5_000_000.0,
                    "stablecoin_depeg_bps": 3.0,
                    "funding_rate": 0.0001,
                    "cost_snapshot": generic_cost,
                },
            }
            caps = ["price", "venue"]

        return RawAssetSnapshot(
            identity=identity,
            cutoff_at=cutoff_at,
            retrieved_at=cutoff_at,
            raw_schema_version="it209-14-v1",
            raw_fields=raw_fields,
            history_rows=hist,
            source_manifest={
                "source_id": CLOSURE_SOURCE_ID,
                "provider": CLOSURE_SOURCE_ID,
                "license_status": "APPROVED",
                "jurisdictions": ["GLOBAL"],
                "capabilities": caps,
                "point_in_time_status": "VERIFIED",
            },
            license_tags=["research-v1"],
            content_hash=hashlib.sha256(
                f"{identity.canonical_id}|{cutoff_at.isoformat()}".encode()
            ).hexdigest(),
        )


def test_option_per_contract_fee_normalization_and_off_exchange_fund_contracts() -> None:
    """Verify per-contract option fee conversion and off-exchange fund quality/auxiliary reason codes."""
    rate = normalize_per_contract_fee_to_rate(
        per_contract_fee=2.0, entry_ask=0.05, contract_multiplier=10_000.0
    )
    assert rate == pytest.approx(0.004)

    parsed, err = parse_option_cost_snapshot(
        {
            "cost_model_version": "per-contract-v1",
            "per_contract_commission": 1.5,
            "per_contract_exchange_fee": 0.5,
            "entry_slippage_rate": 0.001,
            "exit_slippage_rate": 0.001,
            "funding_cost_rate": 0.0,
            "exercise_settlement_cost_rate": 0.0,
            "other_cost_rate": 0.0,
        },
        entry_ask=0.05,
        contract_multiplier=10_000.0,
    )
    assert err is None and parsed is not None
    assert parsed.commission_rate == pytest.approx(0.003)
    assert parsed.exchange_fee_rate == pytest.approx(0.001)
    assert parsed.total_cost_rate == pytest.approx(0.006)

    # Off-exchange OPEN_END fund with < 6 months track record rejects with FUND.TRACK_RECORD_INSUFFICIENT;
    # when eligible, ETF market price & premium/discount projections carry FUND.NOT_APPLICABLE_OFF_EXCHANGE.
    cutoff = datetime(2026, 7, 1, 7, 0, tzinfo=UTC)
    open_end_ident = InstrumentIdentity(
        asset_type="fund",
        identity_level="PRODUCT",
        canonical_id="fund:OTCFUND:000001.OF:CNY",
        display_symbol="000001.OF",
        name="华夏成长混合",
        venue=None,
        currency="CNY",
        timezone="Asia/Shanghai",
        identifier_type="FUND_CODE",
        identifier_value="000001.OF",
        product_type="OPEN_END",
        metadata_version="v1",
        details=FundIdentityDetails(
            fund_identity_kind="SHARE_CLASS",
            fund_id="000001",
            share_class_id="CLASS_A",
            nav_calendar_id="SSE_FUND_NAV",
            official_benchmark_id="000300.SH",
            dealing_frequency="DAILY",
            dealing_channel="OFF_EXCHANGE_TA",
            subscription_cutoff=time(15, 0),
            redemption_cutoff=time(15, 0),
        ),
    )
    plugin = FundAssetResearchPlugin()
    short_snap = RawAssetSnapshot(
        identity=open_end_ident,
        cutoff_at=cutoff,
        retrieved_at=cutoff,
        raw_schema_version="v1",
        raw_fields={
            "snapshot": {},
            "fund": {
                "fund_type": "OPEN_END",
                "official_nav": 1.25,
                "official_adj_nav": 2.50,
                "benchmark": "000300.SH",
                "fee_schedule": "mgmt=0.012",
                "holdings_as_of": "2026-06-30",
                "track_record_months": 4,
                "cost_snapshot": {"cost_model_version": "v1", "total_cost_rate": 0.0015},
            },
            "calendar": _sessions(cutoff, calendar_id="SSE_FUND_NAV"),
        },
        history_rows=_bars(cutoff - timedelta(days=1), end_val=2.50, count=90),
        source_manifest={
            "license_status": "APPROVED",
            "capabilities": ["official_nav", "benchmark"],
            "point_in_time_status": "VERIFIED",
        },
        license_tags=["APPROVED"],
        content_hash="f" * 64,
    )
    q_short = plugin.assess_quality(short_snap)
    assert q_short.status == "REJECTED"
    assert "FUND.TRACK_RECORD_INSUFFICIENT" in q_short.reason_codes

    mature_snap = short_snap.model_copy(
        update={
            "raw_fields": {
                **short_snap.raw_fields,
                "fund": {**short_snap.raw_fields["fund"], "track_record_months": 48},
            }
        }
    )
    q_ok = plugin.assess_quality(mature_snap)
    assert q_ok.status == "ELIGIBLE"
    eligible = plugin.promote_snapshot(mature_snap, q_ok)
    assert eligible is not None
    tfs = plugin.build_term_forecasts(
        snapshot=mature_snap,
        features=plugin.compute_features(eligible),
        quality=q_ok,
    )
    assert len(tfs) == 6
    for aux in tfs[1].auxiliary_projections:
        assert aux.quantiles == {}
        assert aux.reason_codes == ["FUND.NOT_APPLICABLE_OFF_EXCHANGE"]


@pytest.mark.asyncio
async def test_all_7_assets_x_6_horizons_42_cells_closure_and_otm_option_worthless_expiry() -> None:
    """Close all 7 assets x 6 horizons = 42 cells end-to-end, verifying dividend ETF & worthless-expiry OTM option."""
    entry_cutoff = datetime(2026, 7, 1, 7, 0, tzinfo=UTC)
    identities = _seven_identities(entry_cutoff)
    assert set(identities) == set(DEFAULT_ASSET_RESEARCH_REGISTRY.asset_types)
    adapter = _Full42CellAdapter(entry_cutoff=entry_cutoff)
    signed_policy = AssetResearchCompliancePolicy(
        operator_jurisdiction="CN",
        directional_fx_crypto_enabled=False,
        restricted_distribution_view_approved=True,
    )

    async with async_session_maker() as db:
        user = User(
            username="it209_14_closure",
            email="it209_14_closure@example.test",
            hashed_password="h",
        )
        db.add_all(
            [
                user,
                AssetDataSourceRegistry(
                    source_id=CLOSURE_SOURCE_ID,
                    asset_types=list(identities.keys()),
                    jurisdictions=["GLOBAL"],
                    license_status="APPROVED",
                    allowed_uses=["RESEARCH_ONLY"],
                    redistribution_policy="NO_REDISTRIBUTION",
                    derived_data_policy="ALLOWED",
                    retention_policy="research-v1",
                    effective_from=datetime(2020, 1, 1, tzinfo=UTC),
                    freshness_sla={},
                    enabled=True,
                ),
            ]
        )
        await db.flush()
        uid = str(user.id)

        orchestrator = AssetResearchOrchestrator(
            db,
            data_adapter=adapter,
            compliance_policy=signed_policy,
        )
        for ident in identities.values():
            await orchestrator.persist_identity(ident, valid_from=datetime(2020, 1, 1, tzinfo=UTC))

        predictions_by_asset: dict[str, AssetSignalPrediction] = {}
        for asset_type, ident in identities.items():
            task = await orchestrator.create_and_run(
                user_id=uid,
                request=AssetAnalysisCreateRequest(
                    asset_type=asset_type,
                    canonical_id=ident.canonical_id,
                ),
                cutoff_at=entry_cutoff,
            )
            assert task.status == "SUCCEEDED", f"{asset_type} failed: {task.error_code}"
            res = await orchestrator.get_result(user_id=uid, task_id=task.id)
            assert res is not None and res.prediction_id is not None
            assert res.published_decision is not None
            assert res.published_decision.execution_disabled is True
            assert len(res.term_forecasts) == 6
            pred = await db.get(AssetSignalPrediction, res.prediction_id)
            assert pred is not None
            predictions_by_asset[asset_type] = pred

        await db.commit()

        # 1. Verify full 7 x 6 = 42 cells persisted in asset_term_forecasts!
        all_tfs = list(
            (
                await db.execute(
                    select(AssetTermForecast).where(
                        AssetTermForecast.prediction_id.in_(
                            [p.id for p in predictions_by_asset.values()]
                        )
                    )
                )
            ).scalars()
        )
        assert len(all_tfs) == 42
        for asset_type, pred in predictions_by_asset.items():
            rows = [tf for tf in all_tfs if tf.prediction_id == pred.id]
            assert {tf.horizon_code for tf in rows} == set(STANDARD_HORIZON_CODES)
            assert all(tf.unit == "ratio" for tf in rows)
            assert all(
                tf.primary_metric_code == EXPECTED_PRIMARY_METRICS[asset_type] for tf in rows
            )

        # 2. Fund PIT T+1 lag check: unrevealed T+0 NAV trap (9.99) excluded from reference series!
        fund_series = await orchestrator.get_prediction_reference_series(
            user_id=uid,
            prediction_id=predictions_by_asset["fund"].id,
        )
        assert fund_series is not None
        assert all(pt.value < 6.0 for pt in fund_series.points)
        assert fund_series.points[-1].value == pytest.approx(4.00, rel=1e-5)

        # 3. Option boundedness & EXPIRY_CAPPED check across 6 horizons
        opt_tfs = {
            tf.horizon_code: tf
            for tf in all_tfs
            if tf.prediction_id == predictions_by_asset["option"].id
        }
        assert opt_tfs["7d"].maturity_reason == "HORIZON_REACHED"
        for capped_h in ("30d", "90d", "180d", "365d"):
            assert opt_tfs[capped_h].maturity_reason == "EXPIRY_CAPPED"
        for h_code, tf in opt_tfs.items():
            rq = tf.return_quantiles_json
            pq = tf.price_quantiles_json
            assert rq["p10"] >= -1.0
            assert rq["p10"] <= rq["p25"] <= rq["p50"] <= rq["p75"] <= rq["p90"]
            assert pq["p10"] >= 0.0
            assert pq["p10"] <= pq["p25"] <= pq["p50"] <= pq["p75"] <= pq["p90"]
            aux_rows = list(
                (
                    await db.execute(
                        select(AssetTermMetricProjection).where(
                            AssetTermMetricProjection.term_forecast_id == tf.id
                        )
                    )
                ).scalars()
            )
            aux_by_code = {a.metric_code: a for a in aux_rows}
            assert set(aux_by_code) == {
                "option.underlying_return_ratio",
                "option.iv_change_vol_pts",
            }
            if h_code in {"30d", "90d", "180d", "365d"}:
                # Deep OTM CALL at expiry has worthless point mass at -1.0 return / 0.0 premium!
                assert rq["p50"] == pytest.approx(-1.0)
                assert pq["p50"] == pytest.approx(0.0)
                assert aux_by_code["option.iv_change_vol_pts"].quantiles_json == {}
                assert aux_by_code["option.iv_change_vol_pts"].reason_codes_json == [
                    "OPTION.IV_NOT_APPLICABLE_AT_EXPIRY"
                ]
            else:
                assert aux_by_code["option.iv_change_vol_pts"].unit == "vol_pts"
                assert bool(aux_by_code["option.iv_change_vol_pts"].quantiles_json)

        # 4. Evaluate all 42 cells past +380d and verify dividend ETF & worthless-expiry option outcomes!
        eval_errors: dict[str, str] = {}
        await orchestrator.evaluate_due_outcomes(
            cutoff_at=entry_cutoff + timedelta(days=380),
            prediction_ids=[p.id for p in predictions_by_asset.values()],
            errors=eval_errors,
        )
        assert eval_errors == {}

        all_outcomes = list(
            (
                await db.execute(
                    select(AssetSignalOutcome).where(
                        AssetSignalOutcome.prediction_id.in_(
                            [p.id for p in predictions_by_asset.values()]
                        ),
                        AssetSignalOutcome.outcome_kind.like("%.term_distribution"),
                    )
                )
            ).scalars()
        )
        assert len(all_outcomes) == 42
        assert all(out.status == "SCORED" for out in all_outcomes)

        # Fund dividend-paying ETF outcome: unit_nav dropped 4.00 -> 3.92, but official_adj_nav rose 4.80 -> 4.944 (+3.00%)!
        fund_out_7d = next(
            o
            for o in all_outcomes
            if o.prediction_id == predictions_by_asset["fund"].id and o.horizon_code == "7d"
        )
        assert float(fund_out_7d.gross_return) == pytest.approx(0.03, abs=1e-6)
        fund_aux = {
            item["metric_code"]: item for item in fund_out_7d.metrics_json["auxiliary_outcomes"]
        }
        assert fund_aux["fund.etf_premium_discount_bps"]["status"] == "SCORED"
        assert fund_aux["fund.etf_premium_discount_bps"]["actual_value"] == pytest.approx(10.0)

        # Option worthless OTM expiry outcome on 30d (EXPIRY_CAPPED at +14d): gross_return == -1.0!
        opt_out_30d = next(
            o
            for o in all_outcomes
            if o.prediction_id == predictions_by_asset["option"].id and o.horizon_code == "30d"
        )
        assert opt_out_30d.gross_return == Decimal("-1")
        assert Decimal(str(opt_out_30d.total_cost)) > Decimal("0.005")
        assert opt_out_30d.net_return == Decimal("-1") - Decimal(str(opt_out_30d.total_cost))
        opt_aux_30d = {
            item["metric_code"]: item for item in opt_out_30d.metrics_json["auxiliary_outcomes"]
        }
        assert opt_aux_30d["option.iv_change_vol_pts"]["status"] == "NOT_APPLICABLE"
        assert opt_aux_30d["option.underlying_return_ratio"]["status"] == "SCORED"
