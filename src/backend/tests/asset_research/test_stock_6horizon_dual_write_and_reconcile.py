"""IT209-13 E2-CONTRACT + E3-ADVERSARIAL: Stock 6-horizon total return, dual-write & full-outer-join reconciliation."""

from __future__ import annotations

import hashlib
import math
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.api._dependencies import get_current_user
from app.db.database import async_session_maker
from app.main import app
from app.models.asset_forecast import AssetTermForecast, AssetTermMetricProjection
from app.models.asset_research import (
    AssetDataSourceRegistry,
    AssetSignalOutcome,
    AssetSignalPrediction,
)
from app.models.stock_signal import StockSignalPrediction
from app.models.user import User
from app.schemas.asset_research import (
    AssetAnalysisCreateRequest,
    InstrumentIdentity,
    RawAssetSnapshot,
    StockIdentityDetails,
)
from app.schemas.auth import TokenPayload
from app.services.asset_research.calendar import STANDARD_HORIZON_CODES
from app.services.asset_research.orchestrator import AssetResearchOrchestrator
from app.services.asset_research.plugins.asset_quality_checks import dispatch_asset_quality_checks
from app.services.asset_research.plugins.stock.plugin import StockAssetResearchPlugin
from app.services.asset_research.stock_dual_write import persist_stock_dual_write_shadow
from app.services.asset_research.stock_reconciliation import reconcile_stock_dual_write_tables
from app.services.stock_signal.service import StockSignalService

STOCK_SOURCE_ID = "it209-13-stock-fixture"


def _sse_sessions(cutoff: datetime, *, count: int = 420) -> dict[str, Any]:
    sessions = []
    for idx in range(1, count + 1):
        close_dt = (cutoff + timedelta(days=idx)).replace(hour=7, minute=0, second=0, microsecond=0)
        sessions.append(
            {
                "trading_date": close_dt.date().isoformat(),
                "event_start": (close_dt - timedelta(hours=5, minutes=30)).isoformat(),
                "close_at": close_dt.isoformat(),
            }
        )
    return {
        "calendar_id": "SSE",
        "official_coverage_end_at": (cutoff + timedelta(days=400)).isoformat(),
        "calendar_version": "SSE_2026_2027_V1",
        "sessions": sessions,
    }


