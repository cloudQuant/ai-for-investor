"""IT209-11 E2-CONTRACT: First-batch 4 assets x 6 horizons (24 cells) end-to-end verification."""

from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api._dependencies import get_current_user
from app.db.database import async_session_maker
from app.main import app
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
    FuturesIdentityDetails,
    FxIdentityDetails,
    InstrumentIdentity,
    RawAssetSnapshot,
)
from app.schemas.auth import TokenPayload
from app.services.asset_research.calendar import STANDARD_HORIZON_CODES
from app.services.asset_research.compliance import AssetResearchCompliancePolicy
from app.services.asset_research.model_artifacts import compute_term_forecast_head_spec_hash
from app.services.asset_research.orchestrator import AssetResearchOrchestrator
from app.services.asset_research.plugins.crypto.plugin import CRYPTO_SINGLE_VENUE_BENCHMARK_ID
from app.services.asset_research.term_outcome_scorer import aggregate_term_distribution_scorecard

SOURCE_ID = "it209-11-24cell-fixture"


def _sha(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _governed_sessions(cutoff: datetime, *, count: int = 420, hour_utc: int = 7) -> dict[str, Any]:
    sessions = []
    for idx in range(1, count + 1):
        close_dt = (cutoff + timedelta(days=idx)).replace(
            hour=hour_utc, minute=0, second=0, microsecond=0
        )
        sessions.append(
            {
                "trading_date": close_dt.date().isoformat(),
                "event_start": (close_dt - timedelta(hours=6)).isoformat(),
                "close_at": close_dt.isoformat(),
            }
        )
    return {
        "official_coverage_end_at": (cutoff + timedelta(days=400)).isoformat(),
        "calendar_version": "GOV_2026_2027_V1",
        "sessions": sessions,
    }


def _history_bars(
    cutoff: datetime,
    *,
    bars: int = 120,
    end_price: float = 100.0,
    daily_drift: float = 0.0005,
    include_future_leak_trap: bool = False,
    ytm_end: float | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for offset in range(bars - 1, -1, -1):
        ts = cutoff - timedelta(days=offset)
        wave = 0.008 * math.sin(offset * 0.45)
        price = round(end_price * math.exp(-daily_drift * offset + wave), 6)
        row: dict[str, Any] = {
            "date": ts.date().isoformat(),
            "close_at": ts.isoformat(),
            "vintage_available_at": ts.isoformat(),
            "vintage_seq": 1,
            "close": price,
            "high": round(price * 1.006, 6),
            "low": round(price * 0.994, 6),
        }
        if ytm_end is not None:
            row["ytm"] = round(ytm_end - 0.00002 * offset, 6)
        rows.append(row)

    if include_future_leak_trap:
        # 1) Bar strictly after cutoff_at -> MUST be excluded by PIT reference-series endpoint.
        future_ts = cutoff + timedelta(days=2)
        rows.append(
            {
                "date": future_ts.date().isoformat(),
                "close_at": future_ts.isoformat(),
                "vintage_available_at": future_ts.isoformat(),
                "vintage_seq": 1,
                "close": end_price * 9.99,
            }
        )
        # 2) Post-cutoff revision of cutoff bar -> MUST be excluded in favor of seq=1.
        rows.append(
            {
                "date": cutoff.date().isoformat(),
                "close_at": cutoff.isoformat(),
                "vintage_available_at": (cutoff + timedelta(hours=12)).isoformat(),
                "vintage_seq": 2,
                "close": end_price * 8.88,
            }
        )
    return rows


def _identities(cutoff: datetime) -> dict[str, InstrumentIdentity]:
    return {
        "futures": InstrumentIdentity(
            asset_type="futures",
            identity_level="CONTRACT",
            canonical_id="futures:CFFEX:IF2609:CNY",
            display_symbol="IF2609",
            name="沪深300股指期货2609",
            venue="CFFEX",
            currency="CNY",
            timezone="Asia/Shanghai",
            identifier_type="CONTRACT_CODE",
            identifier_value="IF2609",
            product_type="FUTURE",
            metadata_version="it209-11-v1",
            details=FuturesIdentityDetails(
                product_code="IF",
                contract_month="2609",
                expiry_at=cutoff + timedelta(days=45),
                contract_multiplier=Decimal("300"),
                trading_calendar_id="CFFEX",
            ),
        ),
        "bond": InstrumentIdentity(
            asset_type="bond",
            identity_level="PRODUCT",
            canonical_id="bond:IB:240011:CNY",
            display_symbol="240011.IB",
            name="24附息国债11",
            venue="IB",
            currency="CNY",
            timezone="Asia/Shanghai",
            identifier_type="BOND_CODE",
            identifier_value="240011",
            product_type="GOVERNMENT_BOND",
            metadata_version="it209-11-v1",
            details=BondIdentityDetails(
                bond_identity_kind="LISTING",
                issuer_id="CN_MOF",
                maturity_date=(cutoff + timedelta(days=365 * 5)).date(),
                settlement_calendar_id="IB_CN_BOND",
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
            metadata_version="it209-11-v1",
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
            canonical_id="crypto:BINANCE:BTCUSDT:SPOT:USDT",
            display_symbol="BTCUSDT",
            name="Bitcoin Spot USDT (Binance)",
            venue="BINANCE",
            currency="USDT",
            timezone="UTC",
            identifier_type="VENUE_SYMBOL",
            identifier_value="BTCUSDT",
            product_type="SPOT",
            metadata_version="it209-11-v1",
            details=CryptoProductIdentityDetails(
                base_asset_id="BTC",
                quote_asset_id="USDT",
                settlement_asset_id="USDT",
                market_type="SPOT",
                linear_or_inverse="NOT_APPLICABLE",
            ),
        ),
    }


class _FirstBatch24CellAdapter:
    """Deterministic PIT adapter supporting entry + maturity snapshots across all 4 assets."""

    declared_source_ids = (SOURCE_ID,)

    def __init__(self, *, entry_cutoff: datetime, reciprocal_fx_feed: bool = False) -> None:
        self.entry_cutoff = entry_cutoff
        self.reciprocal_fx_feed = reciprocal_fx_feed

    async def collect(
        self, identity: InstrumentIdentity, *, cutoff_at: datetime
    ) -> RawAssetSnapshot:
        is_matured = cutoff_at > self.entry_cutoff
        days_elapsed = max(0.0, (cutoff_at - self.entry_cutoff).total_seconds() / 86400.0)
        asset_type = identity.asset_type
        cost = {
            "cost_model_version": "it209-11-cost-v1",
            "cost_source": "RESEARCH_ASSUMPTION",
            "total_cost_rate": 0.0012,
        }

        if asset_type == "futures":
            cal = {"calendar_id": "CFFEX", **_governed_sessions(self.entry_cutoff, hour_utc=7)}
            settle = round(3800.0 * (1.0 + 0.001 * days_elapsed), 4) if is_matured else 3800.0
            raw_fields: dict[str, Any] = {
                "snapshot": {
                    "price": settle,
                    "settlement": settle,
                    "bid": settle - 0.4,
                    "ask": settle + 0.4,
                    "session_close_at": cutoff_at.isoformat(),
                },
                "futures": {
                    "settlement": settle,
                    "annualized_carry": -0.024,
                    "contract_calendar": "CFFEX",
                    "contract_terms": "IF_300_CNY",
                    "cost_snapshot": cost,
                },
                "calendar": cal,
            }
            caps = ["price", "contract_calendar"]
            hist = _history_bars(
                cutoff_at,
                bars=130,
                end_price=settle,
                include_future_leak_trap=not is_matured,
            )
        elif asset_type == "bond":
            cal = {"calendar_id": "IB_CN_BOND", **_governed_sessions(self.entry_cutoff, hour_utc=9)}
            # Rising-yield bond scenario: YTM rises +35 bps at maturity -> dirty price drops!
            dirty = 101.20 if is_matured else 102.50
            ytm = 0.0265 if is_matured else 0.0230
            coupon_paid = 0.15 if is_matured else 0.0
            raw_fields = {
                "snapshot": {
                    "price": dirty,
                    "official_valuation": dirty,
                    "bid": dirty - 0.03,
                    "ask": dirty + 0.03,
                    "session_close_at": cutoff_at.isoformat(),
                },
                "bond": {
                    "clean_price": round(dirty - 0.80, 4),
                    "accrued_interest": 0.80,
                    "dirty_price": dirty,
                    "official_valuation": dirty,
                    "yield_to_maturity": ytm,
                    "modified_duration": 4.5,
                    "yield_change_bps": 12.0,
                    "coupon_paid_in_window": coupon_paid,
                    "maturity_date": (self.entry_cutoff + timedelta(days=365 * 5))
                    .date()
                    .isoformat(),
                    "curve": "CN_TREASURY_CURVE",
                    "benchmark": "CN_TREASURY_5Y",
                    "cashflows": [
                        {
                            "date": (self.entry_cutoff + timedelta(days=365 * 5))
                            .date()
                            .isoformat(),
                            "amount": 102.3,
                        }
                    ],
                    "cost_snapshot": cost,
                },
                "calendar": cal,
            }
            caps = ["price", "official_valuation", "curve", "cashflows"]
            hist = _history_bars(
                cutoff_at,
                bars=130,
                end_price=dirty,
                daily_drift=-0.0002,
                include_future_leak_trap=not is_matured,
                ytm_end=ytm,
            )
        elif asset_type == "fx":
            cal = {"calendar_id": "FX_NY17", **_governed_sessions(self.entry_cutoff, hour_utc=21)}
            cny_per_usd = round(7.2000 * (1.0 + 0.0004 * days_elapsed), 6) if is_matured else 7.2000
            reported_mid = round(1.0 / cny_per_usd, 8) if self.reciprocal_fx_feed else cny_per_usd
            feed_conv = "USD_PER_CNY" if self.reciprocal_fx_feed else "CNY_PER_USD"
            raw_fields = {
                "snapshot": {
                    "price": reported_mid,
                    "mid": reported_mid,
                    "bid": round(reported_mid * 0.9998, 8),
                    "ask": round(reported_mid * 1.0002, 8),
                    "session_close_at": cutoff_at.isoformat(),
                },
                "fx": {
                    "completed_bar": True,
                    "price_convention": feed_conv,
                    "carry_estimate": -0.018,
                    "rate_differential": -0.018,
                    "cost_snapshot": cost,
                },
                "calendar": cal,
            }
            caps = ["price", "calendar", "price_convention"]
            hist = _history_bars(
                cutoff_at,
                bars=130,
                end_price=reported_mid,
                include_future_leak_trap=not is_matured,
            )
        else:
            spot = round(64000.0 * (1.0 + 0.002 * days_elapsed), 4) if is_matured else 64000.0
            raw_fields = {
                "snapshot": {
                    "price": spot,
                    "bid": spot - 2.0,
                    "ask": spot + 2.0,
                    "session_close_at": cutoff_at.isoformat(),
                },
                "crypto": {
                    "price": spot,
                    "venue_verified": True,
                    "depth_1pct": 8_500_000.0,
                    "stablecoin_usd_rate": 0.9994 if not is_matured else 0.9998,
                    "stablecoin_depeg_bps": 6.0 if not is_matured else 2.0,
                    "funding_rate": 0.00015,
                    "cost_snapshot": cost,
                },
            }
            caps = ["price", "venue"]
            hist = _history_bars(
                cutoff_at,
                bars=130,
                end_price=spot,
                include_future_leak_trap=not is_matured,
            )

        return RawAssetSnapshot(
            identity=identity,
            cutoff_at=cutoff_at,
            retrieved_at=cutoff_at,
            raw_schema_version="it209-11-v1",
            raw_fields=raw_fields,
            history_rows=hist,
            source_manifest={
                "source_id": SOURCE_ID,
                "provider": SOURCE_ID,
                "license_status": "APPROVED",
                "jurisdictions": ["GLOBAL"],
                "capabilities": caps,
                "point_in_time_status": "VERIFIED",
            },
            license_tags=["research-v1"],
            content_hash=_sha(
                identity.canonical_id, cutoff_at.isoformat(), str(self.reciprocal_fx_feed)
            ),
        )


@pytest.mark.asyncio
async def test_first_batch_24_cells_persistence_api_pit_series_and_maturity_scorecard() -> None:
    """Verify all 4 assets x 6 horizons = 24 cells end-to-end: DB -> API -> PIT series -> maturity outcomes."""
    entry_cutoff = datetime(2026, 7, 1, 9, 0, tzinfo=UTC)
    identities = _identities(entry_cutoff)
    adapter = _FirstBatch24CellAdapter(entry_cutoff=entry_cutoff)
    signed_policy = AssetResearchCompliancePolicy(
        operator_jurisdiction="CN",
        directional_fx_crypto_enabled=False,
        restricted_distribution_view_approved=True,
    )

    async with async_session_maker() as db:
        owner = User(
            username="it209_11_owner", email="it209_11_owner@example.test", hashed_password="h"
        )
        other = User(
            username="it209_11_other", email="it209_11_other@example.test", hashed_password="h"
        )
        db.add_all(
            [
                owner,
                other,
                AssetDataSourceRegistry(
                    source_id=SOURCE_ID,
                    asset_types=["futures", "bond", "fx", "crypto"],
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
        owner_id, other_id = str(owner.id), str(other.id)

        orchestrator = AssetResearchOrchestrator(
            db,
            data_adapter=adapter,
            compliance_policy=signed_policy,
        )
        for ident in identities.values():
            await orchestrator.persist_identity(ident, valid_from=datetime(2020, 1, 1, tzinfo=UTC))

        tasks_by_asset: dict[str, Any] = {}
        predictions_by_asset: dict[str, AssetSignalPrediction] = {}
        for asset_type, ident in identities.items():
            task = await orchestrator.create_and_run(
                user_id=owner_id,
                request=AssetAnalysisCreateRequest(
                    asset_type=asset_type,  # type: ignore[arg-type]
                    canonical_id=ident.canonical_id,
                ),
                cutoff_at=entry_cutoff,
            )
            assert task.status == "SUCCEEDED"
            tasks_by_asset[asset_type] = task
            res = await orchestrator.get_result(user_id=owner_id, task_id=task.id)
            assert res is not None and res.prediction_id is not None
            assert len(res.term_forecasts) == 6
            pred = await db.get(AssetSignalPrediction, res.prediction_id)
            assert pred is not None
            predictions_by_asset[asset_type] = pred

        await db.commit()

        # 1. Verify 4 x 6 = 24 cells persisted in asset_term_forecasts + asset-specific auxiliaries.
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
        assert len(all_tfs) == 24
        assert all(tf.unit == "ratio" for tf in all_tfs)

        # Futures: 1d/7d/30d HORIZON_REACHED, 90d/180d/365d EXPIRY_CAPPED at +45d
        fut_tfs = {
            tf.horizon_code: tf
            for tf in all_tfs
            if tf.prediction_id == predictions_by_asset["futures"].id
        }
        assert set(fut_tfs) == set(STANDARD_HORIZON_CODES)
        assert fut_tfs["30d"].maturity_reason == "HORIZON_REACHED"
        for capped_h in ("90d", "180d", "365d"):
            assert fut_tfs[capped_h].maturity_reason == "EXPIRY_CAPPED"
            assert fut_tfs[capped_h].effective_horizon_code.startswith("EXPIRY_CAPPED_")
            assert (
                fut_tfs[capped_h].primary_metric_code == "futures.contract_settlement_return_ratio"
            )

        # Bond: dirty_total_return_ratio in main table, bond.ytm_change_bps in auxiliary table with inverse sign
        bond_tfs = {
            tf.horizon_code: tf
            for tf in all_tfs
            if tf.prediction_id == predictions_by_asset["bond"].id
        }
        bond_7d = bond_tfs["7d"]
        assert bond_7d.primary_metric_code == "bond.dirty_total_return_ratio"
        assert bond_7d.up_probability is not None
        assert bond_7d.up_probability <= bond_7d.gross_up_probability
        bond_aux_7d = (
            await db.execute(
                select(AssetTermMetricProjection).where(
                    AssetTermMetricProjection.term_forecast_id == bond_7d.id
                )
            )
        ).scalar_one()
        assert bond_aux_7d.metric_code == "bond.ytm_change_bps"
        assert bond_aux_7d.unit == "bps"
        ytm_q = bond_aux_7d.quantiles_json
        assert ytm_q["p10"] <= ytm_q["p25"] <= ytm_q["p50"] <= ytm_q["p75"] <= ytm_q["p90"]
        # Rising-yield shock (-drift on dirty return) produces positive expected YTM change in bps!
        assert float(bond_aux_7d.point_estimate) > 0.0

        # FX: locked CNY_PER_USD convention
        fx_tfs = {
            tf.horizon_code: tf
            for tf in all_tfs
            if tf.prediction_id == predictions_by_asset["fx"].id
        }
        assert fx_tfs["7d"].return_basis == "spot_mid:CNY_PER_USD"
        assert fx_tfs["7d"].currency == "CNY"

        # Crypto: single-venue Binance USDT benchmark physically isolated from composite USD
        crypto_tfs = {
            tf.horizon_code: tf
            for tf in all_tfs
            if tf.prediction_id == predictions_by_asset["crypto"].id
        }
        expected_single_hash = compute_term_forecast_head_spec_hash(
            asset_type="crypto",
            horizon_code="7d",
            primary_metric_code="crypto.binance_usdt_spot_return_ratio",
            return_basis="spot_close_usdt",
            price_benchmark_id=CRYPTO_SINGLE_VENUE_BENCHMARK_ID,
        )
        composite_usd_hash = compute_term_forecast_head_spec_hash(
            asset_type="crypto",
            horizon_code="7d",
            primary_metric_code="crypto.composite_usd_spot_return_ratio",
            return_basis="spot_close_usd",
            price_benchmark_id="CRYPTO_COMPOSITE_SPOT_USD_V1",
        )
        assert crypto_tfs["7d"].head_spec_hash == expected_single_hash
        assert crypto_tfs["7d"].head_spec_hash != composite_usd_hash
        # With 130 daily bars, 180d & 365d have N_eff < 10 -> hard SCENARIO_CONE_ONLY null probabilities!
        for long_h in ("180d", "365d"):
            assert crypto_tfs[long_h].disclosure_tier == "SCENARIO_CONE_ONLY"
            assert crypto_tfs[long_h].up_probability is None
            assert (
                crypto_tfs[long_h].return_quantiles_json["p10"]
                < crypto_tfs[long_h].return_quantiles_json["p90"]
            )

        # 2. Verify HTTP API endpoints (/term-forecasts, /reference-series) + PIT truncation + Tenant ACL.
        from app.api.asset_research import get_asset_research_orchestrator

        app.dependency_overrides[get_current_user] = lambda: TokenPayload(
            sub=owner_id, username="it209_11_owner", exp=9999999999, token_type="access"
        )
        app.dependency_overrides[get_asset_research_orchestrator] = lambda: (
            AssetResearchOrchestrator(db, data_adapter=adapter, compliance_policy=signed_policy)
        )
        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                bond_pred_id = predictions_by_asset["bond"].id
                tf_resp = await client.get(
                    f"/api/v1/asset-research/predictions/{bond_pred_id}/term-forecasts"
                )
                assert tf_resp.status_code == 200, tf_resp.text
                tf_json = tf_resp.json()
                assert [item["horizon_code"] for item in tf_json] == list(STANDARD_HORIZON_CODES)
                assert (
                    tf_json[1]["auxiliary_projections"][0]["metric_code"] == "bond.ytm_change_bps"
                )
                assert tf_json[1]["auxiliary_projections"][0]["unit"] == "bps"

                ref_resp = await client.get(
                    f"/api/v1/asset-research/predictions/{bond_pred_id}/reference-series",
                    params={"limit": 200},
                )
                assert ref_resp.status_code == 200
                ref_json = ref_resp.json()
                assert ref_json["primary_metric_code"] == "bond.dirty_total_return_ratio"
                assert len(ref_json["points"]) == 130
                # Verify zero post-cutoff bars (9.99x) and zero post-cutoff vintage revisions (8.88x)!
                for pt in ref_json["points"]:
                    obs_dt = datetime.fromisoformat(pt["observed_at"].replace("Z", "+00:00"))
                    assert obs_dt <= entry_cutoff
                    assert pt["value"] < 200.0
                assert ref_json["points"][-1]["value"] == pytest.approx(102.50)
                assert ref_json["points"][-1]["auxiliary_values"]["bond.ytm_bps"] == pytest.approx(
                    230.0
                )

                # Reject cutoff_at > prediction.as_of_at (422)
                future_q = (entry_cutoff + timedelta(days=1)).isoformat()
                bad_cutoff_resp = await client.get(
                    f"/api/v1/asset-research/predictions/{bond_pred_id}/reference-series",
                    params={"cutoff_at": future_q},
                )
                assert bad_cutoff_resp.status_code == 422

                # Tenant ACL: User B cannot read User A's private term-forecasts or reference-series
                app.dependency_overrides[get_current_user] = lambda: TokenPayload(
                    sub=other_id, username="it209_11_other", exp=9999999999, token_type="access"
                )
                acl_tf = await client.get(
                    f"/api/v1/asset-research/predictions/{bond_pred_id}/term-forecasts"
                )
                acl_ref = await client.get(
                    f"/api/v1/asset-research/predictions/{bond_pred_id}/reference-series"
                )
                assert acl_tf.status_code == 404
                assert acl_ref.status_code == 404
        finally:
            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_asset_research_orchestrator, None)

        # 3. Advance evaluation clock past all 24 cells (+380d) and verify maturity outcome scorecards!
        eval_errors: dict[str, str] = {}
        await orchestrator.evaluate_due_outcomes(
            cutoff_at=entry_cutoff + timedelta(days=380),
            prediction_ids=[p.id for p in predictions_by_asset.values()],
            errors=eval_errors,
        )
        assert eval_errors == {}

        term_outcomes = list(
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
        assert len(term_outcomes) == 24
        assert all(out.status == "SCORED" for out in term_outcomes)

        # Verify exact cost deduction, rising-yield bond sign & bps error, and futures EXPIRY_CAPPED deduplication.
        for out in term_outcomes:
            assert (
                out.gross_return is not None
                and out.net_return is not None
                and out.total_cost is not None
            )
            assert out.total_cost == Decimal("0.0012")
            assert abs((out.gross_return - out.total_cost) - out.net_return) <= Decimal("1e-9")

        bond_out_7d = next(
            o
            for o in term_outcomes
            if o.prediction_id == predictions_by_asset["bond"].id and o.horizon_code == "7d"
        )
        # Entry dirty 102.50 -> Exit dirty 101.20 + 0.15 coupon = 101.35 -> negative dirty total return!
        expected_bond_gross = (Decimal("101.35") / Decimal("102.50")) - Decimal("1")
        assert abs(Decimal(str(bond_out_7d.gross_return)) - expected_bond_gross) <= Decimal("1e-7")
        assert Decimal(str(bond_out_7d.gross_return)) < Decimal("0")
        aux_scored = next(
            item
            for item in bond_out_7d.metrics_json["auxiliary_outcomes"]
            if item["metric_code"] == "bond.ytm_change_bps"
        )
        assert aux_scored["status"] == "SCORED"
        assert aux_scored["unit"] == "bps"
        assert aux_scored["actual_value"] == pytest.approx(35.0)  # +35 bps rising yield!

        fut_outcomes = [
            o for o in term_outcomes if o.prediction_id == predictions_by_asset["futures"].id
        ]
        fut_summary = aggregate_term_distribution_scorecard(fut_outcomes)
        # 1d, 7d, 30d have 3 distinct exits; 90d, 180d, 365d share 1 capped exit -> 4 unique exits!
        assert fut_summary.n_total_scored_rows == 6
        assert fut_summary.n_deduplicated_events == 4
        assert fut_summary.n_interval_scored == 4


@pytest.mark.asyncio
async def test_fx_reciprocal_normalization_and_default_cn_region_restricted_redaction() -> None:
    """Verify reciprocal FX quote normalization to locked CNY_PER_USD and default CN redaction."""
    cutoff = datetime(2026, 7, 1, 9, 0, tzinfo=UTC)
    fx_ident = _identities(cutoff)["fx"]
    reciprocal_adapter = _FirstBatch24CellAdapter(entry_cutoff=cutoff, reciprocal_fx_feed=True)
    cn_default_policy = AssetResearchCompliancePolicy(
        operator_jurisdiction="CN",
        directional_fx_crypto_enabled=False,
        restricted_distribution_view_approved=False,
    )

    async with async_session_maker() as db:
        user = User(
            username="it209_11_fx_cn", email="it209_11_fx_cn@example.test", hashed_password="h"
        )
        db.add_all(
            [
                user,
                AssetDataSourceRegistry(
                    source_id=SOURCE_ID,
                    asset_types=["fx"],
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

        orchestrator = AssetResearchOrchestrator(
            db,
            data_adapter=reciprocal_adapter,
            compliance_policy=cn_default_policy,
        )
        await orchestrator.persist_identity(fx_ident, valid_from=datetime(2020, 1, 1, tzinfo=UTC))
        task = await orchestrator.create_and_run(
            user_id=str(user.id),
            request=AssetAnalysisCreateRequest(asset_type="fx", canonical_id=fx_ident.canonical_id),
            cutoff_at=cutoff,
        )
        result = await orchestrator.get_result(user_id=str(user.id), task_id=task.id)
        assert result is not None and result.prediction_id is not None

        # DB still persists unredacted 6-horizon rows & base_reference_value normalized to 7.2000 CNY_PER_USD!
        db_tfs = list(
            (
                await db.execute(
                    select(AssetTermForecast).where(
                        AssetTermForecast.prediction_id == result.prediction_id
                    )
                )
            ).scalars()
        )
        assert len(db_tfs) == 6
        tf_7d_db = next(tf for tf in db_tfs if tf.horizon_code == "7d")
        assert float(tf_7d_db.base_reference_value) == pytest.approx(7.2000, rel=1e-5)
        assert tf_7d_db.up_probability is not None

        # Public result redacts all 6 term_forecasts under default CN REGION_RESTRICTED!
        assert result.published_decision is not None
        assert result.published_decision.actionability == "REGION_RESTRICTED"
        assert len(result.term_forecasts) == 6
        for pub_tf in result.term_forecasts:
            assert pub_tf.disclosure_tier == "REGION_RESTRICTED"
            assert pub_tf.up_probability is None
            assert pub_tf.flat_probability is None
            assert pub_tf.down_probability is None
            assert pub_tf.gross_up_probability is None
            assert pub_tf.return_quantiles == {}
            assert pub_tf.price_quantiles == {}
            assert pub_tf.auxiliary_projections == []

        # Reference series normalizes reciprocal 1/7.2000 quotes back to 7.2000 CNY_PER_USD!
        series = await orchestrator.get_prediction_reference_series(
            user_id=str(user.id),
            prediction_id=result.prediction_id,
        )
        assert series is not None
        assert series.price_convention == "CNY_PER_USD"
        assert series.points[-1].value == pytest.approx(7.2000, rel=1e-5)
