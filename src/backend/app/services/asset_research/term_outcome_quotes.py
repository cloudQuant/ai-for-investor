"""Point-in-time maturity observation & auxiliary projection extractors for term outcomes (IT209-09)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from app.models.asset_forecast import AssetTermForecast, AssetTermMetricProjection
from app.models.asset_research import AssetSignalOutcome
from app.schemas.asset_research import FxIdentityDetails, InstrumentIdentity, RawAssetSnapshot

TERM_DISTRIBUTION_EVALUATOR_VERSION = "term-outcome-evaluator-v2"
DEFAULT_MATURITY_GRACE_PERIOD = timedelta(hours=72)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _decimal(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _parse_dt(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return _as_utc(value)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return _as_utc(datetime.fromisoformat(value.strip().replace("Z", "+00:00")))
    except ValueError:
        return None


def _containers(fields: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    result: list[Mapping[str, Any]] = [fields]
    for key in (
        "snapshot",
        "market",
        "valuation",
        "stock",
        "bond",
        "fund",
        "futures",
        "option",
        "fx",
        "crypto",
    ):
        sub = fields.get(key)
        if isinstance(sub, Mapping):
            result.append(sub)
    return result


def _nested_decimal(fields: Mapping[str, Any], *names: str) -> Decimal | None:
    containers = _containers(fields)
    for name in names:
        for container in containers:
            val = _decimal(container.get(name))
            if val is not None:
                return val
    return None


def is_term_distribution_outcome(
    outcome: AssetSignalOutcome,
    forecast_by_horizon: Mapping[str, AssetTermForecast],
) -> bool:
    """Return True when ``outcome`` tracks an ``AssetTermForecast`` distribution row."""
    tf = forecast_by_horizon.get(outcome.horizon_code)
    if tf is None:
        return False
    return bool(
        outcome.outcome_kind.endswith(".term_distribution")
        or outcome.evaluator_version == TERM_DISTRIBUTION_EVALUATOR_VERSION
        or outcome.head_spec_hash == tf.head_spec_hash
    )


def _top_level_observation_ts(fields: Mapping[str, Any]) -> datetime | None:
    for container in _containers(fields):
        for ts_key in ("session_close_at", "settlement_at", "observed_at", "close_at"):
            ts = _parse_dt(container.get(ts_key))
            if ts is not None:
                return ts
    return None


def _matching_history_row(
    history_rows: Sequence[Mapping[str, Any]],
    *,
    target_utc: datetime,
) -> Mapping[str, Any] | None:
    target_date_iso = target_utc.date().isoformat()
    for row in reversed(history_rows):
        if not isinstance(row, Mapping):
            continue
        row_close_at = _parse_dt(row.get("close_at") or row.get("observed_at"))
        if row_close_at is not None:
            if row_close_at == target_utc:
                return row
            continue
        if str(row.get("date", ""))[:10] == target_date_iso:
            return row
    return None


def extract_maturity_observation_time(
    snapshot: RawAssetSnapshot,
    *,
    target_maturity_at: datetime,
) -> datetime | None:
    """Verify and return the business observation timestamp matching ``target_maturity_at``."""
    target = _as_utc(target_maturity_at)
    if _as_utc(snapshot.cutoff_at) < target:
        return None
    fields = snapshot.raw_fields or {}
    if fields.get("maturity_observation_missing") is True:
        return None
    for container in _containers(fields):
        if container.get("trading_halted") is True:
            return None

    top_ts = _top_level_observation_ts(fields)
    rescheduled_from = _parse_dt(fields.get("rescheduled_from_maturity_at"))
    if top_ts is not None:
        if top_ts == target:
            return top_ts
        if rescheduled_from is not None and rescheduled_from == target and top_ts > target:
            return top_ts

    hist_rows = [r for r in (snapshot.history_rows or []) if isinstance(r, Mapping)]
    matched_row = _matching_history_row(hist_rows, target_utc=target)
    if matched_row is not None:
        val = _decimal(
            matched_row.get("close")
            or matched_row.get("official_adj_nav")
            or matched_row.get("nav")
            or matched_row.get("settlement")
            or matched_row.get("dirty_price")
        )
        if val is not None:
            row_ts = _parse_dt(matched_row.get("close_at") or matched_row.get("observed_at"))
            return row_ts or target

    if _as_utc(snapshot.cutoff_at) == target and top_ts is None:
        non_hist_obs = [
            _as_utc(obs.observed_at)
            for key, obs in (snapshot.observations or {}).items()
            if not key.startswith("history:") and obs.observed_at is not None
        ]
        if non_hist_obs and max(non_hist_obs) < target:
            return None
        primary_val = _nested_decimal(
            fields,
            "official_settlement",
            "settlement",
            "dirty_price",
            "official_valuation",
            "official_adj_nav",
            "official_nav",
            "price",
            "close",
            "mid",
            "bid",
        )
        if primary_val is not None:
            return target
    return None


def _extract_primary_price(
    *,
    asset_type: str,
    fields: Mapping[str, Any],
    history_rows: Sequence[Mapping[str, Any]],
    target_at: datetime,
    is_entry: bool,
    identity: InstrumentIdentity,
    allow_top_level_fields: bool = True,
) -> tuple[Decimal, str] | None:
    """Extract the primary economic event level corresponding to the ratio return target."""
    target_utc = _as_utc(target_at)
    if allow_top_level_fields:
        if asset_type == "option":
            if is_entry:
                ask = _nested_decimal(fields, "ask", "price")
                return (ask, "ask") if ask is not None and ask > 0 else None
            expiry_at = getattr(identity.details, "expiry_at", None)
            last_trade_at = getattr(identity.details, "last_trade_at", None)
            end_candidates = [
                _as_utc(dt) for dt in (expiry_at, last_trade_at) if isinstance(dt, datetime)
            ]
            if end_candidates and target_utc >= min(end_candidates):
                settlement = _nested_decimal(fields, "official_settlement", "settlement")
                if settlement is not None and settlement >= 0:
                    return max(Decimal("0"), settlement), "official_settlement"
                return None
            bid = _nested_decimal(fields, "bid", "price")
            return (max(Decimal("0"), bid), "bid") if bid is not None and bid >= 0 else None

        if asset_type == "bond":
            dirty = _nested_decimal(
                fields, "dirty_price", "full_price", "official_valuation", "price"
            )
            if dirty is not None and dirty > 0:
                coupon = (
                    Decimal("0")
                    if is_entry
                    else (_nested_decimal(fields, "coupon_paid_in_window") or Decimal("0"))
                )
                return dirty + coupon, "dirty_total_return_equiv"

        if asset_type == "fund":
            nav = _nested_decimal(
                fields, "official_adj_nav", "adj_nav", "official_nav", "nav", "price"
            )
            if nav is not None and nav > 0:
                return nav, "official_adj_nav"

        if asset_type == "fx":
            mid = _nested_decimal(fields, "mid", "spot_mid", "price")
            if mid is None:
                bid = _nested_decimal(fields, "bid")
                ask = _nested_decimal(fields, "ask")
                if bid is not None and ask is not None and bid > 0 and ask >= bid:
                    mid = (bid + ask) / Decimal("2")
            if mid is not None and mid > 0:
                details = identity.details
                basis = (
                    f"spot_mid:{details.price_convention}"
                    if isinstance(details, FxIdentityDetails)
                    else "spot_mid"
                )
                return mid, basis

        if asset_type == "futures":
            settle = _nested_decimal(fields, "settlement", "settlement_price", "price", "close")
            if settle is not None and settle > 0:
                return settle, "contract_settlement"

        if asset_type == "stock":
            tr = _nested_decimal(fields, "total_return_hfq", "hfq_close")
            if tr is None:
                raw_c = _nested_decimal(fields, "raw_close", "price", "close")
                adj_f = _nested_decimal(fields, "adj_factor")
                cash_d = _nested_decimal(fields, "cash_dividend", "dividend")
                if raw_c is not None and raw_c > 0 and adj_f is not None and adj_f > 0:
                    tr = raw_c * adj_f
                elif raw_c is not None and raw_c > 0 and cash_d is not None and cash_d > 0:
                    tr = raw_c + cash_d
                else:
                    tr = raw_c
            if tr is not None and tr > 0:
                return tr, "total_return_hfq"

        generic = _nested_decimal(fields, "price", "close", "composite_mid", "mid")
        if generic is not None and generic > 0:
            return generic, "spot_close"

    matched_row = _matching_history_row(history_rows, target_utc=target_utc)
    if matched_row is not None:
        close_val = _decimal(
            matched_row.get("total_return_hfq")
            or matched_row.get("hfq_close")
            or matched_row.get("official_adj_nav")
            or matched_row.get("dirty_price")
            or matched_row.get("settlement")
            or matched_row.get("nav")
            or matched_row.get("close")
        )
        if close_val is not None and close_val > 0:
            return close_val, "history_close"
    return None


def _pinball_losses(actual: float, quantiles: Mapping[str, Any]) -> dict[str, float]:
    level_map = {"p10": 0.10, "p25": 0.25, "p50": 0.50, "p75": 0.75, "p90": 0.90}
    losses: dict[str, float] = {}
    for key, alpha in level_map.items():
        raw_q = quantiles.get(key)
        if raw_q is None or isinstance(raw_q, bool):
            continue
        try:
            q_val = float(raw_q)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(q_val):
            continue
        diff = actual - q_val
        losses[key] = float(alpha * diff if diff >= 0.0 else (alpha - 1.0) * diff)
    return losses


def _interval_hit(
    actual: float, quantiles: Mapping[str, Any], low_key: str, high_key: str
) -> bool | None:
    raw_low = quantiles.get(low_key)
    raw_high = quantiles.get(high_key)
    if (
        raw_low is None
        or raw_high is None
        or isinstance(raw_low, bool)
        or isinstance(raw_high, bool)
    ):
        return None
    try:
        low_v = float(raw_low)
        high_v = float(raw_high)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(low_v) and math.isfinite(high_v)):
        return None
    return bool(low_v <= actual <= high_v)


def _score_auxiliary_projection(
    projection: AssetTermMetricProjection,
    *,
    entry_fields: Mapping[str, Any],
    observed_fields: Mapping[str, Any],
    identity: InstrumentIdentity,
    exit_observed_at: datetime,
) -> dict[str, Any]:
    """Score one auxiliary metric projection in its own native unit (bps, vol_pts, ratio)."""
    code = projection.metric_code
    quantiles = projection.quantiles_json if isinstance(projection.quantiles_json, Mapping) else {}

    if code == "option.iv_change_vol_pts":
        last_trade = getattr(identity.details, "last_trade_at", None)
        if isinstance(last_trade, datetime) and _as_utc(exit_observed_at) >= _as_utc(last_trade):
            return {
                "metric_code": code,
                "unit": projection.unit,
                "status": "NOT_APPLICABLE",
                "reason_code": "OPTION.IV_EXPIRED_NOT_APPLICABLE",
            }
        entry_iv = _nested_decimal(entry_fields, "implied_volatility", "iv")
        exit_iv = _nested_decimal(observed_fields, "implied_volatility", "iv")
        actual_dec = (
            (exit_iv - entry_iv) * Decimal("100")
            if entry_iv is not None and exit_iv is not None
            else _nested_decimal(observed_fields, "iv_change_vol_pts")
        )
    elif code == "bond.ytm_change_bps":
        entry_ytm = _nested_decimal(entry_fields, "yield_to_maturity", "ytm")
        exit_ytm = _nested_decimal(observed_fields, "yield_to_maturity", "ytm")
        if entry_ytm is not None and exit_ytm is not None:
            scale = Decimal("10000") if abs(entry_ytm) < Decimal("0.5") else Decimal("100")
            actual_dec = (exit_ytm - entry_ytm) * scale
        else:
            actual_dec = _nested_decimal(observed_fields, "ytm_change_bps")
    elif code == "option.underlying_return_ratio":
        entry_u = _nested_decimal(entry_fields, "underlying_price", "underlying_close")
        exit_u = _nested_decimal(observed_fields, "underlying_price", "underlying_close")
        actual_dec = (
            (exit_u / entry_u - Decimal("1"))
            if entry_u is not None and exit_u is not None and entry_u > 0
            else _nested_decimal(observed_fields, "underlying_return_ratio")
        )
    elif code == "fund.etf_premium_discount_bps":
        actual_dec = _nested_decimal(
            observed_fields, "etf_premium_discount_bps", "premium_discount_bps"
        )
    elif code == "fund.etf_market_price_cny":
        actual_dec = _nested_decimal(
            observed_fields, "etf_market_price_cny", "market_price", "price"
        )
    elif code == "stock.excess_vs_index_ratio":
        actual_dec = _nested_decimal(observed_fields, "excess_vs_index_ratio")
        if actual_dec is None:
            entry_tr = _nested_decimal(entry_fields, "total_return_hfq", "hfq_close", "price")
            exit_tr = _nested_decimal(observed_fields, "total_return_hfq", "hfq_close", "price")
            entry_idx = _nested_decimal(entry_fields, "benchmark_level", "index_close")
            exit_idx = _nested_decimal(observed_fields, "benchmark_level", "index_close")
            if (
                entry_tr is not None
                and exit_tr is not None
                and entry_idx is not None
                and exit_idx is not None
                and entry_tr > 0
                and entry_idx > 0
            ):
                actual_dec = (exit_tr / entry_tr - Decimal("1")) - (
                    exit_idx / entry_idx - Decimal("1")
                )
    elif code == "crypto.stablecoin_depeg_bps":
        actual_dec = _nested_decimal(observed_fields, "stablecoin_depeg_bps", "depeg_bps")
    else:
        short_key = code.split(".", 1)[-1]
        actual_dec = _nested_decimal(observed_fields, code, short_key)

    if actual_dec is None:
        return {
            "metric_code": code,
            "unit": projection.unit,
            "status": "OBSERVATION_MISSING",
        }

    actual_f = float(actual_dec)
    point_est = float(projection.point_estimate) if projection.point_estimate is not None else None
    return {
        "metric_code": code,
        "unit": projection.unit,
        "status": "SCORED",
        "actual_value": actual_f,
        "point_estimate": point_est,
        "point_error": (actual_f - point_est) if point_est is not None else None,
        "abs_error": abs(actual_f - point_est) if point_est is not None else None,
        "in_p10_p90": _interval_hit(actual_f, quantiles, "p10", "p90"),
        "in_p25_p75": _interval_hit(actual_f, quantiles, "p25", "p75"),
    }