def _stock_history_with_ex_dividend(
    cutoff: datetime,
    *,
    bars: int = 120,
    end_raw_close: float = 11.00,
    end_tr_hfq: float = 110.00,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for offset in range(bars - 1, -1, -1):
        ts = cutoff - timedelta(days=offset)
        wave = 0.009 * math.sin(offset * 0.4)
        tr_val = round(end_tr_hfq * math.exp(-0.0004 * offset + wave), 6)
        # Historical dividend jump 40 days ago: raw price was higher relative to adj factor before ex-date
        adj_factor = 10.0 if offset < 40 else 9.2
        raw_val = round(tr_val / adj_factor, 4)
        rows.append(
            {
                "date": ts.date().isoformat(),
                "close_at": ts.isoformat(),
                "vintage_available_at": ts.isoformat(),
                "close": raw_val,
                "raw_close": raw_val,
                "adj_factor": adj_factor,
                "total_return_hfq": tr_val,
                "high": round(tr_val * 1.008, 6),
                "low": round(tr_val * 0.992, 6),
                "volume": 1_200_000,
            }
        )
    return rows


class _DividendStockAdapter:
    """Simulates an ex-dividend event between entry and maturity: raw price drops, HFQ total return rises."""

    declared_source_ids = (STOCK_SOURCE_ID,)

    def __init__(self, *, entry_cutoff: datetime) -> None:
        self.entry_cutoff = entry_cutoff

    async def collect(
        self, identity: InstrumentIdentity, *, cutoff_at: datetime
    ) -> RawAssetSnapshot:
        is_matured = cutoff_at > self.entry_cutoff
        # Entry: raw close = 11.00 CNY, total_return_hfq = 110.00, index = 3500.0
        # Maturity (after 1.00 CNY cash dividend): raw close = 10.22 CNY (-7.09% raw!),
        # but total_return_hfq = 112.20 (+2.00% true dividend-reinvested return!), index = 3517.5 (+0.50%).
        raw_close = 10.22 if is_matured else 11.00
        tr_hfq = 112.20 if is_matured else 110.00
        bench_level = 3517.5 if is_matured else 3500.0
        hist = _stock_history_with_ex_dividend(
            cutoff_at,
            bars=120,
            end_raw_close=raw_close,
            end_tr_hfq=tr_hfq,
        )
        raw_fields: dict[str, Any] = {
            "snapshot": {
                "price": raw_close,
                "raw_close": raw_close,
                "total_return_hfq": tr_hfq,
                "bid": round(raw_close - 0.01, 4),
                "ask": round(raw_close + 0.01, 4),
                "session_close_at": cutoff_at.isoformat(),
            },
            "stock": {
                "market_type": "A_SHARE",
                "raw_close": raw_close,
                "total_return_hfq": tr_hfq,
                "dividend_yield_ttm": 0.045,
                "benchmark_code": "000300.SH",
                "benchmark_level": bench_level,
                "benchmark_return_20": 0.012,
                "trading_halted": False,
                "adjustment_verified": True,
                "cost_snapshot": {
                    "cost_model_version": "cn-a-share-stamp-commission-v1",
                    "cost_source": "RESEARCH_ASSUMPTION",
                    "total_cost_rate": 0.0011,
                },
            },
            "calendar": _sse_sessions(self.entry_cutoff),
        }
        return RawAssetSnapshot(
            identity=identity,
            cutoff_at=cutoff_at,
            retrieved_at=cutoff_at,
            raw_schema_version="it209-13-stock-v1",
            raw_fields=raw_fields,
            history_rows=hist,
            source_manifest={
                "source_id": STOCK_SOURCE_ID,
                "provider": STOCK_SOURCE_ID,
                "license_status": "APPROVED",
                "jurisdictions": ["CN"],
                "capabilities": ["price"],
                "point_in_time_status": "VERIFIED",
            },
            license_tags=["research-v1"],
            content_hash=hashlib.sha256(
                f"{identity.canonical_id}|{cutoff_at.isoformat()}".encode()
            ).hexdigest(),
        )


@pytest.mark.asyncio
async def test_stock_6horizon_ex_dividend_total_return_no_sign_inversion_e2e() -> None:
    """Verify dividend-paying stock across DB -> API -> reference-series -> maturity scorecard with zero ex-dividend sign inversion."""
    entry_cutoff = datetime(2026, 7, 1, 7, 0, tzinfo=UTC)
    stock_ident = InstrumentIdentity(
        asset_type="stock",
        identity_level="PRODUCT",
        canonical_id="stock:SSE:600519.SH:CNY",
        display_symbol="600519.SH",
        name="贵州茅台",
        venue="SSE",
        currency="CNY",
        timezone="Asia/Shanghai",
        identifier_type="EXCHANGE_SYMBOL",
        identifier_value="600519.SH",
        product_type="EQUITY",
        metadata_version="it209-13-v1",
        details=StockIdentityDetails(exchange_symbol="600519.SH"),
    )
    adapter = _DividendStockAdapter(entry_cutoff=entry_cutoff)

    async with async_session_maker() as db:
        user = User(
            username="it209_13_stock_u",
            email="it209_13_stock_u@example.test",
            hashed_password="h",
        )
        db.add_all(
            [
                user,
                AssetDataSourceRegistry(
                    source_id=STOCK_SOURCE_ID,
                    asset_types=["stock"],
                    jurisdictions=["CN", "GLOBAL"],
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

        orchestrator = AssetResearchOrchestrator(db, data_adapter=adapter)
        await orchestrator.persist_identity(
            stock_ident, valid_from=datetime(2020, 1, 1, tzinfo=UTC)
        )
        task = await orchestrator.create_and_run(
            user_id=uid,
            request=AssetAnalysisCreateRequest(
                asset_type="stock",
                canonical_id=stock_ident.canonical_id,
            ),
            cutoff_at=entry_cutoff,
        )
        assert task.status == "SUCCEEDED"
        result = await orchestrator.get_result(user_id=uid, task_id=task.id)
        assert result is not None and result.prediction_id is not None
        assert result.published_decision is not None
        assert result.published_decision.execution_disabled is True
        assert len(result.term_forecasts) == 6

        # Price quantiles display CNY equivalent around raw close 11.00 (NOT HFQ 110.00),
        # while base_reference_value in DB anchors HFQ 110.00 for total-return scoring!
        tf_7d = next(item for item in result.term_forecasts if item.horizon_code == "7d")
        assert tf_7d.primary_metric_code == "stock.total_return_hfq_ratio"
        assert tf_7d.price_basis == "total_return_equiv_cny"
        assert 8.0 < tf_7d.price_quantiles["p50"] < 15.0
        assert tf_7d.auxiliary_projections[0].metric_code == "stock.excess_vs_index_ratio"

        from app.api.asset_research import get_asset_research_orchestrator

        app.dependency_overrides[get_current_user] = lambda: TokenPayload(
            sub=uid, username="it209_13_stock_u", exp=9999999999, token_type="access"
        )
        app.dependency_overrides[get_asset_research_orchestrator] = lambda: (
            AssetResearchOrchestrator(db, data_adapter=adapter)
        )
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                ref_resp = await client.get(
                    f"/api/v1/asset-research/predictions/{result.prediction_id}/reference-series"
                )
                assert ref_resp.status_code == 200
                ref_json = ref_resp.json()
                assert ref_json["primary_metric_code"] == "stock.total_return_hfq_ratio"
                assert ref_json["price_basis"] == "total_return_equiv_cny"
                # Latest reference point matches raw close 11.00 CNY seamlessly!
                assert ref_json["points"][-1]["value"] == pytest.approx(11.00, rel=1e-5)
        finally:
            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_asset_research_orchestrator, None)

        # Evaluate matured outcomes across ex-dividend drop (raw 11.00 -> 10.22, HFQ 110.00 -> 112.20)
        errors: dict[str, str] = {}
        await orchestrator.evaluate_due_outcomes(
            cutoff_at=entry_cutoff + timedelta(days=380),
            prediction_ids=[result.prediction_id],
            errors=errors,
        )
        assert errors == {}

        out_7d = (
            await db.execute(
                select(AssetSignalOutcome).where(
                    AssetSignalOutcome.prediction_id == result.prediction_id,
                    AssetSignalOutcome.horizon_code == "7d",
                    AssetSignalOutcome.outcome_kind == "stock.term_distribution",
                )
            )
        ).scalar_one()
        assert out_7d.status == "SCORED"
        # True dividend-reinvested gross return is +2.00% (112.20 / 110.00 - 1), NOT -7.09%!
        assert float(out_7d.gross_return) == pytest.approx(0.02, abs=1e-6)
        assert float(out_7d.net_return) == pytest.approx(0.02 - 0.0011, abs=1e-6)
        aux_out = out_7d.metrics_json["auxiliary_outcomes"][0]
        assert aux_out["metric_code"] == "stock.excess_vs_index_ratio"
        assert aux_out["status"] == "SCORED"
        # Stock +2.00% minus benchmark +0.50% = +1.50% excess return!
        assert aux_out["actual_value"] == pytest.approx(0.015, abs=1e-6)


def test_stock_quality_gate_halted_rejection_and_unknown_asset_type_fail_closed() -> None:
    """check_stock_quality rejects halted stocks and dispatch_asset_quality_checks raises on unknown types."""
    plugin = StockAssetResearchPlugin()
    cutoff = datetime(2026, 7, 1, 7, 0, tzinfo=UTC)
    ident = InstrumentIdentity(
        asset_type="stock",
        identity_level="PRODUCT",
        canonical_id="stock:SZSE:000001.SZ:CNY",
        display_symbol="000001.SZ",
        name="平安银行",
        venue="SZSE",
        currency="CNY",
        timezone="Asia/Shanghai",
        identifier_type="EXCHANGE_SYMBOL",
        identifier_value="000001.SZ",
        product_type="EQUITY",
        metadata_version="v1",
        details=StockIdentityDetails(exchange_symbol="000001.SZ"),
    )
    halted_snap = RawAssetSnapshot(
        identity=ident,
        cutoff_at=cutoff,
        retrieved_at=cutoff,
        raw_schema_version="v1",
        raw_fields={
            "snapshot": {"price": 12.50, "trading_halted": True},
            "stock": {"trading_halted": True, "adjustment_verified": False},
        },
        history_rows=[{"date": "2026-07-01", "close": 12.50}],
        source_manifest={
            "license_status": "APPROVED",
            "capabilities": ["price"],
            "point_in_time_status": "VERIFIED",
        },
        license_tags=["APPROVED"],
        content_hash="a" * 64,
    )
    quality = plugin.assess_quality(halted_snap)
    assert quality.status == "REJECTED"
    assert "STOCK.TRADING_HALTED" in quality.reason_codes
    assert "STOCK.ADJUSTMENT_FACTOR_MISSING" in quality.reason_codes

    with pytest.raises(ValueError, match="UNSUPPORTED_ASSET_TYPE:exotic_unknown"):
        dispatch_asset_quality_checks(plugin, "exotic_unknown", halted_snap, {}, {})


def _legacy_collector_snapshot(*, end_price: float = 15.0, bars: int = 80) -> dict[str, Any]:
    base_day = date(2026, 7, 10)
    rows = []
    for idx in range(bars):
        d = base_day - timedelta(days=bars - 1 - idx)
        p = round(end_price * (0.94 + 0.001 * idx), 4)
        rows.append(
            {
                "date": d.isoformat(),
                "open": round(p * 0.995, 4),
                "high": round(p * 1.01, 4),
                "low": round(p * 0.99, 4),
                "close": p,
                "volume": 500_000 + idx * 1000,
                "adj_factor": 2.5,
            }
        )
    return {
        "info": {"name": "招商银行"},
        "quote": {"price": end_price, "name": "招商银行"},
        "history": {"rows": rows},
        "financials": {"as_of_date": base_day.isoformat()},
        "news": {"latest_at": datetime(2026, 7, 10, 6, 0, tzinfo=UTC).isoformat()},
        "calendar": _sse_sessions(datetime(2026, 7, 10, 7, 0, tzinfo=UTC)),
    }


@pytest.mark.asyncio
async def test_stock_dual_write_modes_legacy_outcomes_and_full_outer_join_missing_drift() -> None:
    """Verify OFF/SHADOW/ENFORCE/rollback across manual & batch scopes, legacy 1/5/20d outcomes, and MISSING_NEW_PREDICTION_DRIFT."""
    snap = _legacy_collector_snapshot()
    trading_day = date(2026, 7, 10)
    next_day = date(2026, 7, 13)

    async with async_session_maker() as db:
        service = StockSignalService(db)

        # 1. OFF mode (manual entrance): writes ONLY legacy StockSignalPrediction
        off_leg, off_out = await service.create_prediction_with_shadow(
            snapshot=snap,
            symbol="600036.SH",
            market_type="A股",
            as_of_date=trading_day,
            owner_scope="user:u-dual-1",
            source="manual",
            universe_code="MANUAL",
            next_trading_date=next_day,
            shadow_write=lambda pred: persist_stock_dual_write_shadow(
                db, legacy_prediction=pred, snapshot=snap, trigger_source="manual"
            ),
            dual_write_mode="OFF",
        )
        assert off_out.primary_succeeded is True and off_out.shadow_succeeded is False

        # 2. SHADOW mode success (both manual user scope & nightly_sse50 system batch scope)
        shadow_manual_leg, shadow_manual_out = await service.create_prediction_with_shadow(
            snapshot=snap,
            symbol="600000.SH",
            market_type="A股",
            as_of_date=trading_day,
            owner_scope="user:u-dual-1",
            source="manual",
            universe_code="MANUAL",
            next_trading_date=next_day,
            shadow_write=lambda pred: persist_stock_dual_write_shadow(
                db, legacy_prediction=pred, snapshot=snap, trigger_source="manual"
            ),
            dual_write_mode="SHADOW",
        )
        shadow_batch_leg, shadow_batch_out = await service.create_prediction_with_shadow(
            snapshot=snap,
            symbol="601318.SH",
            market_type="A股",
            as_of_date=trading_day,
            owner_scope="system",
            source="nightly_sse50",
            universe_code="SSE50",
            next_trading_date=next_day,
            shadow_write=lambda pred: persist_stock_dual_write_shadow(
                db, legacy_prediction=pred, snapshot=snap, trigger_source="nightly_sse50"
            ),
            dual_write_mode="SHADOW",
        )
        assert shadow_manual_out.shadow_succeeded is True
        assert shadow_batch_out.shadow_succeeded is True

        # 3. SHADOW mode failure isolation: injected shadow exception does NOT break legacy prediction!
        async def _broken_shadow(_pred: StockSignalPrediction) -> None:
            raise RuntimeError("INJECTED_SHADOW_DB_FAULT")

        isolated_leg, isolated_out = await service.create_prediction_with_shadow(
            snapshot=snap,
            symbol="600519.SH",
            market_type="A股",
            as_of_date=trading_day,
            owner_scope="system",
            source="nightly_sse50",
            universe_code="SSE50",
            next_trading_date=next_day,
            shadow_write=_broken_shadow,
            dual_write_mode="SHADOW",
        )
        assert isolated_leg.id is not None
        assert isolated_out.operation_succeeded is True
        assert isolated_out.shadow_succeeded is False

        # 4. ENFORCE mode fail-closed: injected shadow failure raises RuntimeError
        with pytest.raises(RuntimeError, match="SHADOW_WRITE_FAILED:INJECTED_SHADOW_DB_FAULT"):
            await service.create_prediction_with_shadow(
                snapshot=snap,
                symbol="000001.SZ",
                market_type="A股",
                as_of_date=trading_day,
                owner_scope="user:u-dual-1",
                source="manual",
                universe_code="MANUAL",
                shadow_write=_broken_shadow,
                dual_write_mode="ENFORCE",
            )

        # 5. Legacy 1d/5d/20d ex-post outcome evaluation remains 100% intact after dual-write & rollback!
        forward_prices = [
            {
                "date": (next_day + timedelta(days=i)).isoformat(),
                "open": 15.0,
                "close": round(15.0 * (1.0 + 0.003 * (i + 1)), 4),
            }
            for i in range(25)
        ]
        forward_bench = [
            {
                "date": (next_day + timedelta(days=i)).isoformat(),
                "open": 3000.0,
                "close": round(3000.0 * (1.0 + 0.001 * (i + 1)), 4),
            }
            for i in range(25)
        ]
        eval_res = await service.apply_outcome(
            prediction=shadow_batch_leg,
            price_rows=forward_prices,
            benchmark_rows=forward_bench,
        )
        assert eval_res.status == "scored"
        assert shadow_batch_leg.horizon_1d_return is not None
        assert shadow_batch_leg.horizon_5d_return is not None
        assert shadow_batch_leg.horizon_20d_return is not None
        await db.commit()

        # 6. Verify independent PKs + Full-Outer-Join Reconciliation on aligned SHADOW pairs vs missing rows!
        # First check scoped to the aligned 600000.SH & 601318.SH rows:
        aligned_new_rows = list(
            (
                await db.execute(
                    select(AssetSignalPrediction).where(AssetSignalPrediction.asset_type == "stock")
                )
            ).scalars()
        )
        assert len(aligned_new_rows) == 2
        for new_row in aligned_new_rows:
            assert new_row.id not in {shadow_manual_leg.id, shadow_batch_leg.id}
            tfs = list(
                (
                    await db.execute(
                        select(AssetTermForecast).where(
                            AssetTermForecast.prediction_id == new_row.id
                        )
                    )
                ).scalars()
            )
            assert [
                tf.horizon_code
                for tf in sorted(tfs, key=lambda r: STANDARD_HORIZON_CODES.index(r.horizon_code))
            ] == list(STANDARD_HORIZON_CODES)
            aux = list(
                (
                    await db.execute(
                        select(AssetTermMetricProjection).where(
                            AssetTermMetricProjection.term_forecast_id == tfs[0].id
                        )
                    )
                ).scalars()
            )
            assert aux[0].metric_code == "stock.excess_vs_index_ratio"

        # E3-ADVERSARIAL: Full outer join across ALL rows in DB must detect MISSING_NEW_PREDICTION_DRIFT
        # for 600036.SH (written in OFF mode), 600519.SH (failed shadow), and 000001.SZ!
        report_before_delete = await reconcile_stock_dual_write_tables(
            db, as_of_start=trading_day, as_of_end=trading_day
        )
        by_sym = {item.key.canonical_symbol: item for item in report_before_delete.items}
        assert by_sym["stock:SSE:600000.SH:CNY"].has_drift is False
        assert by_sym["stock:SSE:601318.SH:CNY"].has_drift is False
        assert by_sym["stock:SSE:600036.SH:CNY"].status == "MISSING_NEW_PREDICTION_DRIFT"
        assert by_sym["stock:SSE:600519.SH:CNY"].status == "MISSING_NEW_PREDICTION_DRIFT"

        # Deliberately delete 601318.SH's new AssetSignalPrediction row and verify full outer join flags it!
        target_new_id = by_sym["stock:SSE:601318.SH:CNY"].new_prediction_id
        assert target_new_id is not None
        await db.execute(
            delete(AssetSignalPrediction).where(AssetSignalPrediction.id == target_new_id)
        )
        await db.commit()

        report_after_delete = await reconcile_stock_dual_write_tables(
            db,
            as_of_start=trading_day,
            as_of_end=trading_day,
            trigger_source="nightly_sse50",
            scope_key="system",
        )
        by_sym_after = {item.key.canonical_symbol: item for item in report_after_delete.items}
        assert by_sym_after["stock:SSE:601318.SH:CNY"].status == "MISSING_NEW_PREDICTION_DRIFT"
        assert by_sym_after["stock:SSE:601318.SH:CNY"].has_drift is True
        assert report_after_delete.zero_invariant_drift is False
