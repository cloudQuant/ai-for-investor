"""IT209-25 E3-ADVERSARIAL + E5-SHADOW: UTC 00:10 shadow schedule lease fencing, delayed close & 3-counter telemetry."""

from __future__ import annotations

import hashlib
import math
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.db.database import Base, async_session_maker
from app.models.asset_forecast import AssetTermForecast, AssetTermMetricProjection
from app.models.asset_research import (
    AssetDataSourceRegistry,
    AssetSignalOutcome,
    AssetSignalPrediction,
    AssetSignalRun,
    AssetSignalSchedule,
    AssetSourceSnapshot,
)
from app.schemas.asset_research import (
    ApprovedScheduleManifestCreateRequest,
    ApprovedScheduleManifestEntry,
    AssetSignalScheduleCreateRequest,
    CryptoProductIdentityDetails,
    InstrumentIdentity,
    RawAssetSnapshot,
)
from app.services.asset_research import orchestrator as orchestrator_module
from app.services.asset_research.compliance import AssetResearchCompliancePolicy
from app.services.asset_research.orchestrator import AssetResearchOrchestrator
from app.services.asset_research.schedule_runner import DELAYED_CLOSE_ERROR_CODE, as_utc
from app.services.asset_research.scheduler import AssetResearchScheduleRunner

SHADOW_SOURCE_ID = "it209-25-utc-shadow-source"
SIGNED_POLICY = AssetResearchCompliancePolicy(
    operator_jurisdiction="CN",
    directional_fx_crypto_enabled=False,
    restricted_distribution_view_approved=True,
)


class _MutableClock:
    def __init__(self, initial: datetime) -> None:
        self.now = initial.astimezone(UTC)

    def __call__(self) -> datetime:
        return self.now

    def set(self, ts: datetime) -> None:
        self.now = ts.astimezone(UTC)

    def advance(self, **kwargs: float) -> datetime:
        self.now = self.now + timedelta(**kwargs)
        return self.now


def _crypto_identity(symbol: str = "BTCUSDT") -> InstrumentIdentity:
    base = symbol.replace("USDT", "")
    return InstrumentIdentity(
        asset_type="crypto",
        identity_level="PRODUCT",
        canonical_id=f"crypto:BINANCE:{symbol}:SPOT:USDT",
        display_symbol=symbol,
        name=f"{base} Spot USDT",
        venue="BINANCE",
        currency="USDT",
        timezone="UTC",
        identifier_type="VENUE_SYMBOL",
        identifier_value=symbol,
        product_type="SPOT",
        metadata_version="it209-25-v1",
        details=CryptoProductIdentityDetails(
            base_asset_id=base,
            quote_asset_id="USDT",
            settlement_asset_id="USDT",
            market_type="SPOT",
            linear_or_inverse="NOT_APPLICABLE",
        ),
    )


