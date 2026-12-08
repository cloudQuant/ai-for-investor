"""Shared constants, source host allowlists, and PIT-aware snapshot builders for AkShare providers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.schemas.asset_research import InstrumentIdentity, RawAssetSnapshot, RawObservation
from app.services.asset_research.data import canonical_json_hash
from app.services.asset_research.providers.akshare_parts.pit_vintage import (
    assess_snapshot_pit_reasons,
    build_observed_fact,
    daily_bar_available_at,
)

Row = dict[str, Any]
QuoteResult = tuple[dict[str, Any], datetime | None]
CurveResult = tuple[list[dict[str, Any]], dict[str, Any] | None]
_MIDNIGHT = datetime.min.time()

FUTURES_SOURCE_ID = "akshare_futures_sina_cffex"
BOND_SOURCE_ID = "akshare_bond_sina_chinabond"
FUND_SOURCE_ID = "akshare_fund_em_sina"
FX_SOURCE_ID = "akshare_fx_em_boc"
OPTION_SOURCE_ID = "akshare_option_sina_sse"
CRYPTO_SOURCE_ID = "akshare_crypto_okx"

_FUTURES_ALLOWED_HOSTS = (
    "finance.sina.com.cn",
    "vip.stock.finance.sina.com.cn",
    "money.finance.sina.com.cn",
    "www.gtjaqh.com",
    "www.cffex.com.cn",
)
_BOND_ALLOWED_HOSTS = (
    "money.finance.sina.com.cn",
    "vip.stock.finance.sina.com.cn",
    "yield.chinabond.com.cn",
    "www.chinamoney.com.cn",
)
_FUND_ALLOWED_HOSTS = (
    "fund.eastmoney.com",
    "push2.eastmoney.com",
    "fundf10.eastmoney.com",
    "money.finance.sina.com.cn",
)
_FX_ALLOWED_HOSTS = (
    "quote.eastmoney.com",
    "push2.eastmoney.com",
    "www.boc.cn",
    "srh.bankofchina.com",
)
_OPTION_ALLOWED_HOSTS = (
    "hq.sinajs.cn",
    "vip.stock.finance.sina.com.cn",
    "stock.finance.sina.com.cn",
)
_CRYPTO_ALLOWED_HOSTS = (
    "www.okx.com",
    "aws.okx.com",
)


def _resolve_akshare_module() -> Any:
    """Resolve akshare dynamically through the public provider facade for test monkeypatching."""
    from app.services.asset_research.providers import akshare as akshare_facade

    return akshare_facade._akshare_module()


def _resolve_now_utc() -> datetime:
    """Resolve current UTC time dynamically through the public provider facade."""
    from app.services.asset_research.providers import akshare as akshare_facade

    return akshare_facade._now_utc()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _parse_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time(), tzinfo=UTC)
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.combine(date.fromisoformat(text), _MIDNIGHT, tzinfo=UTC)
        except ValueError:
            return None


def _parse_date(value: object) -> date | None:
    parsed = _parse_datetime(value)
    return parsed.date() if parsed is not None else None


def _number(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("%", "")
    if not text or text in {"--", "-", "nan", "NaN", "None"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _text(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text in {"--", "-", "nan", "NaN", "None"}:
        return ""
    return text


def _row_value(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in row:
            return row[name]
    return None


def _scalar_fields(value: object, *, prefix: str = "") -> dict[str, object]:
    if isinstance(value, Mapping):
        flattened: dict[str, object] = {}
        for key, nested in value.items():
            nested_prefix = f"{prefix}.{key}" if prefix else str(key)
            flattened.update(_scalar_fields(nested, prefix=nested_prefix))
        return flattened
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return {}
    return {prefix: value} if prefix else {}


def _json_safe(value: object) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, tuple):
        return [_json_safe(item) for item in value]
    return value


def _research_cost_snapshot(asset_type: str, total_cost_rate: float) -> dict[str, str | float]:
    """Return an explicitly attributed research-assumption cost envelope."""
    return {
        "cost_model_version": f"akshare-{asset_type}-assumption-v1",
        "cost_source": "RESEARCH_ASSUMPTION",
        "total_cost_rate": float(total_cost_rate),
    }


def _build_observations(
    *,
    raw_fields: dict[str, Any],
    history_rows: list[dict[str, Any]],
    source_id: str,
    retrieved_at: datetime,
    cutoff_at: datetime,
    snapshot_observed_at: datetime | None,
    domain_observed_at: datetime | None,
    timezone_name: str = "Asia/Shanghai",
    close_hour: int = 15,
    close_minute: int = 0,
    publication_lag: timedelta = timedelta(0),
) -> dict[str, RawObservation]:
    observations: dict[str, RawObservation] = {}
    cutoff_utc = _as_utc(cutoff_at)
    retrieved_utc = _as_utc(retrieved_at)

    def add(
        *,
        field_name: str,
        value: object,
        observed_at: datetime | None,
        available_at: datetime | None = None,
    ) -> None:
        if observed_at is None:
            return
        obs_utc = _as_utc(observed_at)
        avail_utc = _as_utc(available_at) if available_at is not None else obs_utc
        if obs_utc > cutoff_utc or avail_utc > cutoff_utc:
            return
        fact = build_observed_fact(
            field_path=field_name,
            value=value,
            source_id=source_id,
            observed_at=obs_utc,
            first_ingested_at=retrieved_utc,
            first_published_at=avail_utc,
            vintage_published_at=avail_utc,
            has_upstream_revision_history=True,
            license_tag="RESEARCH_APPROVED",
        )
        observations[field_name] = fact.to_raw_observation(retrieved_at=retrieved_utc)

    for section, default_observed_at in (
        ("snapshot", snapshot_observed_at),
        ("futures", domain_observed_at),
        ("bond", domain_observed_at),
        ("fund", domain_observed_at),
        ("fx", domain_observed_at),
        ("option", domain_observed_at),
        ("crypto", domain_observed_at),
    ):
        section_fields = raw_fields.get(section)
        if not isinstance(section_fields, Mapping):
            continue
        for field_name, value in _scalar_fields(section_fields, prefix=section).items():
            add(field_name=field_name, value=value, observed_at=default_observed_at)

    for row in history_rows:
        row_date = _parse_date(row.get("date"))
        if row_date is None:
            continue
        bar_avail = _parse_datetime(row.get("available_at")) or daily_bar_available_at(
            row_date,
            timezone_name=timezone_name,
            close_hour=close_hour,
            close_minute=close_minute,
            publication_lag=publication_lag,
        )
        fields = _scalar_fields(row, prefix=f"history:{row_date.isoformat()}")
        for field_name, value in fields.items():
            leaf = field_name.rsplit(".", maxsplit=1)[-1]
            if leaf in {"date", "available_at"}:
                continue
            add(
                field_name=field_name,
                value=value,
                observed_at=bar_avail,
                available_at=bar_avail,
            )
    return observations


def _build_snapshot(
    *,
    identity: InstrumentIdentity,
    cutoff_at: datetime,
    retrieved_at: datetime,
    raw_schema_version: str,
    raw_fields: dict[str, Any],
    history_rows: list[dict[str, Any]],
    source_id: str,
    capabilities: list[str],
    observed_at: datetime | None,
    documentation_url: str,
    quote_kind: str = "EXECUTABLE",
    timezone_name: str = "Asia/Shanghai",
    close_hour: int = 15,
    close_minute: int = 0,
    publication_lag: timedelta = timedelta(0),
    freshness_sla: object = None,
) -> RawAssetSnapshot:
    cutoff_utc = _as_utc(cutoff_at)
    retrieved_utc = _as_utc(retrieved_at)
    snapshot_observed_at = (
        _parse_datetime((raw_fields.get("snapshot") or {}).get("quote_at"))
        or _parse_datetime((raw_fields.get("snapshot") or {}).get("observed_at"))
        or observed_at
    )
    observations = _build_observations(
        raw_fields=raw_fields,
        history_rows=history_rows,
        source_id=source_id,
        retrieved_at=retrieved_utc,
        cutoff_at=cutoff_utc,
        snapshot_observed_at=snapshot_observed_at,
        domain_observed_at=observed_at,
        timezone_name=timezone_name,
        close_hour=close_hour,
        close_minute=close_minute,
        publication_lag=publication_lag,
    )
    pit_violations = [
        field_name
        for field_name, observation in observations.items()
        if observation.available_at is None or _as_utc(observation.available_at) > cutoff_utc
    ]
    pit_reasons = assess_snapshot_pit_reasons(
        asset_type=identity.asset_type,
        raw_fields=raw_fields,
        history_rows=history_rows,
        cutoff_at=cutoff_utc,
        observed_at=snapshot_observed_at,
        freshness_sla=freshness_sla,
    )
    point_in_time_status = "VERIFIED" if observations and not pit_violations else "UNVERIFIED"
    obs_iso = _as_utc(observed_at).isoformat() if observed_at is not None else None
    source_manifest = {
        "provider": source_id,
        "source_id": source_id,
        "source_registry_status": "UNKNOWN",
        "license_status": "UNKNOWN",
        "allowed_use": "RESEARCH_ONLY",
        "capabilities": capabilities,
        "documentation_url": documentation_url,
        "observed_at": obs_iso,
        "available_at": obs_iso,
        "retrieved_at": retrieved_utc.isoformat(),
        "point_in_time_status": point_in_time_status,
        "pit_unverified_fields": pit_violations[:100],
        "pit_reason_codes": pit_reasons,
        "quote_kind": quote_kind,
    }
    safe_raw_fields = _json_safe(raw_fields)
    safe_history_rows = _json_safe(history_rows)
    safe_observations = {
        field_name: observation.model_dump(mode="json")
        for field_name, observation in observations.items()
    }
    content = {
        "identity": identity.model_dump(mode="json"),
        "cutoff_at": cutoff_utc.isoformat(),
        "raw_fields": safe_raw_fields,
        "history_rows": safe_history_rows,
        "observations": safe_observations,
        "source_manifest": source_manifest,
    }
    return RawAssetSnapshot(
        identity=identity,
        cutoff_at=cutoff_utc,
        retrieved_at=retrieved_utc,
        raw_schema_version=raw_schema_version,
        raw_fields=safe_raw_fields,
        history_rows=safe_history_rows,
        observations={
            field_name: observation.model_copy(update={"value": _json_safe(observation.value)})
            for field_name, observation in observations.items()
        },
        source_manifest=source_manifest,
        license_tags=["RESEARCH_APPROVED"],
        content_hash=canonical_json_hash(content),
    )


def _history_rows(
    frame: Any,
    *,
    cutoff_at: datetime,
    close_columns: tuple[str, ...],
    volume_columns: tuple[str, ...] = ("volume",),
    timezone_name: str = "Asia/Shanghai",
    close_hour: int = 15,
    close_minute: int = 0,
    publication_lag: timedelta = timedelta(0),
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if frame is None:
        return rows
    cutoff_utc = _as_utc(cutoff_at)
    for _, row in frame.iterrows():
        raw = dict(row)
        row_date = _parse_date(_row_value(raw, "date", "日期"))
        if row_date is None:
            continue
        bar_avail = daily_bar_available_at(
            row_date,
            timezone_name=timezone_name,
            close_hour=close_hour,
            close_minute=close_minute,
            publication_lag=publication_lag,
        )
        if bar_avail > cutoff_utc:
            continue
        rows.append(
            {
                "date": row_date.isoformat(),
                "open": _number(_row_value(raw, "open", "开盘")),
                "high": _number(_row_value(raw, "high", "最高")),
                "low": _number(_row_value(raw, "low", "最低")),
                "close": _number(_row_value(raw, *close_columns)),
                "volume": _number(_row_value(raw, *volume_columns)),
                "available_at": bar_avail.isoformat(),
            }
        )
    return rows


def _calendar_sessions(
    frame: Any,
    *,
    cutoff_at: datetime,
    calendar_id: str,
    close_hour: int = 15,
    close_minute: int = 0,
    open_hour: int = 9,
    open_minute: int = 30,
    timezone_name: str = "Asia/Shanghai",
) -> dict[str, Any]:
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(timezone_name)
    sessions: list[dict[str, str]] = []
    max_close_utc: datetime | None = None
    if frame is not None:
        for _, row in frame.iterrows():
            raw = dict(row)
            session_date = _parse_date(_row_value(raw, "trade_date", "日期"))
            if session_date is None:
                continue
            open_local = datetime(
                session_date.year,
                session_date.month,
                session_date.day,
                open_hour,
                open_minute,
                tzinfo=tz,
            )
            close_local = datetime(
                session_date.year,
                session_date.month,
                session_date.day,
                close_hour,
                close_minute,
                tzinfo=tz,
            )
            close_utc = close_local.astimezone(UTC)
            if max_close_utc is None or close_utc > max_close_utc:
                max_close_utc = close_utc
            if close_utc <= _as_utc(cutoff_at):
                continue
            sessions.append(
                {
                    "date": session_date.isoformat(),
                    "trading_date": session_date.isoformat(),
                    "event_start": open_local.isoformat(),
                    "close_at": close_local.isoformat(),
                }
            )
    payload: dict[str, Any] = {
        "calendar_id": calendar_id,
        "timezone": timezone_name,
        "sessions": sessions,
    }
    if max_close_utc is not None:
        payload["official_coverage_end_at"] = max_close_utc.isoformat()
    return payload
