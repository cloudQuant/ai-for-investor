"""PIT-safe history extraction, cost parsing, and bucket sampling helpers for 6-horizon forecasts."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any

from app.schemas.asset_research import RawAssetSnapshot, ReferenceSeriesPoint
from app.services.asset_research.forecasting import MaturedBucketSample


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _float_num(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (int, float, str, Decimal)):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _dec_str(value: float | Decimal | None, places: str = "0.0000000001") -> Decimal | None:
    if value is None:
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not dec.is_finite():
        return None
    return dec.quantize(Decimal(places))


def _parse_iso_dt(raw: object) -> datetime | None:
    if isinstance(raw, datetime):
        return _as_utc(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            return _as_utc(datetime.fromisoformat(raw.strip().replace("Z", "+00:00")))
        except ValueError:
            return None
    return None


def parse_row_timestamps(
    row: Mapping[str, Any],
    *,
    cutoff_utc: datetime,
) -> tuple[datetime | None, datetime | None]:
    """Parse ``(observed_at, vintage_available_at)`` from a history row without post-cutoff leakage."""
    obs_dt = _parse_iso_dt(
        row.get("close_at")
        or row.get("observed_at")
        or row.get("session_close_at")
        or row.get("timestamp")
    )

    if obs_dt is None:
        date_raw = row.get("date") or row.get("trading_date") or row.get("as_of")
        parsed_date: date | None = None
        if isinstance(date_raw, datetime):
            obs_dt = _as_utc(date_raw)
        elif isinstance(date_raw, date):
            parsed_date = date_raw
        elif isinstance(date_raw, str) and date_raw.strip():
            try:
                parsed_date = date.fromisoformat(date_raw.strip()[:10])
            except ValueError:
                parsed_date = None
        if parsed_date is not None:
            if parsed_date > cutoff_utc.date():
                return datetime.combine(parsed_date, time(23, 59, 59), tzinfo=UTC), None
            if parsed_date == cutoff_utc.date():
                obs_dt = cutoff_utc
            else:
                obs_dt = datetime.combine(parsed_date, time(15, 0), tzinfo=UTC)

    avail_dt = _parse_iso_dt(row.get("vintage_available_at") or row.get("available_at"))
    return obs_dt, avail_dt


def _first_positive_price(row: Mapping[str, Any], price_keys: Sequence[str]) -> float | None:
    for key in price_keys:
        candidate = _float_num(row.get(key))
        if candidate is not None and candidate > 0:
            return candidate
    return None


def extract_pit_reference_points(
    *,
    history_rows: Sequence[Mapping[str, Any]],
    cutoff_at: datetime,
    price_keys: Sequence[str] = ("close", "price", "settlement", "dirty_price", "mid"),
    invert_reciprocal: bool = False,
    aux_extractors: Mapping[str, Callable[[Mapping[str, Any]], float | None]] | None = None,
) -> list[ReferenceSeriesPoint]:
    """Extract strictly PIT-legal ``ReferenceSeriesPoint`` items up to ``cutoff_at``."""
    cutoff_utc = _as_utc(cutoff_at)
    by_timestamp: dict[datetime, tuple[datetime, int, ReferenceSeriesPoint]] = {}

    for idx, row in enumerate(history_rows):
        if not isinstance(row, Mapping) or row.get("is_live") is True:
            continue
        obs_dt, avail_dt = parse_row_timestamps(row, cutoff_utc=cutoff_utc)
        if obs_dt is None or obs_dt > cutoff_utc:
            continue
        if avail_dt is not None and avail_dt > cutoff_utc:
            continue

        raw_val = _first_positive_price(row, price_keys)
        if raw_val is None:
            continue

        val = (1.0 / raw_val) if invert_reciprocal else raw_val
        raw_high = _float_num(row.get("high"))
        raw_low = _float_num(row.get("low"))
        high_v: float | None = None
        low_v: float | None = None
        if raw_high is not None and raw_low is not None and raw_high >= raw_low > 0:
            high_v = (1.0 / raw_low) if invert_reciprocal else raw_high
            low_v = (1.0 / raw_high) if invert_reciprocal else raw_low

        aux_vals: dict[str, float] = {}
        if aux_extractors:
            for aux_code, fn in aux_extractors.items():
                extracted = fn(row)
                if extracted is not None and math.isfinite(extracted):
                    aux_vals[aux_code] = float(extracted)

        vintage_seq = int(_float_num(row.get("vintage_seq")) or idx)
        effective_avail = avail_dt or obs_dt
        point = ReferenceSeriesPoint(
            observed_at=obs_dt,
            value=float(val),
            high=high_v,
            low=low_v,
            auxiliary_values=aux_vals,
            vintage_available_at=avail_dt,
        )
        prev = by_timestamp.get(obs_dt)
        if prev is None or (effective_avail, vintage_seq) >= (prev[0], prev[1]):
            by_timestamp[obs_dt] = (effective_avail, vintage_seq, point)

    return [by_timestamp[ts][2] for ts in sorted(by_timestamp)]


def extract_round_trip_cost_rate(snapshot: RawAssetSnapshot) -> tuple[float, bool]:
    """Return ``(cost_rate_assumed, has_explicit_cost)`` from frozen asset cost_snapshot."""
    asset_fields = snapshot.raw_fields.get(snapshot.identity.asset_type)
    if isinstance(asset_fields, Mapping):
        raw_cost = asset_fields.get("cost_snapshot")
        if isinstance(raw_cost, Mapping):
            for key in ("total_cost_rate", "cost_rate", "transaction_cost_rate"):
                rate = _float_num(raw_cost.get(key))
                if rate is not None and rate >= 0.0:
                    return float(rate), True
            if snapshot.identity.asset_type == "option":
                from app.services.asset_research.plugins.option.costs import (
                    parse_option_cost_snapshot,
                )

                quote = snapshot.raw_fields.get("snapshot")
                quote_map = quote if isinstance(quote, Mapping) else {}
                ask = _float_num(quote_map.get("ask") or quote_map.get("price"))
                mult = _float_num(
                    getattr(snapshot.identity.details, "contract_multiplier", None)
                    or asset_fields.get("multiplier")
                )
                parsed_opt, _ = parse_option_cost_snapshot(
                    raw_cost,
                    entry_ask=ask,
                    contract_multiplier=mult,
                )
                if parsed_opt is not None:
                    return float(parsed_opt.total_cost_rate), True
    return 0.0, False


def build_historical_horizon_samples(
    *,
    canonical_id: str,
    points: Sequence[ReferenceSeriesPoint],
    effective_calendar_days: float,
    calendar_days_per_session_day: float,
) -> list[MaturedBucketSample]:
    """Construct realized historical samples at the horizon step for active-bucket N_eff."""
    step_bars = max(
        1, int(round(effective_calendar_days / max(calendar_days_per_session_day, 0.25)))
    )
    if len(points) <= step_bars:
        return []
    samples: list[MaturedBucketSample] = []
    for idx in range(0, len(points) - step_bars):
        entry_pt = points[idx]
        exit_pt = points[idx + step_bars]
        if entry_pt.value <= 0:
            continue
        samples.append(
            MaturedBucketSample(
                canonical_id=canonical_id,
                as_of_at=entry_pt.observed_at,
                effective_calendar_days=max(effective_calendar_days, 1.0),
                residual=exit_pt.value / entry_pt.value - 1.0,
            )
        )
    return samples