class _WarehouseCryptoAdapter:
    """PIT historical crypto adapter with controllable closing-bar arrival and price ledger."""

    declared_source_ids = (SHADOW_SOURCE_ID,)

    def __init__(
        self,
        *,
        prices_by_utc_close: dict[datetime, float],
        closing_bar_ready: bool = True,
        salt: str = "v1",
        on_collect_hook: Any = None,
    ) -> None:
        self.prices_by_utc_close = {
            ts.astimezone(UTC): val for ts, val in prices_by_utc_close.items()
        }
        self.closing_bar_ready = closing_bar_ready
        self.salt = salt
        self.on_collect_hook = on_collect_hook
        self.requested_cutoffs: list[datetime] = []

    def _price_at(self, ts: datetime) -> float:
        utc_ts = ts.astimezone(UTC)
        if utc_ts in self.prices_by_utc_close:
            return self.prices_by_utc_close[utc_ts]
        day_offset = (utc_ts - datetime(2026, 10, 5, 0, 0, tzinfo=UTC)).total_seconds() / 86400.0
        return round(
            64000.0 * math.exp(0.0004 * day_offset + 0.008 * math.sin(day_offset * 0.35)), 4
        )

    async def collect(
        self, identity: InstrumentIdentity, *, cutoff_at: datetime
    ) -> RawAssetSnapshot:
        req_cutoff = cutoff_at.astimezone(UTC)
        self.requested_cutoffs.append(req_cutoff)
        if self.on_collect_hook is not None:
            await self.on_collect_hook(identity, req_cutoff)

        last_close = req_cutoff - timedelta(hours=1) if not self.closing_bar_ready else req_cutoff
        history_rows = [
            {
                "date": (ts := req_cutoff - timedelta(days=offset)).date().isoformat(),
                "close_at": ts.isoformat(),
                "vintage_available_at": ts.isoformat(),
                "close": (v := self._price_at(ts)),
                "high": round(v * 1.01, 4),
                "low": round(v * 0.99, 4),
            }
            for offset in range(95, 0, -1)
        ]
        close_val = self._price_at(req_cutoff if self.closing_bar_ready else last_close)
        if self.closing_bar_ready:
            history_rows.append(
                {
                    "date": req_cutoff.date().isoformat(),
                    "close_at": req_cutoff.isoformat(),
                    "vintage_available_at": req_cutoff.isoformat(),
                    "close": close_val,
                    "high": round(close_val * 1.01, 4),
                    "low": round(close_val * 0.99, 4),
                }
            )
        digest = hashlib.sha256(
            f"{identity.canonical_id}|{req_cutoff.isoformat()}|{close_val}|{self.salt}".encode()
        ).hexdigest()
        return RawAssetSnapshot(
            identity=identity,
            cutoff_at=req_cutoff,
            retrieved_at=req_cutoff,
            raw_schema_version="it209-25-v1",
            raw_fields={
                "snapshot": {
                    "price": close_val,
                    "bid": round(close_val - 0.5, 4),
                    "ask": round(close_val + 0.5, 4),
                    "session_close_at": last_close.isoformat(),
                    "latest_bar_close_at": last_close.isoformat(),
                    "closing_bar_ready": self.closing_bar_ready,
                },
                "crypto": {
                    "price": close_val,
                    "venue_verified": True,
                    "depth_1pct": 8_000_000.0,
                    "stablecoin_depeg_bps": 2.0,
                    "funding_rate": 0.0001,
                    "cost_snapshot": {
                        "cost_model_version": "it209-25-cost-v1",
                        "cost_source": "RESEARCH_ASSUMPTION",
                        "total_cost_rate": 0.0010,
                    },
                },
            },
            history_rows=history_rows,
            source_manifest={
                "source_id": SHADOW_SOURCE_ID,
                "provider": SHADOW_SOURCE_ID,
                "license_status": "APPROVED",
                "jurisdictions": ["GLOBAL"],
                "capabilities": ["price", "venue"],
                "point_in_time_status": "VERIFIED",
                "closing_bar_ready": self.closing_bar_ready,
            },
            license_tags=["research-v1"],
            content_hash=digest,
        )


