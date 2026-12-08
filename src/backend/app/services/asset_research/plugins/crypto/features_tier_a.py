"""Gap-aware Tier-A historical PIT feature builder for digital-asset forecasting (`IT209-20`).

Key invariants (PLAN.md §6.2 & FINAL_REVIEW.md §9):
1. Never treats two adjacent rows across a `source_absent` / `archive_invalid_bar`
   hole as a contiguous 1-hour interval. Exact-timestamp lookup is used for lag
   returns, while realized variance over gapped spans divides $(\\Delta \\ln P)^2$
   by actual elapsed hours $\\Delta h = (t_i - t_{i-1}) / 3{,}600{,}000$ and emits
   explicit gap flags (`has_gap_24h`, `missing_hours_24h`, `CRYPTO.INTERMEDIATE_BAR_GAP_DETECTED`).
2. Respects token-migration discontinuities (`MATIC -> POL`, `FTM -> S`): lookback
   never stitches raw prices across a migration cutover halt unless an authorized
   continuity series is explicitly supplied, emitting `CRYPTO.TOKEN_MIGRATION_WINDOW`.
3. Carries composite benchmark degradation (`composite_degraded_single_venue_flag`)
   and stablecoin depeg regime features (`stablecoin_depeg_bps`, `stablecoin_depeg_active_flag`),
   plus uncapped `taker_buy_base_volume` order-flow imbalance.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from app.services.asset_research.plugins.crypto.composite_price import (
    CRYPTO_COMPOSITE_SPOT_USD_V1,
    CRYPTO_SINGLE_VENUE_BINANCE_USDT,
    CompositeSpotUsdBar,
)
from app.services.asset_research.plugins.crypto.warehouse_pit_reader import CryptoWarehouseBar

HOUR_MS = 3_600_000
DAY_MS = 86_400_000


@dataclass(frozen=True, slots=True)
class TierAHourlyPoint:
    """Unified valid hourly observation from either composite USD or single-venue USDT baseline."""

    open_time_ms: int
    open_price: float
    high_price: float
    low_price: float
    close_price: float
    base_volume: float
    taker_buy_base_volume: float | None
    quote_volume: float
    trade_count: int | None
    degraded_single_venue: bool
    active_venue_count: int
    stablecoin_depeg_bps: float | None
    stablecoin_depeg_active: bool


@dataclass(frozen=True, slots=True)
class CryptoTierAFeatureVector:
    """PIT Tier-A feature payload with explicit gap, migration, benchmark, and depeg flags."""

    feature_tier: str
    benchmark_id: str
    cutoff_ms: int
    latest_bar_open_ms: int | None
    eligible_for_short_mid_model: bool
    values: dict[str, float | None]
    reason_codes: tuple[str, ...]


def points_from_composite_bars(
    bars: Sequence[CompositeSpotUsdBar],
) -> list[TierAHourlyPoint]:
    out: list[TierAHourlyPoint] = []
    for bar in bars:
        if (
            bar.status == "UNAVAILABLE"
            or bar.close_usd is None
            or bar.open_usd is None
            or bar.high_usd is None
            or bar.low_usd is None
            or bar.close_usd <= 0.0
        ):
            continue
        out.append(
            TierAHourlyPoint(
                open_time_ms=bar.open_time_ms,
                open_price=bar.open_usd,
                high_price=bar.high_usd,
                low_price=bar.low_usd,
                close_price=bar.close_usd,
                base_volume=bar.total_base_volume,
                taker_buy_base_volume=bar.total_taker_buy_base_volume,
                quote_volume=bar.total_quote_usd_volume,
                trade_count=bar.total_trade_count,
                degraded_single_venue=bar.degraded_single_venue,
                active_venue_count=len(bar.active_venues),
                stablecoin_depeg_bps=bar.stablecoin_depeg_bps,
                stablecoin_depeg_active=bar.stablecoin_depeg_active,
            )
        )
    out.sort(key=lambda p: p.open_time_ms)
    return out


def points_from_single_venue_bars(
    bars: Sequence[CryptoWarehouseBar],
    *,
    depeg_bps: float | None = None,
) -> list[TierAHourlyPoint]:
    out: list[TierAHourlyPoint] = []
    for bar in bars:
        if (
            not bar.is_valid_bar
            or bar.close_price is None
            or bar.open_price is None
            or bar.high_price is None
            or bar.low_price is None
        ):
            continue
        out.append(
            TierAHourlyPoint(
                open_time_ms=bar.open_time_ms,
                open_price=bar.open_price,
                high_price=bar.high_price,
                low_price=bar.low_price,
                close_price=bar.close_price,
                base_volume=bar.volume or 0.0,
                taker_buy_base_volume=bar.taker_buy_base_volume,
                quote_volume=bar.quote_volume or ((bar.volume or 0.0) * bar.close_price),
                trade_count=bar.trade_count,
                degraded_single_venue=True,
                active_venue_count=1,
                stablecoin_depeg_bps=depeg_bps,
                stablecoin_depeg_active=bool(depeg_bps is not None and depeg_bps > 50.0),
            )
        )
    out.sort(key=lambda p: p.open_time_ms)
    return out


def _time_scaled_har_rv(
    window_pts: Sequence[TierAHourlyPoint],
    *,
    expected_hours: int,
) -> tuple[float | None, int, int]:
    """Compute time-scaled hourly realized volatility $\\sqrt{24 \\cdot \\overline{r_h^2}}$ + gap stats."""
    if len(window_pts) < 2:
        return (None, max(0, expected_hours - len(window_pts)), 0)
    weighted_sq_sum = 0.0
    total_hours = 0.0
    gap_segments = 0
    missing_hours = 0
    for idx in range(1, len(window_pts)):
        prev_pt = window_pts[idx - 1]
        cur_pt = window_pts[idx]
        delta_ms = cur_pt.open_time_ms - prev_pt.open_time_ms
        if delta_ms <= 0:
            continue
        delta_hours = delta_ms / float(HOUR_MS)
        if delta_ms > HOUR_MS:
            gap_segments += 1
            missing_hours += int(round(delta_hours)) - 1
        log_ret = math.log(cur_pt.close_price / prev_pt.close_price)
        # Under Brownian scaling Var(r_{Δh}) = Δh * σ_1h^2 => per-hour variance estimate is r^2 / Δh
        per_hour_var = (log_ret * log_ret) / delta_hours
        weighted_sq_sum += per_hour_var
        total_hours += 1.0
    if total_hours <= 0.0:
        return (None, expected_hours, gap_segments)
    # Account for head/tail missing slots inside the fixed window
    observed_slots = len(window_pts)
    total_missing = max(missing_hours, max(0, expected_hours - observed_slots))
    daily_rv_vol = math.sqrt(24.0 * (weighted_sq_sum / total_hours))
    return (daily_rv_vol, total_missing, gap_segments)


def build_tier_a_features(
    points: Sequence[TierAHourlyPoint],
    *,
    cutoff_ms: int,
    benchmark_id: str = CRYPTO_COMPOSITE_SPOT_USD_V1,
    migration_cutover_open_ms: int | None = None,
    min_required_24h_coverage: float = 0.75,
) -> CryptoTierAFeatureVector:
    """Build gap-aware, migration-aware Tier-A features strictly up to `cutoff_ms`."""
    reasons: list[str] = []
    # Only bars fully closed by cutoff_ms (open_time_ms + 1h <= cutoff_ms)
    pit_pts = [p for p in points if p.open_time_ms + HOUR_MS <= cutoff_ms]
    pit_pts.sort(key=lambda p: p.open_time_ms)

    hours_since_migration: float | None = None
    if migration_cutover_open_ms is not None:
        if cutoff_ms >= migration_cutover_open_ms:
            # Isolate post-migration regime so pre-cutover prices are never mixed with new ticker
            before_count = len(pit_pts)
            pit_pts = [p for p in pit_pts if p.open_time_ms >= migration_cutover_open_ms]
            hours_since_migration = (cutoff_ms - migration_cutover_open_ms) / float(HOUR_MS)
            if before_count != len(pit_pts) or hours_since_migration < 24.0 * 30.0:
                reasons.append("CRYPTO.TOKEN_MIGRATION_WINDOW")

    if not pit_pts:
        reasons.append("COMMON.INSUFFICIENT_HISTORY_BARS")
        return CryptoTierAFeatureVector(
            feature_tier="TIER_A_HISTORICAL_PIT",
            benchmark_id=benchmark_id,
            cutoff_ms=cutoff_ms,
            latest_bar_open_ms=None,
            eligible_for_short_mid_model=False,
            values={"hours_since_migration_cutover": hours_since_migration},
            reason_codes=tuple(dict.fromkeys(reasons)),
        )

    latest = pit_pts[-1]
    by_open: dict[int, TierAHourlyPoint] = {p.open_time_ms: p for p in pit_pts}
    anchor_ms = latest.open_time_ms

    # Trailing tail staleness check relative to cutoff_ms
    tail_missing_hours = max(0, ((cutoff_ms - HOUR_MS) - anchor_ms) // HOUR_MS)
    if tail_missing_hours > 0:
        reasons.append("CRYPTO.TAIL_BAR_GAP_DETECTED")

    def _exact_lag_log_return(hours_back: int) -> float | None:
        ref = by_open.get(anchor_ms - hours_back * HOUR_MS)
        if ref is None or ref.close_price <= 0.0:
            return None
        return math.log(latest.close_price / ref.close_price)

    # Exact 1h return is None if anchor_ms - 1h is absent (never uses anchor - 2h as 1h!)
    ret_1h = _exact_lag_log_return(1)
    ret_24h = _exact_lag_log_return(24)
    ret_168h = _exact_lag_log_return(168)
    ret_720h = _exact_lag_log_return(720)

    win_24h = [p for p in pit_pts if p.open_time_ms > anchor_ms - 24 * HOUR_MS]
    win_168h = [p for p in pit_pts if p.open_time_ms > anchor_ms - 168 * HOUR_MS]
    win_720h = [p for p in pit_pts if p.open_time_ms > anchor_ms - 720 * HOUR_MS]

    har_rv_1d, missing_24h, gap_segs_24h = _time_scaled_har_rv(win_24h, expected_hours=24)
    har_rv_7d, missing_168h, _ = _time_scaled_har_rv(win_168h, expected_hours=168)
    har_rv_30d, _, _ = _time_scaled_har_rv(win_720h, expected_hours=720)

    missing_24h_total = missing_24h + int(tail_missing_hours)
    if gap_segs_24h > 0 or ret_1h is None:
        reasons.append("CRYPTO.INTERMEDIATE_BAR_GAP_DETECTED")

    cov_24h = min(1.0, len(win_24h) / 24.0)
    cov_168h = min(1.0, len(win_168h) / 168.0)

    # Parkinson range volatility over 7d valid hourly bars
    parkinson_sum = 0.0
    parkinson_n = 0
    for p in win_168h:
        if p.high_price >= p.low_price > 0.0:
            hl = math.log(p.high_price / p.low_price)
            parkinson_sum += hl * hl
            parkinson_n += 1
    parkinson_7d = (
        math.sqrt(24.0 * parkinson_sum / (4.0 * math.log(2.0) * parkinson_n))
        if parkinson_n >= 6
        else None
    )

    # Order-flow microstructure from uncapped TAKER_BUY_BASE_VOLUME & TRADE_COUNT
    vol_24h = sum(p.base_volume for p in win_24h)
    taker_pts = [p for p in win_24h if p.taker_buy_base_volume is not None]
    if vol_24h > 0.0 and len(taker_pts) == len(win_24h):
        buy_vol = sum(p.taker_buy_base_volume or 0.0 for p in taker_pts)
        taker_buy_ratio = buy_vol / vol_24h
        taker_buy_imbalance = (2.0 * buy_vol - vol_24h) / vol_24h
    else:
        taker_buy_ratio = None
        taker_buy_imbalance = None

    quote_24h = sum(p.quote_volume for p in win_24h)
    trade_pts = [p.trade_count for p in win_24h if p.trade_count is not None]
    total_trades_24h = sum(trade_pts) if len(trade_pts) == len(win_24h) else 0
    avg_trade_quote_24h = quote_24h / float(total_trades_24h) if total_trades_24h > 0 else None

    degraded_hours_24h = sum(1 for p in win_24h if p.degraded_single_venue)
    if latest.degraded_single_venue and benchmark_id == CRYPTO_COMPOSITE_SPOT_USD_V1:
        reasons.append("CRYPTO.COMPOSITE_DEGRADED_SINGLE_VENUE")
    if benchmark_id == CRYPTO_SINGLE_VENUE_BINANCE_USDT:
        reasons.append("CRYPTO.SINGLE_VENUE_USDT_BASELINE")
    if latest.stablecoin_depeg_active:
        reasons.append("CRYPTO.STABLECOIN_DEPEG_ACTIVE")

    eligible = (
        cov_24h >= min_required_24h_coverage and tail_missing_hours <= 2 and har_rv_1d is not None
    )
    if not eligible:
        reasons.append("CRYPTO.TIER_A_COVERAGE_BELOW_THRESHOLD")

    values: dict[str, float | None] = {
        "close_price": latest.close_price,
        "ret_1h_exact": ret_1h,
        "ret_24h_exact": ret_24h,
        "ret_168h_exact": ret_168h,
        "ret_720h_exact": ret_720h,
        "har_rv_1d": har_rv_1d,
        "har_rv_7d": har_rv_7d,
        "har_rv_30d": har_rv_30d,
        "parkinson_vol_7d": parkinson_7d,
        "observed_hour_coverage_24h": cov_24h,
        "observed_hour_coverage_168h": cov_168h,
        "missing_hours_24h": float(missing_24h_total),
        "missing_hours_168h": float(missing_168h),
        "has_gap_24h_flag": 1.0 if (gap_segs_24h > 0 or tail_missing_hours > 0) else 0.0,
        "taker_buy_ratio_24h": taker_buy_ratio,
        "taker_buy_imbalance_24h": taker_buy_imbalance,
        "quote_volume_24h": quote_24h,
        "avg_trade_quote_size_24h": avg_trade_quote_24h,
        "composite_degraded_single_venue_flag": 1.0 if latest.degraded_single_venue else 0.0,
        "composite_degraded_share_24h": (
            degraded_hours_24h / float(len(win_24h)) if win_24h else 1.0
        ),
        "composite_active_venue_count": float(latest.active_venue_count),
        "stablecoin_depeg_bps": latest.stablecoin_depeg_bps,
        "stablecoin_depeg_active_flag": 1.0 if latest.stablecoin_depeg_active else 0.0,
        "hours_since_migration_cutover": hours_since_migration,
    }
    return CryptoTierAFeatureVector(
        feature_tier="TIER_A_HISTORICAL_PIT",
        benchmark_id=benchmark_id,
        cutoff_ms=cutoff_ms,
        latest_bar_open_ms=anchor_ms,
        eligible_for_short_mid_model=eligible,
        values=values,
        reason_codes=tuple(dict.fromkeys(reasons)),
    )
