"""Governed venue calendar ledger, close-time verification, and 6-horizon maturity resolution.

Implements ADR-209-01:
1. Authoritative venue calendar specifications (SSE/SZSE, CFFEX, SHFE/DCE/CZCE/INE/GFEX,
   IB_CN_BOND, SSE_FUND_NAV, FX_NY17, UTC_24X7).
2. Non-null session close proof (``event_end IS NOT NULL`` -> ``COMMON.CALENDAR_CLOSE_TIME_MISSING``).
3. Official published coverage end enforcement (``target_at > official_coverage_end_at`` ->
   ``COMMON.CALENDAR_COVERAGE_INSUFFICIENT``, zero weekday/holiday guessing).
4. Night-session midnight trading-day attribution and post-cutoff unscheduled closure freeze.
5. Finite contract/bond/option expiry truncation (``EXPIRY_CAPPED`` with requested + effective codes).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data_platform import (
    CALENDAR_SOURCE_GOVERNANCE_STATE_VERIFIED,
    MdCalendarEvent,
    MdCalendarSnapshot,
    MdPublication,
)
from app.schemas.asset_research import HorizonSpec, RawAssetSnapshot
from app.services.market_data.publication import PUBLICATION_CALENDAR_SNAPSHOT

STANDARD_HORIZON_CODES: tuple[str, ...] = ("1d", "7d", "30d", "90d", "180d", "365d")
STANDARD_HORIZON_DAYS: dict[str, int] = {
    "1d": 1,
    "7d": 7,
    "30d": 30,
    "90d": 90,
    "180d": 180,
    "365d": 365,
}


@dataclass(frozen=True, slots=True)
class VenueCalendarSpec:
    """Authoritative venue calendar rules under PLAN.md §3.2."""

    calendar_code: str
    timezone_name: str
    regular_close_local: time
    authority_source: str
    has_night_session: bool = False
    night_session_start_local: time | None = None
    night_session_end_local: time | None = None
    continuous_24x7: bool = False
    publication_lag: timedelta = timedelta(0)


VENUE_CALENDAR_LEDGER: dict[str, VenueCalendarSpec] = {
    "SSE": VenueCalendarSpec(
        calendar_code="SSE",
        timezone_name="Asia/Shanghai",
        regular_close_local=time(15, 0),
        authority_source="SSE Annual Holiday Schedule",
    ),
    "SZSE": VenueCalendarSpec(
        calendar_code="SZSE",
        timezone_name="Asia/Shanghai",
        regular_close_local=time(15, 0),
        authority_source="SZSE Annual Holiday Schedule",
    ),
    "CFFEX": VenueCalendarSpec(
        calendar_code="CFFEX",
        timezone_name="Asia/Shanghai",
        regular_close_local=time(15, 0),
        authority_source="CFFEX Annual Trading Calendar",
    ),
    "SHFE": VenueCalendarSpec(
        calendar_code="SHFE",
        timezone_name="Asia/Shanghai",
        regular_close_local=time(15, 0),
        authority_source="SHFE Annual Holiday & Night-Session Schedule",
        has_night_session=True,
        night_session_start_local=time(21, 0),
        night_session_end_local=time(2, 30),
    ),
    "DCE": VenueCalendarSpec(
        calendar_code="DCE",
        timezone_name="Asia/Shanghai",
        regular_close_local=time(15, 0),
        authority_source="DCE Annual Holiday & Night-Session Schedule",
        has_night_session=True,
        night_session_start_local=time(21, 0),
        night_session_end_local=time(2, 30),
    ),
    "CZCE": VenueCalendarSpec(
        calendar_code="CZCE",
        timezone_name="Asia/Shanghai",
        regular_close_local=time(15, 0),
        authority_source="CZCE Annual Holiday & Night-Session Schedule",
        has_night_session=True,
        night_session_start_local=time(21, 0),
        night_session_end_local=time(2, 30),
    ),
    "INE": VenueCalendarSpec(
        calendar_code="INE",
        timezone_name="Asia/Shanghai",
        regular_close_local=time(15, 0),
        authority_source="INE Annual Holiday & Night-Session Schedule",
        has_night_session=True,
        night_session_start_local=time(21, 0),
        night_session_end_local=time(2, 30),
    ),
    "GFEX": VenueCalendarSpec(
        calendar_code="GFEX",
        timezone_name="Asia/Shanghai",
        regular_close_local=time(15, 0),
        authority_source="GFEX Annual Holiday & Night-Session Schedule",
        has_night_session=True,
        night_session_start_local=time(21, 0),
        night_session_end_local=time(2, 30),
    ),
    "IB_CN_BOND": VenueCalendarSpec(
        calendar_code="IB_CN_BOND",
        timezone_name="Asia/Shanghai",
        regular_close_local=time(17, 0),
        authority_source="CFETS / Exchange Bond Valuation Schedule",
    ),
    "SSE_FUND_NAV": VenueCalendarSpec(
        calendar_code="SSE_FUND_NAV",
        timezone_name="Asia/Shanghai",
        regular_close_local=time(15, 0),
        authority_source="SSE/SZSE Trading Calendar + T+1 Fund NAV Disclosure Rule",
        publication_lag=timedelta(hours=18),
    ),
    "FX_NY17": VenueCalendarSpec(
        calendar_code="FX_NY17",
        timezone_name="America/New_York",
        regular_close_local=time(17, 0),
        authority_source="NY 17:00 FX Value-Date & Bank Holiday Convention",
    ),
    "UTC_24X7": VenueCalendarSpec(
        calendar_code="UTC_24X7",
        timezone_name="UTC",
        regular_close_local=time(0, 0),
        authority_source="Continuous UTC Atomic Clock",
        continuous_24x7=True,
    ),
}

_CALENDAR_ALIASES: dict[str, str] = {
    "XSHG": "SSE",
    "XSHE": "SZSE",
    "SSE_BOND": "IB_CN_BOND",
    "BOND_DEFAULT": "IB_CN_BOND",
    "FUND_DEFAULT": "SSE_FUND_NAV",
    "FUTURES_DEFAULT": "CFFEX",
    "OPTION_DEFAULT": "SSE",
    "FX": "FX_NY17",
    "FX_DEFAULT": "FX_NY17",
    "UTC": "UTC_24X7",
}


def get_venue_calendar_spec(calendar_code: str) -> VenueCalendarSpec | None:
    """Resolve canonical or aliased venue calendar specification."""
    normalized = str(calendar_code or "").strip().upper()
    canonical = _CALENDAR_ALIASES.get(normalized, normalized)
    return VENUE_CALENDAR_LEDGER.get(canonical)


@dataclass(frozen=True, slots=True)
class VerifiedTradingSession:
    """One trading day session guaranteed to carry a non-null UTC close timestamp."""

    trading_date: date
    close_at: datetime
    open_at: datetime | None = None
    session_code: str = "regular"


@dataclass(frozen=True, slots=True)
class HorizonMaturity:
    """A resolved maturity or an explicit fail-closed reason why it cannot be resolved."""

    maturity_at: datetime | None
    maturity_reason: str | None
    reason_codes: list[str]
    metrics: dict[str, Any] = field(default_factory=dict)
    requested_horizon_code: str | None = None
    effective_horizon_code: str | None = None
    official_coverage_end_at: datetime | None = None
    calendar_version: str | None = None
    attributed_trading_date: date | None = None


@dataclass(frozen=True, slots=True)
class FrozenMaturityReconciliation:
    """Comparison of a prediction-time frozen maturity against evaluation-time calendar facts."""

    is_still_open_trading_session: bool
    reason_code: str | None
    deferred_settlement_close_at: datetime | None
    latest_calendar_version: str | None


def attribute_session_trading_date(
    *,
    instant_at: datetime,
    calendar_code: str,
    sessions: Sequence[VerifiedTradingSession],
) -> date:
    """Attribute an instant (including cross-midnight commodity night sessions) to its trading date.

    On SHFE/DCE/CZCE/INE/GFEX, night trading starting at 21:00 CST (and continuing past
    midnight up to 02:30 CST) belongs to the *next official trading day* in ``sessions``
    (e.g. Friday 21:30 CST or Saturday 01:15 CST -> Monday's ``trading_date``).
    """
    utc_instant = _as_utc(instant_at)
    spec = get_venue_calendar_spec(calendar_code)
    tz_name = spec.timezone_name if spec is not None else "UTC"
    local_dt = utc_instant.astimezone(ZoneInfo(tz_name))
    local_date = local_dt.date()
    local_clock = local_dt.timetz().replace(tzinfo=None)

    ordered = sorted(sessions, key=lambda item: (item.trading_date, item.close_at))
    if spec is not None and spec.has_night_session:
        night_start = spec.night_session_start_local or time(21, 0)
        night_end = spec.night_session_end_local or time(2, 30)
        if local_clock >= night_start:
            for sess in ordered:
                if sess.trading_date > local_date:
                    return sess.trading_date
        elif local_clock <= night_end:
            for sess in ordered:
                if sess.trading_date >= local_date and sess.close_at > utc_instant:
                    return sess.trading_date
    return local_date


def resolve_horizon_maturity(
    *,
    snapshot: RawAssetSnapshot,
    horizon_spec: HorizonSpec,
    as_of: datetime,
) -> HorizonMaturity:
    """Resolve a frozen session/continuous horizon without weekday or holiday guessing."""
    cutoff = _as_utc(as_of)
    cap_at = _instrument_expiry_cap(snapshot)
    if horizon_spec.unit in {"CALENDAR_DAY", "CALENDAR_HOUR"}:
        delta = (
            timedelta(days=horizon_spec.count)
            if horizon_spec.unit == "CALENDAR_DAY"
            else timedelta(hours=horizon_spec.count)
        )
        nominal = cutoff + delta
        if cap_at is not None and cap_at <= cutoff:
            return _unavailable(
                horizon_spec,
                reason="INSTRUMENT_ALREADY_EXPIRED",
                reason_code="COMMON.INSTRUMENT_ALREADY_EXPIRED",
            )
        if cap_at is not None and cap_at < nominal:
            eff_days = max(0, round((cap_at - cutoff).total_seconds() / 86400))
            return HorizonMaturity(
                maturity_at=cap_at,
                maturity_reason="EXPIRY_CAPPED",
                reason_codes=[],
                metrics={
                    "calendar_id": horizon_spec.calendar_id,
                    "calendar_source": "UTC_CONTINUOUS",
                    "horizon_unit": horizon_spec.unit,
                    "expiry_capped": True,
                    "effective_calendar_days": eff_days,
                },
                effective_horizon_code=f"EXPIRY_CAPPED_{eff_days}d",
            )
        return HorizonMaturity(
            maturity_at=nominal,
            maturity_reason="HORIZON_REACHED",
            reason_codes=[],
            metrics={
                "calendar_id": horizon_spec.calendar_id,
                "calendar_source": "UTC_CONTINUOUS",
                "horizon_unit": horizon_spec.unit,
            },
        )

    raw_calendar = snapshot.raw_fields.get("calendar")
    if not isinstance(raw_calendar, Mapping):
        return _unavailable(horizon_spec, reason="CALENDAR_PAYLOAD_MISSING")
    actual_calendar_id = str(raw_calendar.get("calendar_id") or "")
    if actual_calendar_id != horizon_spec.calendar_id:
        return _unavailable(
            horizon_spec,
            reason="CALENDAR_ID_MISMATCH",
            actual_calendar_id=actual_calendar_id or None,
        )
    raw_sessions = raw_calendar.get("sessions")
    if not isinstance(raw_sessions, Sequence) or isinstance(raw_sessions, (str, bytes)):
        return _unavailable(horizon_spec, reason="CALENDAR_SESSIONS_MISSING")

    parsed_sessions, close_missing = _extract_raw_sessions(
        raw_sessions, require_explicit_close=False
    )
    if close_missing:
        return _unavailable(
            horizon_spec,
            reason="CALENDAR_CLOSE_TIME_MISSING",
            reason_code="COMMON.CALENDAR_CLOSE_TIME_MISSING",
        )
    official_end = _parse_timestamp(raw_calendar.get("official_coverage_end_at"), allow_date=False)
    future_sessions = sorted({sess.close_at for sess in parsed_sessions if sess.close_at > cutoff})
    if len(future_sessions) < horizon_spec.count:
        return _unavailable(
            horizon_spec,
            reason="CALENDAR_COVERAGE_INSUFFICIENT",
            reason_code=(
                "COMMON.CALENDAR_COVERAGE_INSUFFICIENT"
                if official_end is not None
                else "COMMON.CALENDAR_UNAVAILABLE"
            ),
            available_sessions=len(future_sessions),
            official_coverage_end_at=official_end,
        )
    resolved_close = future_sessions[horizon_spec.count - 1]
    if official_end is not None and resolved_close > official_end:
        return _unavailable(
            horizon_spec,
            reason="CALENDAR_COVERAGE_INSUFFICIENT",
            reason_code="COMMON.CALENDAR_COVERAGE_INSUFFICIENT",
            available_sessions=len(future_sessions),
            official_coverage_end_at=official_end,
        )
    if cap_at is not None and cap_at < resolved_close:
        capped_candidates = [ts for ts in future_sessions if ts <= cap_at]
        capped_at = capped_candidates[-1] if capped_candidates else cap_at
        if capped_at <= cutoff:
            return _unavailable(
                horizon_spec,
                reason="INSTRUMENT_ALREADY_EXPIRED",
                reason_code="COMMON.INSTRUMENT_ALREADY_EXPIRED",
            )
        eff_days = max(0, round((capped_at - cutoff).total_seconds() / 86400))
        return HorizonMaturity(
            maturity_at=capped_at,
            maturity_reason="EXPIRY_CAPPED",
            reason_codes=[],
            metrics={
                "calendar_id": horizon_spec.calendar_id,
                "calendar_source": "FROZEN_SOURCE",
                "horizon_unit": horizon_spec.unit,
                "session_count": len(capped_candidates),
                "expiry_capped": True,
                "effective_calendar_days": eff_days,
            },
            effective_horizon_code=f"EXPIRY_CAPPED_{eff_days}d",
            official_coverage_end_at=official_end,
        )
    return HorizonMaturity(
        maturity_at=resolved_close,
        maturity_reason="HORIZON_REACHED",
        reason_codes=[],
        metrics={
            "calendar_id": horizon_spec.calendar_id,
            "calendar_source": "FROZEN_SOURCE",
            "horizon_unit": horizon_spec.unit,
            "session_count": horizon_spec.count,
        },
        official_coverage_end_at=official_end,
    )


def resolve_calendar_horizon_maturity(
    *,
    calendar_code: str,
    horizon_code: str,
    as_of: datetime,
    sessions: Sequence[VerifiedTradingSession] = (),
    official_coverage_end_at: datetime | None = None,
    calendar_version: str | None = None,
    expiry_cap_at: datetime | None = None,
    has_missing_close_event: bool = False,
) -> HorizonMaturity:
    """Resolve one of the 6 standard calendar-day-anchored horizons (1d..365d) under ADR-209-01."""
    if horizon_code not in STANDARD_HORIZON_DAYS:
        raise ValueError(f"Unsupported standard horizon_code: {horizon_code}")
    cutoff = _as_utc(as_of)
    horizon_days = STANDARD_HORIZON_DAYS[horizon_code]
    spec = get_venue_calendar_spec(calendar_code)
    canonical_code = spec.calendar_code if spec is not None else calendar_code.strip().upper()
    cap_utc = _as_utc(expiry_cap_at) if expiry_cap_at is not None else None

    if cap_utc is not None and cap_utc <= cutoff:
        return HorizonMaturity(
            maturity_at=None,
            maturity_reason=None,
            reason_codes=["COMMON.INSTRUMENT_ALREADY_EXPIRED"],
            metrics={"calendar_id": canonical_code, "requested_horizon_days": horizon_days},
            requested_horizon_code=horizon_code,
            effective_horizon_code=None,
            official_coverage_end_at=official_coverage_end_at,
            calendar_version=calendar_version,
        )

    if spec is not None and spec.continuous_24x7:
        nominal_at = cutoff + timedelta(days=horizon_days)
        if cap_utc is not None and cap_utc < nominal_at:
            eff_days = max(0, round((cap_utc - cutoff).total_seconds() / 86400))
            return HorizonMaturity(
                maturity_at=cap_utc,
                maturity_reason="EXPIRY_CAPPED",
                reason_codes=[],
                metrics={
                    "calendar_id": canonical_code,
                    "calendar_source": "UTC_24X7",
                    "requested_horizon_days": horizon_days,
                    "effective_calendar_days": eff_days,
                    "expiry_capped": True,
                },
                requested_horizon_code=horizon_code,
                effective_horizon_code=f"EXPIRY_CAPPED_{eff_days}d",
                calendar_version=calendar_version or "UTC_24X7_V1",
                attributed_trading_date=cutoff.date(),
            )
        return HorizonMaturity(
            maturity_at=nominal_at,
            maturity_reason="HORIZON_REACHED",
            reason_codes=[],
            metrics={
                "calendar_id": canonical_code,
                "calendar_source": "UTC_24X7",
                "requested_horizon_days": horizon_days,
                "effective_calendar_days": horizon_days,
            },
            requested_horizon_code=horizon_code,
            effective_horizon_code=horizon_code,
            calendar_version=calendar_version or "UTC_24X7_V1",
            attributed_trading_date=cutoff.date(),
        )

    if has_missing_close_event:
        return HorizonMaturity(
            maturity_at=None,
            maturity_reason=None,
            reason_codes=["COMMON.CALENDAR_CLOSE_TIME_MISSING"],
            metrics={"calendar_id": canonical_code, "requested_horizon_days": horizon_days},
            requested_horizon_code=horizon_code,
            effective_horizon_code=None,
            official_coverage_end_at=official_coverage_end_at,
            calendar_version=calendar_version,
        )

    cov_end = _as_utc(official_coverage_end_at) if official_coverage_end_at is not None else None
    nominal_target_utc = cutoff + timedelta(days=horizon_days)
    is_expiry_capped = cap_utc is not None and cap_utc < nominal_target_utc
    effective_target_utc = (
        cap_utc if is_expiry_capped and cap_utc is not None else nominal_target_utc
    )

    if cov_end is None or effective_target_utc > cov_end:
        return HorizonMaturity(
            maturity_at=None,
            maturity_reason=None,
            reason_codes=["COMMON.CALENDAR_COVERAGE_INSUFFICIENT"],
            metrics={
                "calendar_id": canonical_code,
                "requested_horizon_days": horizon_days,
                "target_anchor_at": effective_target_utc.isoformat(),
                "official_coverage_end_at": cov_end.isoformat() if cov_end else None,
            },
            requested_horizon_code=horizon_code,
            effective_horizon_code=None,
            official_coverage_end_at=cov_end,
            calendar_version=calendar_version,
        )

    ordered = sorted(sessions, key=lambda item: (item.trading_date, item.close_at))
    attributed_date = attribute_session_trading_date(
        instant_at=cutoff,
        calendar_code=canonical_code,
        sessions=ordered,
    )

    if is_expiry_capped and cap_utc is not None:
        eligible_capped = [
            sess for sess in ordered if cutoff < sess.close_at <= min(cap_utc, cov_end)
        ]
        if not eligible_capped:
            return HorizonMaturity(
                maturity_at=None,
                maturity_reason=None,
                reason_codes=["COMMON.INSTRUMENT_ALREADY_EXPIRED"],
                metrics={"calendar_id": canonical_code, "requested_horizon_days": horizon_days},
                requested_horizon_code=horizon_code,
                effective_horizon_code=None,
                official_coverage_end_at=cov_end,
                calendar_version=calendar_version,
                attributed_trading_date=attributed_date,
            )
        chosen = eligible_capped[-1]
        eff_days = max(0, (chosen.trading_date - attributed_date).days)
        return HorizonMaturity(
            maturity_at=chosen.close_at,
            maturity_reason="EXPIRY_CAPPED",
            reason_codes=[],
            metrics={
                "calendar_id": canonical_code,
                "calendar_source": "GOVERNED_SNAPSHOT",
                "requested_horizon_days": horizon_days,
                "effective_calendar_days": eff_days,
                "maturity_trading_date": chosen.trading_date.isoformat(),
                "expiry_capped": True,
            },
            requested_horizon_code=horizon_code,
            effective_horizon_code=f"EXPIRY_CAPPED_{eff_days}d",
            official_coverage_end_at=cov_end,
            calendar_version=calendar_version,
            attributed_trading_date=attributed_date,
        )

    target_trading_date = attributed_date + timedelta(days=horizon_days)
    candidates = [
        sess
        for sess in ordered
        if sess.trading_date >= target_trading_date and cutoff < sess.close_at <= cov_end
    ]
    if not candidates:
        return HorizonMaturity(
            maturity_at=None,
            maturity_reason=None,
            reason_codes=["COMMON.CALENDAR_COVERAGE_INSUFFICIENT"],
            metrics={
                "calendar_id": canonical_code,
                "requested_horizon_days": horizon_days,
                "target_trading_date": target_trading_date.isoformat(),
                "official_coverage_end_at": cov_end.isoformat(),
            },
            requested_horizon_code=horizon_code,
            effective_horizon_code=None,
            official_coverage_end_at=cov_end,
            calendar_version=calendar_version,
            attributed_trading_date=attributed_date,
        )

    chosen = candidates[0]
    eff_days = max(1, (chosen.trading_date - attributed_date).days)
    return HorizonMaturity(
        maturity_at=chosen.close_at,
        maturity_reason="HORIZON_REACHED",
        reason_codes=[],
        metrics={
            "calendar_id": canonical_code,
            "calendar_source": "GOVERNED_SNAPSHOT",
            "requested_horizon_days": horizon_days,
            "effective_calendar_days": eff_days,
            "maturity_trading_date": chosen.trading_date.isoformat(),
        },
        requested_horizon_code=horizon_code,
        effective_horizon_code=horizon_code,
        official_coverage_end_at=cov_end,
        calendar_version=calendar_version,
        attributed_trading_date=attributed_date,
    )


def resolve_six_horizon_maturities(
    *,
    snapshot: RawAssetSnapshot,
    as_of: datetime | None = None,
    calendar_code: str | None = None,
) -> dict[str, HorizonMaturity]:
    """Resolve all 6 standard horizons (1d..365d) from a snapshot's frozen calendar payload."""
    cutoff = _as_utc(as_of or snapshot.cutoff_at)
    cap_at = _instrument_expiry_cap(snapshot)
    raw_cal = snapshot.raw_fields.get("calendar")
    cal_map = raw_cal if isinstance(raw_cal, Mapping) else {}
    resolved_code = (
        calendar_code
        or str(cal_map.get("calendar_id") or "")
        or ("UTC_24X7" if snapshot.identity.asset_type == "crypto" else "")
    )
    spec = get_venue_calendar_spec(resolved_code)
    if spec is not None and spec.continuous_24x7:
        return {
            h: resolve_calendar_horizon_maturity(
                calendar_code=spec.calendar_code,
                horizon_code=h,
                as_of=cutoff,
                expiry_cap_at=cap_at,
            )
            for h in STANDARD_HORIZON_CODES
        }

    raw_sessions = cal_map.get("sessions")
    if not isinstance(raw_sessions, Sequence) or isinstance(raw_sessions, (str, bytes)):
        sessions: list[VerifiedTradingSession] = []
        close_missing = False
    else:
        sessions, close_missing = _extract_raw_sessions(raw_sessions, require_explicit_close=True)
    cov_end = _parse_timestamp(cal_map.get("official_coverage_end_at"), allow_date=False)
    cal_ver = str(cal_map.get("calendar_version") or "") or None
    return {
        h: resolve_calendar_horizon_maturity(
            calendar_code=resolved_code or "UNKNOWN",
            horizon_code=h,
            as_of=cutoff,
            sessions=sessions,
            official_coverage_end_at=cov_end,
            calendar_version=cal_ver,
            expiry_cap_at=cap_at,
            has_missing_close_event=close_missing,
        )
        for h in STANDARD_HORIZON_CODES
    }


async def resolve_six_horizon_maturities_from_db(
    db: AsyncSession,
    *,
    calendar_code: str,
    as_of: datetime,
    knowledge_cutoff: datetime | None = None,
    expiry_cap_at: datetime | None = None,
    horizon_codes: Sequence[str] = STANDARD_HORIZON_CODES,
) -> dict[str, HorizonMaturity]:
    """Resolve horizons from governed DB calendar publications visible at ``knowledge_cutoff``."""
    cutoff = _as_utc(as_of)
    vis_cutoff = _as_utc(knowledge_cutoff or cutoff)
    spec = get_venue_calendar_spec(calendar_code)
    canonical_code = spec.calendar_code if spec is not None else calendar_code.strip().upper()
    if spec is not None and spec.continuous_24x7:
        return {
            h: resolve_calendar_horizon_maturity(
                calendar_code=canonical_code,
                horizon_code=h,
                as_of=cutoff,
                expiry_cap_at=expiry_cap_at,
            )
            for h in horizon_codes
        }

    snap, sessions, cov_end, close_missing = await _load_latest_visible_db_calendar(
        db,
        calendar_code=canonical_code,
        knowledge_cutoff=vis_cutoff,
    )
    cal_ver = snap.calendar_version if snap is not None else None
    return {
        h: resolve_calendar_horizon_maturity(
            calendar_code=canonical_code,
            horizon_code=h,
            as_of=cutoff,
            sessions=sessions,
            official_coverage_end_at=cov_end,
            calendar_version=cal_ver,
            expiry_cap_at=expiry_cap_at,
            has_missing_close_event=close_missing,
        )
        for h in horizon_codes
    }


async def reconcile_frozen_maturity_with_calendar(
    db: AsyncSession,
    *,
    calendar_code: str,
    frozen_maturity_at: datetime,
    evaluation_cutoff: datetime,
) -> FrozenMaturityReconciliation:
    """Check whether a post-prediction emergency closure invalidated a frozen ``maturity_at``."""
    frozen_utc = _as_utc(frozen_maturity_at)
    eval_utc = _as_utc(evaluation_cutoff)
    spec = get_venue_calendar_spec(calendar_code)
    if spec is not None and spec.continuous_24x7:
        return FrozenMaturityReconciliation(
            is_still_open_trading_session=True,
            reason_code=None,
            deferred_settlement_close_at=frozen_utc,
            latest_calendar_version="UTC_24X7_V1",
        )
    canonical_code = spec.calendar_code if spec is not None else calendar_code.strip().upper()
    snap, sessions, _cov_end, close_missing = await _load_latest_visible_db_calendar(
        db,
        calendar_code=canonical_code,
        knowledge_cutoff=eval_utc,
    )
    if snap is None:
        return FrozenMaturityReconciliation(
            is_still_open_trading_session=False,
            reason_code="COMMON.CALENDAR_UNAVAILABLE",
            deferred_settlement_close_at=None,
            latest_calendar_version=None,
        )
    if close_missing:
        return FrozenMaturityReconciliation(
            is_still_open_trading_session=False,
            reason_code="COMMON.CALENDAR_CLOSE_TIME_MISSING",
            deferred_settlement_close_at=None,
            latest_calendar_version=snap.calendar_version,
        )
    if any(sess.close_at == frozen_utc for sess in sessions):
        return FrozenMaturityReconciliation(
            is_still_open_trading_session=True,
            reason_code=None,
            deferred_settlement_close_at=frozen_utc,
            latest_calendar_version=snap.calendar_version,
        )
    later = sorted(sess.close_at for sess in sessions if frozen_utc < sess.close_at <= eval_utc)
    return FrozenMaturityReconciliation(
        is_still_open_trading_session=False,
        reason_code="COMMON.CALENDAR_UNSCHEDULED_CLOSURE",
        deferred_settlement_close_at=later[0] if later else None,
        latest_calendar_version=snap.calendar_version,
    )


async def _load_latest_visible_db_calendar(
    db: AsyncSession,
    *,
    calendar_code: str,
    knowledge_cutoff: datetime,
) -> tuple[MdCalendarSnapshot | None, list[VerifiedTradingSession], datetime | None, bool]:
    stmt = (
        select(
            MdCalendarSnapshot,
            MdPublication.published_at,
            MdPublication.visibility_sequence,
        )
        .join(
            MdPublication,
            and_(
                MdPublication.entity_type == PUBLICATION_CALENDAR_SNAPSHOT,
                MdPublication.entity_id == MdCalendarSnapshot.id,
            ),
        )
        .where(
            MdCalendarSnapshot.calendar_code.in_((calendar_code, calendar_code.upper())),
            MdCalendarSnapshot.source_governance_state == CALENDAR_SOURCE_GOVERNANCE_STATE_VERIFIED,
            MdPublication.entity_sha256 == MdCalendarSnapshot.snapshot_sha256,
            MdPublication.published_at.is_not(None),
        )
    )
    rows = list((await db.execute(stmt)).all())
    visible: list[tuple[datetime, int, MdCalendarSnapshot]] = []
    for snap, published_at, vis_seq in rows:
        if published_at is None:
            continue
        pub_utc = _as_utc(published_at)
        if pub_utc <= knowledge_cutoff:
            visible.append((pub_utc, int(vis_seq or 0), snap))
    if not visible:
        return None, [], None, False
    visible.sort(key=lambda item: (item[0], item[1], item[2].calendar_version))
    chosen = visible[-1][2]
    cov_end = _snapshot_official_coverage_end(chosen)
    events = list(
        (
            await db.execute(
                select(MdCalendarEvent)
                .where(MdCalendarEvent.calendar_snapshot_id == chosen.id)
                .order_by(MdCalendarEvent.trading_date, MdCalendarEvent.id)
            )
        )
        .scalars()
        .all()
    )
    sessions: list[VerifiedTradingSession] = []
    close_missing = False
    for ev in events:
        if not ev.is_trading_day or ev.event_type != "session":
            continue
        payload = ev.event_payload_json if isinstance(ev.event_payload_json, Mapping) else {}
        close_ts = (
            _as_utc(ev.event_end)
            if ev.event_end is not None
            else _parse_timestamp(payload.get("settlement_close_at"), allow_date=False)
        )
        if close_ts is None:
            close_missing = True
            continue
        open_ts = _as_utc(ev.event_start) if ev.event_start is not None else None
        sessions.append(
            VerifiedTradingSession(
                trading_date=ev.trading_date,
                close_at=close_ts,
                open_at=open_ts,
                session_code=ev.session_code,
            )
        )
    return chosen, sessions, cov_end, close_missing


def _snapshot_official_coverage_end(snapshot: MdCalendarSnapshot) -> datetime | None:
    definition = snapshot.definition_json if isinstance(snapshot.definition_json, Mapping) else {}
    explicit = _parse_timestamp(definition.get("official_coverage_end_at"), allow_date=False)
    if explicit is not None:
        return explicit
    window = definition.get("coverage_window")
    if isinstance(window, Mapping):
        return _parse_timestamp(window.get("end_at"), allow_date=False)
    return _parse_timestamp(definition.get("coverage_end_at"), allow_date=False)


def _extract_raw_sessions(
    raw_sessions: Sequence[object],
    *,
    require_explicit_close: bool,
) -> tuple[list[VerifiedTradingSession], bool]:
    sessions: list[VerifiedTradingSession] = []
    close_missing = False
    for item in raw_sessions:
        if isinstance(item, Mapping):
            if item.get("is_trading_day") is False:
                continue
            has_Explicit_Close_Key = any(
                key in item
                for key in ("close_at", "session_close_at", "event_end", "settlement_close_at")
            )
            close_val = (
                item.get("close_at")
                or item.get("session_close_at")
                or item.get("event_end")
                or item.get("settlement_close_at")
            )
            if has_Explicit_Close_Key and close_val is None:
                close_missing = True
                continue
            if close_val is None and (
                require_explicit_close or "event_start" in item or "open_at" in item
            ):
                close_missing = True
                continue
            close_ts = (
                _parse_timestamp(close_val, allow_date=False)
                if close_val is not None
                else _parse_timestamp(item.get("at") or item.get("date"), allow_date=True)
            )
            if close_ts is None:
                close_missing = True
                continue
            t_date = _parse_date(item.get("trading_date") or item.get("date")) or close_ts.date()
            open_ts = _parse_timestamp(
                item.get("event_start") or item.get("open_at"), allow_date=False
            )
            sessions.append(
                VerifiedTradingSession(
                    trading_date=t_date,
                    close_at=close_ts,
                    open_at=open_ts,
                    session_code=str(item.get("session_code") or "regular"),
                )
            )
        else:
            close_ts = _parse_timestamp(item, allow_date=not require_explicit_close)
            if close_ts is None:
                if require_explicit_close:
                    close_missing = True
                continue
            sessions.append(VerifiedTradingSession(trading_date=close_ts.date(), close_at=close_ts))
    return sessions, close_missing


def _instrument_expiry_cap(snapshot: RawAssetSnapshot) -> datetime | None:
    details = snapshot.identity.details
    candidates: list[datetime] = []
    for attr in ("last_trade_at", "expiry_at"):
        val = getattr(details, attr, None)
        if isinstance(val, datetime):
            candidates.append(_as_utc(val))
    maturity_date = getattr(details, "maturity_date", None)
    if isinstance(maturity_date, date) and not isinstance(maturity_date, datetime):
        bond_tz = ZoneInfo(snapshot.identity.timezone or "Asia/Shanghai")
        candidates.append(
            datetime.combine(maturity_date, time(17, 0), tzinfo=bond_tz).astimezone(UTC)
        )
    crypto_raw = snapshot.raw_fields.get("crypto")
    if isinstance(crypto_raw, Mapping):
        delist_ts = _parse_timestamp(crypto_raw.get("delisting_at"), allow_date=False)
        if delist_ts is not None:
            candidates.append(delist_ts)
    return min(candidates) if candidates else None


def _unavailable(
    horizon_spec: HorizonSpec,
    *,
    reason: str,
    reason_code: str = "COMMON.CALENDAR_UNAVAILABLE",
    actual_calendar_id: str | None = None,
    available_sessions: int | None = None,
    official_coverage_end_at: datetime | None = None,
) -> HorizonMaturity:
    metrics: dict[str, Any] = {
        "calendar_id": horizon_spec.calendar_id,
        "calendar_resolution": reason,
        "horizon_unit": horizon_spec.unit,
        "required_sessions": horizon_spec.count,
    }
    if actual_calendar_id is not None:
        metrics["actual_calendar_id"] = actual_calendar_id
    if available_sessions is not None:
        metrics["available_sessions"] = available_sessions
    if official_coverage_end_at is not None:
        metrics["official_coverage_end_at"] = official_coverage_end_at.isoformat()
    return HorizonMaturity(
        maturity_at=None,
        maturity_reason=None,
        reason_codes=[reason_code],
        metrics=metrics,
        official_coverage_end_at=official_coverage_end_at,
    )


def _parse_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _parse_timestamp(value: object, *, allow_date: bool = True) -> datetime | None:
    if isinstance(value, datetime):
        return _as_utc(value)
    if isinstance(value, date):
        return datetime.combine(value, time.max, tzinfo=UTC) if allow_date else None
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    if not normalized:
        return None
    if "T" in normalized or " " in normalized:
        try:
            return _as_utc(datetime.fromisoformat(normalized.replace("Z", "+00:00")))
        except ValueError:
            return None
    if not allow_date:
        return None
    try:
        return datetime.combine(date.fromisoformat(normalized), time.max, tzinfo=UTC)
    except ValueError:
        return None


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
