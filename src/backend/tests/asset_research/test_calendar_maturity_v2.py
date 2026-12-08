"""IT209-07: Venue calendar close-time proof, official coverage end, night attribution, and surprise closures."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from app.db.database import async_session_maker
from app.models.asset_research import AssetDataSourceRegistry
from app.models.market_data_platform import (
    CALENDAR_SOURCE_GOVERNANCE_STATE_VERIFIED,
    MdCalendarEvent,
    MdCalendarSnapshot,
    MdPublication,
)
from app.schemas.asset_research import (
    CryptoProductIdentityDetails,
    FuturesIdentityDetails,
    HorizonSpec,
    InstrumentIdentity,
    RawAssetSnapshot,
)
from app.services.asset_research.calendar import (
    STANDARD_HORIZON_CODES,
    VENUE_CALENDAR_LEDGER,
    VerifiedTradingSession,
    attribute_session_trading_date,
    get_venue_calendar_spec,
    reconcile_frozen_maturity_with_calendar,
    resolve_calendar_horizon_maturity,
    resolve_horizon_maturity,
    resolve_six_horizon_maturities,
    resolve_six_horizon_maturities_from_db,
)
from app.services.market_data.calendar_importer import (
    MarketDataCalendarImporter,
    MarketDataCalendarImportError,
)
from app.services.market_data.publication import PUBLICATION_CALENDAR_SNAPSHOT


def _build_sessions(
    *,
    start_date: date,
    end_date: date,
    tz_name: str,
    close_local: time,
    holidays: set[date] | None = None,
) -> list[VerifiedTradingSession]:
    tz = ZoneInfo(tz_name)
    blocked = holidays or set()
    sessions: list[VerifiedTradingSession] = []
    cur = start_date
    while cur <= end_date:
        if cur.weekday() < 5 and cur not in blocked:
            open_dt = datetime.combine(cur, time(9, 30), tzinfo=tz).astimezone(UTC)
            close_dt = datetime.combine(cur, close_local, tzinfo=tz).astimezone(UTC)
            sessions.append(
                VerifiedTradingSession(
                    trading_date=cur,
                    close_at=close_dt,
                    open_at=open_dt,
                )
            )
        cur += timedelta(days=1)
    return sessions


def _futures_snapshot(
    *,
    cutoff_at: datetime,
    expiry_at: datetime | None,
    calendar_payload: dict[str, Any],
) -> RawAssetSnapshot:
    identity = InstrumentIdentity(
        asset_type="futures",
        identity_level="CONTRACT" if expiry_at is not None else "PRODUCT",
        canonical_id="futures:CFFEX:IF2609:CNY",
        display_symbol="IF2609",
        name="沪深300股指期货2609",
        venue="CFFEX",
        currency="CNY",
        timezone="Asia/Shanghai",
        identifier_type="CONTRACT_CODE",
        identifier_value="IF2609",
        product_type="FUTURE",
        metadata_version="futures-v1",
        details=FuturesIdentityDetails(
            product_code="IF",
            contract_month="2609" if expiry_at is not None else None,
            expiry_at=expiry_at,
            contract_multiplier="300" if expiry_at is not None else None,
            trading_calendar_id="CFFEX",
        ),
    )
    return RawAssetSnapshot(
        identity=identity,
        cutoff_at=cutoff_at,
        retrieved_at=cutoff_at,
        raw_schema_version="futures-v1",
        raw_fields={"calendar": calendar_payload},
        history_rows=[],
        source_manifest={"source_id": "fixture", "license_status": "APPROVED"},
        license_tags=["research-v1"],
        content_hash="a" * 64,
    )


def test_exact_resolution_within_coverage_dst_and_expiry_capped() -> None:
    """(1) Exact resolution across venue calendars, FX NY17 DST shift, UTC_24X7, and EXPIRY_CAPPED."""
    for code in (
        "SSE",
        "SZSE",
        "CFFEX",
        "SHFE",
        "DCE",
        "CZCE",
        "INE",
        "GFEX",
        "IB_CN_BOND",
        "SSE_FUND_NAV",
        "FX_NY17",
        "UTC_24X7",
    ):
        assert code in VENUE_CALENDAR_LEDGER
        assert get_venue_calendar_spec(code) is not None

    # FX_NY17 DST switch: August (EDT = UTC-4 -> 17:00 ET is 21:00 UTC) vs December (EST = UTC-5 -> 22:00 UTC)
    fx_sessions = _build_sessions(
        start_date=date(2026, 8, 1),
        end_date=date(2027, 9, 1),
        tz_name="America/New_York",
        close_local=time(17, 0),
    )
    cov_end_fx = datetime(2027, 9, 1, 21, 0, tzinfo=UTC)
    cutoff_aug = datetime(2026, 8, 5, 21, 0, tzinfo=UTC)  # Wed 17:00 EDT
    res_fx_1d = resolve_calendar_horizon_maturity(
        calendar_code="FX_NY17",
        horizon_code="1d",
        as_of=cutoff_aug,
        sessions=fx_sessions,
        official_coverage_end_at=cov_end_fx,
    )
    assert res_fx_1d.maturity_at == datetime(2026, 8, 6, 21, 0, tzinfo=UTC)
    assert res_fx_1d.maturity_reason == "HORIZON_REACHED"
    assert res_fx_1d.effective_horizon_code == "1d"

    res_fx_180d = resolve_calendar_horizon_maturity(
        calendar_code="FX_NY17",
        horizon_code="180d",
        as_of=cutoff_aug,
        sessions=fx_sessions,
        official_coverage_end_at=cov_end_fx,
    )
    assert res_fx_180d.maturity_at is not None
    # February 2027 is EST (UTC-5) -> 17:00 ET == 22:00 UTC!
    assert res_fx_180d.maturity_at.hour == 22

    # Continuous UTC_24X7 crypto resolves all 6 horizons with exact +N*86400s
    crypto_id = InstrumentIdentity(
        asset_type="crypto",
        identity_level="PRODUCT",
        canonical_id="crypto:BINANCE:BTCUSDT:SPOT:USDT",
        display_symbol="BTCUSDT",
        name="BTC Spot",
        venue="BINANCE",
        currency="USDT",
        timezone="UTC",
        identifier_type="VENUE_SYMBOL",
        identifier_value="BTCUSDT",
        product_type="SPOT",
        metadata_version="v1",
        details=CryptoProductIdentityDetails(
            base_asset_id="BTC",
            quote_asset_id="USDT",
            market_type="SPOT",
            linear_or_inverse="NOT_APPLICABLE",
        ),
    )
    crypto_snap = RawAssetSnapshot(
        identity=crypto_id,
        cutoff_at=datetime(2026, 8, 1, 0, 0, tzinfo=UTC),
        retrieved_at=datetime(2026, 8, 1, 0, 0, tzinfo=UTC),
        raw_schema_version="v1",
        raw_fields={"calendar": {"calendar_id": "UTC_24X7"}},
        history_rows=[],
        source_manifest={"source_id": "fixture", "license_status": "APPROVED"},
        license_tags=["v1"],
        content_hash="b" * 64,
    )
    crypto_six = resolve_six_horizon_maturities(snapshot=crypto_snap)
    assert set(crypto_six) == set(STANDARD_HORIZON_CODES)
    assert crypto_six["365d"].maturity_at == datetime(2027, 8, 1, 0, 0, tzinfo=UTC)
    assert crypto_six["365d"].maturity_reason == "HORIZON_REACHED"

    # EXPIRY_CAPPED on futures contract expiring 2026-09-18 15:00 CST (07:00 UTC)
    cffex_sessions = _build_sessions(
        start_date=date(2026, 8, 1),
        end_date=date(2027, 9, 1),
        tz_name="Asia/Shanghai",
        close_local=time(15, 0),
    )
    fut_snap = _futures_snapshot(
        cutoff_at=datetime(2026, 8, 3, 7, 0, tzinfo=UTC),
        expiry_at=datetime(2026, 9, 18, 7, 0, tzinfo=UTC),
        calendar_payload={
            "calendar_id": "CFFEX",
            "official_coverage_end_at": "2027-09-01T07:00:00+00:00",
            "sessions": [
                {
                    "trading_date": s.trading_date.isoformat(),
                    "event_start": s.open_at.isoformat() if s.open_at else None,
                    "close_at": s.close_at.isoformat(),
                }
                for s in cffex_sessions
            ],
        },
    )
    fut_six = resolve_six_horizon_maturities(snapshot=fut_snap)
    assert fut_six["30d"].maturity_reason == "HORIZON_REACHED"
    assert fut_six["30d"].effective_horizon_code == "30d"
    for capped_h in ("90d", "180d", "365d"):
        assert fut_six[capped_h].maturity_reason == "EXPIRY_CAPPED"
        assert fut_six[capped_h].maturity_at == datetime(2026, 9, 18, 7, 0, tzinfo=UTC)
        assert fut_six[capped_h].requested_horizon_code == capped_h
        assert fut_six[capped_h].effective_horizon_code == "EXPIRY_CAPPED_46d"


def test_night_session_cross_midnight_and_holiday_trading_date_attribution() -> None:
    """(2) SHFE night session (Fri 21:30 CST & Sat 01:15 CST & pre-holiday night) attributes to next trading date."""
    # Suppose Mon 2026-08-10 is an official holiday, so the next trading date after Fri 2026-08-07 is Tue 2026-08-11!
    shfe_sessions = _build_sessions(
        start_date=date(2026, 8, 3),
        end_date=date(2026, 9, 30),
        tz_name="Asia/Shanghai",
        close_local=time(15, 0),
        holidays={date(2026, 8, 10)},
    )
    cst = ZoneInfo("Asia/Shanghai")
    fri_night = datetime(2026, 8, 7, 21, 30, tzinfo=cst).astimezone(UTC)
    sat_early = datetime(2026, 8, 8, 1, 15, tzinfo=cst).astimezone(UTC)

    assert attribute_session_trading_date(
        instant_at=fri_night, calendar_code="SHFE", sessions=shfe_sessions
    ) == date(2026, 8, 11)
    assert attribute_session_trading_date(
        instant_at=sat_early, calendar_code="SHFE", sessions=shfe_sessions
    ) == date(2026, 8, 11)

    # 1d maturity from that night session resolves to Wed 2026-08-12 15:00 CST (1 full session after attributed Tue 2026-08-11)
    mat_1d = resolve_calendar_horizon_maturity(
        calendar_code="SHFE",
        horizon_code="1d",
        as_of=sat_early,
        sessions=shfe_sessions,
        official_coverage_end_at=datetime(2026, 9, 30, 7, 0, tzinfo=UTC),
    )
    assert mat_1d.attributed_trading_date == date(2026, 8, 11)
    assert mat_1d.maturity_at == datetime(2026, 8, 12, 15, 0, tzinfo=cst).astimezone(UTC)


def test_missing_close_time_and_insufficient_official_coverage_fail_closed() -> None:
    """(4) Open-only session rejected with CALENDAR_CLOSE_TIME_MISSING; (5) beyond official_coverage_end_at rejected."""
    cutoff = datetime(2026, 11, 15, 7, 0, tzinfo=UTC)

    # Case 4: Session has event_start but event_end=None -> COMMON.CALENDAR_CLOSE_TIME_MISSING
    missing_close_snap = _futures_snapshot(
        cutoff_at=cutoff,
        expiry_at=None,
        calendar_payload={
            "calendar_id": "CFFEX",
            "official_coverage_end_at": "2026-12-31T07:00:00+00:00",
            "sessions": [
                {
                    "trading_date": "2026-11-16",
                    "event_start": "2026-11-16T01:30:00+00:00",
                    "event_end": None,
                }
            ],
        },
    )
    legacy_verdict = resolve_horizon_maturity(
        snapshot=missing_close_snap,
        horizon_spec=HorizonSpec(count=1, unit="TRADING_SESSION", calendar_id="CFFEX"),
        as_of=cutoff,
    )
    assert legacy_verdict.maturity_at is None
    assert legacy_verdict.reason_codes == ["COMMON.CALENDAR_CLOSE_TIME_MISSING"]

    six_missing = resolve_six_horizon_maturities(snapshot=missing_close_snap)
    assert six_missing["1d"].maturity_at is None
    assert six_missing["1d"].reason_codes == ["COMMON.CALENDAR_CLOSE_TIME_MISSING"]

    # Case 5: Q4 prediction where official exchange calendar is only published through 2026-12-31
    q4_sessions = _build_sessions(
        start_date=date(2026, 11, 1),
        end_date=date(2026, 12, 31),
        tz_name="Asia/Shanghai",
        close_local=time(15, 0),
    )
    q4_cov_end = datetime(2026, 12, 31, 7, 0, tzinfo=UTC)
    ok_30d = resolve_calendar_horizon_maturity(
        calendar_code="SSE",
        horizon_code="30d",
        as_of=cutoff,
        sessions=q4_sessions,
        official_coverage_end_at=q4_cov_end,
    )
    assert ok_30d.maturity_at is not None
    assert ok_30d.maturity_reason == "HORIZON_REACHED"

    for beyond_h in ("90d", "180d", "365d"):
        beyond = resolve_calendar_horizon_maturity(
            calendar_code="SSE",
            horizon_code=beyond_h,
            as_of=cutoff,
            sessions=q4_sessions,
            official_coverage_end_at=q4_cov_end,
        )
        assert beyond.maturity_at is None
        assert beyond.reason_codes == ["COMMON.CALENDAR_COVERAGE_INSUFFICIENT"]


@pytest.mark.asyncio
async def test_db_surprise_closure_vintage_freeze_and_importer_close_guard() -> None:
    """(3) Post-cutoff emergency closure revision does not leak into replay, and importer enforces require_close_times."""
    suffix = uuid4().hex[:8]
    cal_code = f"SHFE_IT209_{suffix}".upper()
    source_id = f"cal-src-{suffix}"

    async with async_session_maker() as db:
        db.add(
            AssetDataSourceRegistry(
                source_id=source_id,
                asset_types=["futures"],
                jurisdictions=["GLOBAL"],
                license_status="APPROVED",
                allowed_uses=["RESEARCH_ONLY"],
                redistribution_policy="INTERNAL_ONLY",
                derived_data_policy="ALLOWED",
                retention_policy="research-v1",
                effective_from=datetime(2020, 1, 1, tzinfo=UTC),
                freshness_sla={},
                enabled=True,
                updated_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )
        await db.commit()

    # Importer require_close_times=True blocks open-only session manifests
    async with async_session_maker() as db:
        importer = MarketDataCalendarImporter(db, clock=lambda: datetime(2026, 8, 1, tzinfo=UTC))
        bad_manifest = {
            "manifest_version": "market-data-calendar-v1",
            "approval_reference": "IT209-07",
            "evidence_uri": "evidence://cal/open-only",
            "evidence_content_hash": "1" * 64,
            "source_registry_id": source_id,
            "calendar_code": cal_code,
            "calendar_version": "v0-bad",
            "timezone_name": "Asia/Shanghai",
            "coverage_start_at": "2026-09-01T00:00:00Z",
            "coverage_end_at": "2026-10-01T00:00:00Z",
            "official_coverage_end_at": "2026-09-30T07:00:00Z",
            "events": [
                {
                    "trading_date": "2026-09-15",
                    "event_type": "session",
                    "session_code": "regular",
                    "is_trading_day": True,
                    "event_start": "2026-09-15T01:30:00Z",
                    "event_end": None,
                    "coverage": {"data_kind": "bars", "frequency": "1d"},
                }
            ],
        }
        with pytest.raises(MarketDataCalendarImportError, match="CALENDAR_CLOSE_TIME_MISSING"):
            await importer.import_payload(
                payload=bad_manifest,
                dry_run=True,
                require_close_times=True,
            )

    # Persist v1 (published 2026-09-01: 2026-09-15 and 2026-09-16 are open) and v2 (published 2026-09-14: 2026-09-15 closed!)
    async with async_session_maker() as db:
        snap_v1 = MdCalendarSnapshot(
            calendar_code=cal_code,
            calendar_version="2026-v1",
            timezone_name="Asia/Shanghai",
            source_registry_id=source_id,
            source_governance_state=CALENDAR_SOURCE_GOVERNANCE_STATE_VERIFIED,
            source_governance_descriptor_sha256="2" * 64,
            snapshot_sha256="3" * 64,
            definition_json={
                "official_coverage_end_at": "2026-09-30T07:00:00+00:00",
                "coverage_window": {
                    "start_at": "2026-09-01T00:00:00+00:00",
                    "end_at": "2026-10-01T00:00:00+00:00",
                },
            },
            effective_from=date(2026, 9, 1),
            effective_to=date(2026, 9, 30),
        )
        snap_v2 = MdCalendarSnapshot(
            calendar_code=cal_code,
            calendar_version="2026-v2-typhoon-patch",
            timezone_name="Asia/Shanghai",
            source_registry_id=source_id,
            source_governance_state=CALENDAR_SOURCE_GOVERNANCE_STATE_VERIFIED,
            source_governance_descriptor_sha256="4" * 64,
            snapshot_sha256="5" * 64,
            definition_json={
                "official_coverage_end_at": "2026-09-30T07:00:00+00:00",
                "coverage_window": {
                    "start_at": "2026-09-01T00:00:00+00:00",
                    "end_at": "2026-10-01T00:00:00+00:00",
                },
            },
            effective_from=date(2026, 9, 1),
            effective_to=date(2026, 9, 30),
        )
        db.add_all([snap_v1, snap_v2])
        await db.flush()

        from sqlalchemy import func, select

        max_seq = (
            await db.execute(select(func.coalesce(func.max(MdPublication.visibility_sequence), 0)))
        ).scalar_one()
        session_cov = {"coverage": {"data_kind": "bars", "frequency": "1d"}}
        db.add_all(
            [
                MdPublication(
                    entity_type=PUBLICATION_CALENDAR_SNAPSHOT,
                    entity_id=snap_v1.id,
                    entity_sha256=snap_v1.snapshot_sha256,
                    published_at=datetime(2026, 9, 1, 0, 0, tzinfo=UTC),
                    visibility_sequence=int(max_seq) + 1,
                ),
                MdPublication(
                    entity_type=PUBLICATION_CALENDAR_SNAPSHOT,
                    entity_id=snap_v2.id,
                    entity_sha256=snap_v2.snapshot_sha256,
                    published_at=datetime(2026, 9, 14, 12, 0, tzinfo=UTC),
                    visibility_sequence=int(max_seq) + 2,
                ),
                MdCalendarEvent(
                    calendar_snapshot_id=snap_v1.id,
                    trading_date=date(2026, 9, 15),
                    event_type="session",
                    session_code="regular",
                    is_trading_day=True,
                    event_start=datetime(2026, 9, 15, 1, 30, tzinfo=UTC),
                    event_end=datetime(2026, 9, 15, 7, 0, tzinfo=UTC),
                    event_payload_json=session_cov,
                    event_sha256=uuid4().hex + uuid4().hex,
                ),
                MdCalendarEvent(
                    calendar_snapshot_id=snap_v1.id,
                    trading_date=date(2026, 9, 16),
                    event_type="session",
                    session_code="regular",
                    is_trading_day=True,
                    event_start=datetime(2026, 9, 16, 1, 30, tzinfo=UTC),
                    event_end=datetime(2026, 9, 16, 7, 0, tzinfo=UTC),
                    event_payload_json=session_cov,
                    event_sha256=uuid4().hex + uuid4().hex,
                ),
                # In v2, 2026-09-15 became an unscheduled typhoon closure!
                MdCalendarEvent(
                    calendar_snapshot_id=snap_v2.id,
                    trading_date=date(2026, 9, 15),
                    event_type="unscheduled_closure",
                    session_code="typhoon",
                    is_trading_day=False,
                    event_start=None,
                    event_end=None,
                    event_payload_json={"reason": "typhoon"},
                    event_sha256=uuid4().hex + uuid4().hex,
                ),
                MdCalendarEvent(
                    calendar_snapshot_id=snap_v2.id,
                    trading_date=date(2026, 9, 16),
                    event_type="session",
                    session_code="regular",
                    is_trading_day=True,
                    event_start=datetime(2026, 9, 16, 1, 30, tzinfo=UTC),
                    event_end=datetime(2026, 9, 16, 7, 0, tzinfo=UTC),
                    event_payload_json=session_cov,
                    event_sha256=uuid4().hex + uuid4().hex,
                ),
            ]
        )
        await db.commit()

        # Prediction at 2026-09-08 (before 2026-09-14 typhoon notice): freezes 2026-09-15 07:00Z from v1, zero hindsight!
        pred_cutoff = datetime(2026, 9, 8, 7, 0, tzinfo=UTC)
        resolved_at_t0 = await resolve_six_horizon_maturities_from_db(
            db,
            calendar_code=cal_code,
            as_of=pred_cutoff,
            knowledge_cutoff=pred_cutoff,
            horizon_codes=("7d", "30d"),
        )
        assert resolved_at_t0["7d"].calendar_version == "2026-v1"
        assert resolved_at_t0["7d"].maturity_at == datetime(2026, 9, 15, 7, 0, tzinfo=UTC)
        assert resolved_at_t0["30d"].maturity_at is None
        assert resolved_at_t0["30d"].reason_codes == ["COMMON.CALENDAR_COVERAGE_INSUFFICIENT"]

        # Later at evaluation time (2026-09-16 08:00Z), reconciliation sees v2 and reports unscheduled closure + deferred close
        reconciled = await reconcile_frozen_maturity_with_calendar(
            db,
            calendar_code=cal_code,
            frozen_maturity_at=datetime(2026, 9, 15, 7, 0, tzinfo=UTC),
            evaluation_cutoff=datetime(2026, 9, 16, 8, 0, tzinfo=UTC),
        )
        assert reconciled.is_still_open_trading_session is False
        assert reconciled.reason_code == "COMMON.CALENDAR_UNSCHEDULED_CLOSURE"
        assert reconciled.latest_calendar_version == "2026-v2-typhoon-patch"
        assert reconciled.deferred_settlement_close_at == datetime(2026, 9, 16, 7, 0, tzinfo=UTC)