async def _seed_public_crypto_shadow_schedule(
    session_maker: async_sessionmaker[AsyncSession],
    *,
    fire_at: datetime,
    symbol: str = "BTCUSDT",
    manifest_suffix: str = "v1",
) -> str:
    async with session_maker() as db:
        if await db.get(AssetDataSourceRegistry, SHADOW_SOURCE_ID) is None:
            db.add(
                AssetDataSourceRegistry(
                    source_id=SHADOW_SOURCE_ID,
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
        service = AssetResearchOrchestrator(
            db,
            data_adapter=_WarehouseCryptoAdapter(prices_by_utc_close={}),
            compliance_policy=SIGNED_POLICY,
        )
        instrument = await service.persist_identity(
            _crypto_identity(symbol), valid_from=datetime(2020, 1, 1, tzinfo=UTC)
        )
        schedule_req = AssetSignalScheduleCreateRequest(
            asset_type="crypto",
            canonical_id=instrument.canonical_id,
            cron_expression="10 0 * * *",
            timezone="UTC",
            cutoff_policy="crypto-utc-daily-v1",
        )
        manifest = await service.create_approved_schedule_manifest(
            actor_id="shadow-ops-admin",
            request=ApprovedScheduleManifestCreateRequest(
                manifest_key=f"crypto-utc-shadow-{symbol.lower()}-{manifest_suffix}",
                manifest_version="it209-25-v1",
                owner_scope="PUBLIC_SHADOW",
                approval_reference="IT209-25-SHADOW-OPS",
                evidence_uri=f"evidence://it209-25/{symbol.lower()}",
                evidence_content_hash="a" * 64,
                entries=[
                    ApprovedScheduleManifestEntry(entry_key=symbol.lower(), schedule=schedule_req)
                ],
            ),
        )
        q = select(AssetSignalSchedule).where(
            AssetSignalSchedule.approved_manifest_id == manifest.id
        )
        schedule = (await db.execute(q)).scalar_one()
        schedule.next_run_at = fire_at
        await db.commit()
        return str(schedule.id)


@pytest_asyncio.fixture
async def wal_session_maker(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'shadow_lease_fencing.sqlite3'}",
        connect_args={"timeout": 30},
        poolclass=NullPool,
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_it209_25_same_day_duplicate_triggers_are_idempotent_and_counted_separately() -> None:
    """DoD #1: Same-day duplicate triggers reuse the single 00:00Z prediction while incrementing trigger_count."""
    fire_at = datetime(2026, 10, 5, 0, 10, tzinfo=UTC)
    nominal_cutoff = datetime(2026, 10, 5, 0, 0, tzinfo=UTC)
    schedule_id = await _seed_public_crypto_shadow_schedule(
        async_session_maker, fire_at=fire_at, manifest_suffix="dup"
    )
    adapter = _WarehouseCryptoAdapter(prices_by_utc_close={nominal_cutoff: 64200.0})
    runner = AssetResearchScheduleRunner(
        session_maker=async_session_maker,
        orchestrator_factory=lambda db: AssetResearchOrchestrator(
            db, data_adapter=adapter, compliance_policy=SIGNED_POLICY
        ),
        clock=_MutableClock(fire_at + timedelta(seconds=5)),
        lease_seconds=120,
        max_concurrency=1,
    )

    assert await runner.run_due() == 1
    adapter.salt = "duplicate-wake-v2"
    async with async_session_maker() as db:
        service = AssetResearchOrchestrator(
            db, data_adapter=adapter, compliance_policy=SIGNED_POLICY
        )
        dup_exact = await service.run_claimed_schedule(
            schedule_id=schedule_id, scheduled_fire_at=fire_at, run_type="SCHEDULED"
        )
        dup_same_day = await service.run_claimed_schedule(
            schedule_id=schedule_id,
            scheduled_fire_at=datetime(2026, 10, 5, 0, 42, tzinfo=UTC),
            run_type="SCHEDULED",
        )
        await db.commit()
        pred_count = await db.scalar(select(func.count()).select_from(AssetSignalPrediction))
        tf_count = await db.scalar(select(func.count()).select_from(AssetTermForecast))
        term_out_count = await db.scalar(
            select(func.count())
            .select_from(AssetSignalOutcome)
            .where(AssetSignalOutcome.outcome_kind == "crypto.term_distribution")
        )
        monitoring = await runner.get_monitoring_snapshot(db, schedule_id=schedule_id)

    assert dup_exact.status == "SUCCEEDED" and dup_same_day.status == "SUCCEEDED"
    assert dup_same_day.prediction_link_role == "REUSED"
    assert dup_same_day.prediction_id == dup_exact.prediction_id
    assert as_utc(dup_same_day.cutoff_at) == nominal_cutoff
    assert dup_same_day.schedule_config_json["business_date_utc"] == "2026-10-05"
    assert dup_same_day.schedule_config_json["nominal_cutoff_at"] == nominal_cutoff.isoformat()
    assert (pred_count, tf_count, term_out_count) == (1, 6, 6)
    assert (
        monitoring.trigger_count,
        monitoring.predictions_emitted_count,
        monitoring.duplicate_reused_triggers_count,
        monitoring.outcomes_matured_count,
    ) == (3, 1, 2, 0)


@pytest.mark.asyncio
async def test_it209_25_delayed_yesterday_close_retries_across_day_locked_to_0000z_and_exact_maturity() -> (
    None
):
    """DoD #2 & #4: Delayed 00:00Z bar retries into next day without drifting cutoff, and maturity catch-up hits exact maturity closes."""
    fire_at = datetime(2026, 10, 5, 0, 10, tzinfo=UTC)
    nominal_cutoff = datetime(2026, 10, 5, 0, 0, tzinfo=UTC)
    next_day_cutoff = datetime(2026, 10, 6, 0, 0, tzinfo=UTC)
    day7_cutoff = datetime(2026, 10, 12, 0, 0, tzinfo=UTC)
    catchup_wall_clock = datetime(2026, 10, 15, 8, 30, tzinfo=UTC)

    price_ledger = {
        nominal_cutoff - timedelta(hours=1): 63900.0,
        nominal_cutoff: 64200.0,
        next_day_cutoff: 65484.0,  # +2.00% (1d maturity + D+1 lookahead trap for delayed retry!)
        day7_cutoff: 68052.0,  # +6.00% (7d maturity)
        datetime(2026, 10, 15, 0, 0, tzinfo=UTC): 51000.0,  # -20.5% Day-10 catch-up trap!
        catchup_wall_clock: 50500.0,
    }
    schedule_id = await _seed_public_crypto_shadow_schedule(
        async_session_maker, fire_at=fire_at, manifest_suffix="delayed"
    )
    adapter = _WarehouseCryptoAdapter(prices_by_utc_close=price_ledger, closing_bar_ready=False)
    clock = _MutableClock(fire_at + timedelta(seconds=10))
    runner = AssetResearchScheduleRunner(
        session_maker=async_session_maker,
        orchestrator_factory=lambda db: AssetResearchOrchestrator(
            db, data_adapter=adapter, compliance_policy=SIGNED_POLICY
        ),
        clock=clock,
        lease_seconds=120,
        max_retries=6,
        retry_base_seconds=7200,
        retry_max_seconds=43200,
        max_concurrency=1,
    )

    assert await runner.run_due() == 1
    async with async_session_maker() as db:
        sched = await db.get(AssetSignalSchedule, schedule_id)
        assert sched is not None and sched.last_error_code == DELAYED_CLOSE_ERROR_CODE
        assert sched.retry_attempt == 1 and sched.retry_cutoff_at is not None
        assert as_utc(sched.retry_cutoff_at) == nominal_cutoff
        assert await db.scalar(select(func.count()).select_from(AssetSignalPrediction)) == 0

    clock.set(datetime(2026, 10, 5, 3, 30, tzinfo=UTC))
    assert await runner.run_due() == 1
    async with async_session_maker() as db:
        sched = await db.get(AssetSignalSchedule, schedule_id)
        assert sched is not None and sched.retry_attempt == 2
        assert sched.retry_cutoff_at is not None and as_utc(sched.retry_cutoff_at) == nominal_cutoff

    adapter.closing_bar_ready = True
    clock.set(datetime(2026, 10, 6, 1, 25, tzinfo=UTC))
    assert await runner.run_due() == 1
    assert adapter.requested_cutoffs == [nominal_cutoff, nominal_cutoff, nominal_cutoff]

    async with async_session_maker() as db:
        sched = await db.get(AssetSignalSchedule, schedule_id)
        run_q = (
            select(AssetSignalRun)
            .where(AssetSignalRun.schedule_id == schedule_id)
            .order_by(AssetSignalRun.attempt_number)
        )
        runs = list((await db.execute(run_q)).scalars())
        assert [r.status for r in runs] == ["FAILED", "FAILED", "SUCCEEDED"]
        assert all(as_utc(r.cutoff_at) == nominal_cutoff for r in runs)
        pred_id = runs[-1].prediction_id
        assert pred_id is not None
        pred = await db.get(AssetSignalPrediction, pred_id)
        assert pred is not None and as_utc(pred.as_of_at) == nominal_cutoff
        tf_q = select(AssetTermForecast).where(AssetTermForecast.prediction_id == pred_id)
        tfs = list((await db.execute(tf_q)).scalars())
        assert len(tfs) == 6
        assert all(float(tf.base_reference_value) == pytest.approx(64200.0) for tf in tfs)
        assert sched is not None and sched.retry_of_run_id is None and sched.next_run_at is not None
        assert as_utc(sched.next_run_at) == datetime(2026, 10, 6, 0, 10, tzinfo=UTC)

        snap_pre = await runner.get_monitoring_snapshot(db, schedule_id=schedule_id)
        assert (
            snap_pre.trigger_count,
            snap_pre.predictions_emitted_count,
            snap_pre.outcomes_matured_count,
        ) == (3, 1, 0)

        service = AssetResearchOrchestrator(
            db, data_adapter=adapter, compliance_policy=SIGNED_POLICY
        )
        eval_errors: dict[str, str] = {}
        assert (
            await service.evaluate_due_outcomes(
                cutoff_at=catchup_wall_clock, prediction_ids=[pred_id], errors=eval_errors
            )
            >= 2
        )
        assert eval_errors == {}
        assert (
            await service.evaluate_due_outcomes(
                cutoff_at=catchup_wall_clock, prediction_ids=[pred_id], errors=eval_errors
            )
            == 0
        )
        await db.commit()

        out_q = select(AssetSignalOutcome).where(
            AssetSignalOutcome.prediction_id == pred_id,
            AssetSignalOutcome.outcome_kind == "crypto.term_distribution",
        )
        term_outcomes = {out.horizon_code: out for out in (await db.execute(out_q)).scalars()}
        assert term_outcomes["1d"].status == "SCORED" and term_outcomes["7d"].status == "SCORED"
        for unmatured in ("30d", "90d", "180d", "365d"):
            assert term_outcomes[unmatured].status == "PENDING"
        assert float(term_outcomes["1d"].gross_return) == pytest.approx(0.02, abs=1e-6)
        assert term_outcomes["1d"].metrics_json["exit_observed_at"] == next_day_cutoff.isoformat()
        assert float(term_outcomes["7d"].gross_return) == pytest.approx(0.06, abs=1e-6)
        assert term_outcomes["7d"].metrics_json["exit_observed_at"] == day7_cutoff.isoformat()

        snap_post = await runner.get_monitoring_snapshot(db, schedule_id=schedule_id)
        assert (
            snap_post.trigger_count,
            snap_post.predictions_emitted_count,
            snap_post.outcomes_matured_count,
        ) == (3, 1, 2)
        assert snap_post.term_outcomes_pending_count == 4
        assert {"180d", "365d"} <= set(snap_post.pending_wall_clock_horizons)


@pytest.mark.asyncio
async def test_it209_25_expired_lease_stale_worker_is_atomically_fenced_with_zero_partial_rows(
    wal_session_maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DoD #3: Stale worker returning after takeover OR mid-flush lease expiry commits 0 rows."""
    session_maker = wal_session_maker
    fire_at = datetime(2026, 10, 5, 0, 10, tzinfo=UTC)
    nominal_cutoff = datetime(2026, 10, 5, 0, 0, tzinfo=UTC)
    btc_schedule_id = await _seed_public_crypto_shadow_schedule(
        session_maker, fire_at=fire_at, symbol="BTCUSDT", manifest_suffix="fence-a"
    )
    shared_clock = _MutableClock(fire_at + timedelta(seconds=1))
    worker_b = AssetResearchScheduleRunner(
        session_maker=session_maker,
        orchestrator_factory=lambda db: AssetResearchOrchestrator(
            db,
            data_adapter=_WarehouseCryptoAdapter(
                prices_by_utc_close={nominal_cutoff: 64200.0}, salt="worker-b"
            ),
            compliance_policy=SIGNED_POLICY,
        ),
        clock=shared_clock,
        lease_seconds=10,
        max_concurrency=1,
    )

    async def _stale_interleave(_ident: InstrumentIdentity, _cutoff: datetime) -> None:
        shared_clock.advance(seconds=12)
        assert await worker_b.run_due() == 1
        shared_clock.advance(seconds=2)

    worker_a = AssetResearchScheduleRunner(
        session_maker=session_maker,
        orchestrator_factory=lambda db: AssetResearchOrchestrator(
            db,
            data_adapter=_WarehouseCryptoAdapter(
                prices_by_utc_close={nominal_cutoff: 99999.0},
                salt="worker-a-stale",
                on_collect_hook=_stale_interleave,
            ),
            compliance_policy=SIGNED_POLICY,
        ),
        clock=shared_clock,
        lease_seconds=10,
        max_concurrency=1,
    )
    claims_a = await worker_a.claim_due()
    assert len(claims_a) == 1
    await worker_a.execute_claimed_lease(claims_a[0], claim_time=fire_at + timedelta(seconds=1))
    assert worker_a.lease_fenced_count == 1

    async with session_maker() as db:
        btc_q = select(AssetSignalPrediction).where(
            AssetSignalPrediction.canonical_id == "crypto:BINANCE:BTCUSDT:SPOT:USDT"
        )
        btc_preds = list((await db.execute(btc_q)).scalars())
        assert len(btc_preds) == 1
        tf_q = select(AssetTermForecast).where(AssetTermForecast.prediction_id == btc_preds[0].id)
        btc_tfs = list((await db.execute(tf_q)).scalars())
        assert len(btc_tfs) == 6
        assert all(Decimal(str(tf.base_reference_value)) == Decimal("64200") for tf in btc_tfs)
        run_q = select(AssetSignalRun).where(AssetSignalRun.schedule_id == btc_schedule_id)
        btc_runs = list((await db.execute(run_q)).scalars())
        assert len(btc_runs) == 1 and btc_runs[0].status == "SUCCEEDED"

    eth_schedule_id = await _seed_public_crypto_shadow_schedule(
        session_maker, fire_at=fire_at, symbol="ETHUSDT", manifest_suffix="fence-b"
    )
    eth_clock = _MutableClock(fire_at + timedelta(seconds=2))
    real_persist = orchestrator_module.persist_prediction_term_forecasts

    async def _slow_partial_horizon_persist(db: AsyncSession, **kwargs: Any) -> Any:
        records = await real_persist(db, **kwargs)
        eth_clock.advance(seconds=15)
        return records

    monkeypatch.setattr(
        orchestrator_module, "persist_prediction_term_forecasts", _slow_partial_horizon_persist
    )
    worker_c = AssetResearchScheduleRunner(
        session_maker=session_maker,
        orchestrator_factory=lambda db: AssetResearchOrchestrator(
            db,
            data_adapter=_WarehouseCryptoAdapter(prices_by_utc_close={nominal_cutoff: 3420.0}),
            compliance_policy=SIGNED_POLICY,
        ),
        clock=eth_clock,
        lease_seconds=10,
        max_concurrency=1,
    )
    assert await worker_c.run_due() == 1 and worker_c.lease_fenced_count == 1

    async with session_maker() as db:
        eth_cid = "crypto:BINANCE:ETHUSDT:SPOT:USDT"
        eth_pred_count = await db.scalar(
            select(func.count())
            .select_from(AssetSignalPrediction)
            .where(AssetSignalPrediction.canonical_id == eth_cid)
        )
        eth_snap_count = await db.scalar(
            select(func.count())
            .select_from(AssetSourceSnapshot)
            .where(AssetSourceSnapshot.canonical_id == eth_cid)
        )
        eth_run_count = await db.scalar(
            select(func.count())
            .select_from(AssetSignalRun)
            .where(AssetSignalRun.schedule_id == eth_schedule_id)
        )
        total_tf_count = await db.scalar(select(func.count()).select_from(AssetTermForecast))
        total_aux_count = await db.scalar(
            select(func.count()).select_from(AssetTermMetricProjection)
        )
        mon = await worker_c.get_monitoring_snapshot(db, schedule_id=eth_schedule_id)

    assert (eth_pred_count, eth_snap_count, eth_run_count) == (0, 0, 0)
    assert (total_tf_count, total_aux_count) == (6, 12)
    assert (mon.trigger_count, mon.lease_fenced_rejections_count) == (1, 1)
    assert (mon.predictions_emitted_count, mon.outcomes_matured_count) == (0, 0)
