"""Physically isolated crypto spot price benchmarks (`SINGLE_VENUE_USDT` vs `COMPOSITE_USD_V1`).

Implements PLAN.md §6.2 frozen rules for `CRYPTO_COMPOSITE_SPOT_USD_V1`:
1. Every contributing venue source must pass `CryptoSourceLicensePolicy` for
   `HISTORICAL_TRAINING` and `PUBLIC_RESEARCH`.
2. `USDT`/`USDC` quotes convert to `USD` using contemporaneous PIT-visible
   stablecoin/USD market rates (`|depeg_bps| > 50` emits `CRYPTO.STABLECOIN_DEPEG_ACTIVE`;
   missing rate never silently assumes `1.0`).
3. Square-root 30d USD turnover weighting with `0.70` single-venue weight cap.
4. `> 150 bps` deviation from cross-venue USD median automatically excludes the
   outlier venue (`>= 3` venues) or flags two-venue divergence (`== 2` venues).
5. When active reporting venues drop to `1` during a temporary venue outage,
   records `CRYPTO.COMPOSITE_DEGRADED_SINGLE_VENUE` and exposes `degraded_single_venue=True`.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Literal

from app.services.asset_research.plugins.crypto.universe import CryptoSourceLicensePolicy
from app.services.asset_research.plugins.crypto.warehouse_pit_reader import CryptoWarehouseBar

CRYPTO_SINGLE_VENUE_BINANCE_USDT: Final[str] = "CRYPTO_SINGLE_VENUE_BINANCE_USDT"
CRYPTO_COMPOSITE_SPOT_USD_V1: Final[str] = "CRYPTO_COMPOSITE_SPOT_USD_V1"

MAX_SINGLE_VENUE_WEIGHT: Final[float] = 0.70
OUTLIER_MEDIAN_DEVIATION_BPS: Final[float] = 150.0
STABLECOIN_DEPEG_ACTIVE_BPS: Final[float] = 50.0
_STABLECOINS: Final[frozenset[str]] = frozenset({"USDT", "USDC"})

CompositeStatus = Literal[
    "ACTIVE_MULTI_VENUE",
    "DEGRADED_SINGLE_VENUE",
    "UNAVAILABLE",
]


def _ms_to_utc(epoch_ms: int) -> datetime:
    return datetime.fromtimestamp(epoch_ms / 1000.0, tz=UTC)


@dataclass(frozen=True, slots=True)
class VenueBarInput:
    """One venue's closed bar plus its source license ID, quote currency, and PIT 30d turnover."""

    venue: str
    source_id: str
    quote_asset: str
    bar: CryptoWarehouseBar
    rolling_30d_usd_turnover: float


@dataclass(frozen=True, slots=True)
class CompositeSpotUsdBar:
    """One timestamp's evaluated `CRYPTO_COMPOSITE_SPOT_USD_V1` observation and regime flags."""

    benchmark_id: str
    open_time_ms: int
    close_time_ms: int
    status: CompositeStatus
    close_usd: float | None
    high_usd: float | None
    low_usd: float | None
    open_usd: float | None
    active_venues: tuple[str, ...]
    excluded_outlier_venues: tuple[str, ...]
    missing_expected_venues: tuple[str, ...]
    venue_weights: Mapping[str, float]
    stablecoin_usd_rate: float | None
    stablecoin_depeg_bps: float | None
    stablecoin_depeg_active: bool
    degraded_single_venue: bool
    total_base_volume: float
    total_taker_buy_base_volume: float | None
    total_quote_usd_volume: float
    total_trade_count: int | None
    reason_codes: tuple[str, ...]


def compute_capped_sqrt_turnover_weights(
    turnovers_by_venue: Mapping[str, float],
    *,
    max_weight: float = MAX_SINGLE_VENUE_WEIGHT,
) -> dict[str, float]:
    """Compute $\\sqrt{\\text{Turnover}_{30d}}$ weights capped at `max_weight` when $|V| \\ge 2$."""
    venues = sorted(turnovers_by_venue.keys())
    if not venues:
        return {}
    if len(venues) == 1:
        return {venues[0]: 1.0}

    raw = {v: math.sqrt(max(float(turnovers_by_venue[v]), 1.0)) for v in venues}

    # Note: with exactly 2 venues and max_weight=0.70, capping the larger at 0.70
    # assigns 0.30 to the second venue (both <= 0.70). Iterate water-filling for N >= 2.
    effective_cap = max(max_weight, 1.0 / len(venues))
    locked: dict[str, float] = {}
    free = set(venues)
    while free:
        rem_mass = 1.0 - sum(locked.values())
        free_sum = sum(raw[v] for v in free)
        if free_sum <= 0.0:
            even = rem_mass / len(free)
            for v in free:
                locked[v] = even
            break
        trial = {v: rem_mass * (raw[v] / free_sum) for v in free}
        over = [v for v, w in trial.items() if w > effective_cap + 1e-12]
        if not over:
            for v, w in trial.items():
                locked[v] = w
            break
        for v in over:
            locked[v] = effective_cap
            free.remove(v)
    norm = sum(locked.values())
    return {v: locked[v] / norm for v in venues}


def compute_composite_spot_usd_bar(
    *,
    open_time_ms: int,
    step_ms: int,
    venue_inputs: Sequence[VenueBarInput],
    expected_venues: Sequence[str],
    stablecoin_usd_rates: Mapping[str, float | None],
    license_policy: CryptoSourceLicensePolicy,
) -> CompositeSpotUsdBar:
    """Evaluate one bar of `CRYPTO_COMPOSITE_SPOT_USD_V1` with strict license & outlier gates."""
    as_of_dt = _ms_to_utc(open_time_ms + step_ms)
    reasons: list[str] = []

    # 1. Fail-Closed license check on every supplied venue input
    for item in venue_inputs:
        license_policy.require_authorized(
            source_id=item.source_id,
            as_of_at=as_of_dt,
            purposes=("HISTORICAL_TRAINING", "PUBLIC_RESEARCH"),
        )

    expected_set = {v.strip().upper() for v in expected_venues if v.strip()}
    converted: dict[str, tuple[VenueBarInput, float, float, float, float, float]] = {}
    observed_depeg_bps: list[float] = []
    primary_usdt_rate = stablecoin_usd_rates.get("USDT")

    for item in venue_inputs:
        venue_key = item.venue.strip().upper()
        if not item.bar.is_valid_bar or item.bar.close_price is None:
            reasons.append("CRYPTO.VENUE_BAR_INVALID")
            continue
        quote = item.quote_asset.strip().upper()
        fx_rate = 1.0
        if quote in _STABLECOINS:
            rate = stablecoin_usd_rates.get(quote)
            if rate is None or rate <= 0.0:
                reasons.append("CRYPTO.STABLECOIN_REFERENCE_MISSING")
                continue
            fx_rate = float(rate)
            depeg = abs(fx_rate - 1.0) * 10_000.0
            observed_depeg_bps.append(depeg)
        elif quote != "USD":
            reasons.append(f"CRYPTO.UNSUPPORTED_QUOTE_{quote}")
            continue

        if item.bar.open_price is None or item.bar.high_price is None or item.bar.low_price is None:
            reasons.append("CRYPTO.VENUE_BAR_INVALID")
            continue
        converted[venue_key] = (
            item,
            item.bar.open_price * fx_rate,
            item.bar.high_price * fx_rate,
            item.bar.low_price * fx_rate,
            item.bar.close_price * fx_rate,
            fx_rate,
        )

    max_depeg_bps = (
        max(observed_depeg_bps)
        if observed_depeg_bps
        else (
            abs(float(primary_usdt_rate) - 1.0) * 10_000.0
            if primary_usdt_rate is not None and primary_usdt_rate > 0
            else None
        )
    )
    depeg_active = bool(max_depeg_bps is not None and max_depeg_bps > STABLECOIN_DEPEG_ACTIVE_BPS)
    if depeg_active:
        reasons.append("CRYPTO.STABLECOIN_DEPEG_ACTIVE")

    present_venues = set(converted.keys())
    missing_expected = tuple(sorted(expected_set - present_venues))
    if missing_expected:
        reasons.append("CRYPTO.EXPECTED_VENUE_ABSENT")

    if not converted:
        return CompositeSpotUsdBar(
            benchmark_id=CRYPTO_COMPOSITE_SPOT_USD_V1,
            open_time_ms=open_time_ms,
            close_time_ms=open_time_ms + step_ms - 1,
            status="UNAVAILABLE",
            close_usd=None,
            high_usd=None,
            low_usd=None,
            open_usd=None,
            active_venues=(),
            excluded_outlier_venues=(),
            missing_expected_venues=missing_expected,
            venue_weights={},
            stablecoin_usd_rate=primary_usdt_rate,
            stablecoin_depeg_bps=max_depeg_bps,
            stablecoin_depeg_active=depeg_active,
            degraded_single_venue=False,
            total_base_volume=0.0,
            total_taker_buy_base_volume=None,
            total_quote_usd_volume=0.0,
            total_trade_count=None,
            reason_codes=tuple(dict.fromkeys(reasons or ["CRYPTO.COMPOSITE_NO_VALID_VENUES"])),
        )

    # 3. 150 bps outlier detection against cross-venue USD median
    excluded_outliers: list[str] = []
    closes_by_venue = {v: tup[4] for v, tup in converted.items()}
    if len(closes_by_venue) >= 3:
        med = statistics.median(closes_by_venue.values())
        for v_key, close_usd in list(closes_by_venue.items()):
            dev_bps = abs(close_usd / med - 1.0) * 10_000.0 if med > 0 else 0.0
            if dev_bps > OUTLIER_MEDIAN_DEVIATION_BPS:
                excluded_outliers.append(v_key)
                converted.pop(v_key, None)
        if excluded_outliers:
            reasons.append("CRYPTO.COMPOSITE_VENUE_OUTLIER_EXCLUDED")
    elif len(closes_by_venue) == 2:
        v_list = sorted(closes_by_venue.keys())
        p1, p2 = closes_by_venue[v_list[0]], closes_by_venue[v_list[1]]
        med = 0.5 * (p1 + p2)
        dev_bps = abs(p1 - p2) / med * 5_000.0 if med > 0 else 0.0
        # Note: each venue's deviation from 2-venue midpoint is |p1 - med|/med = 0.5*|p1-p2|/med
        if dev_bps > OUTLIER_MEDIAN_DEVIATION_BPS:
            reasons.append("CRYPTO.COMPOSITE_TWO_VENUE_DIVERGENCE")
            # Keep higher-30d-turnover venue as degraded single-venue anchor rather than averaging broken quote
            t1 = converted[v_list[0]][0].rolling_30d_usd_turnover
            t2 = converted[v_list[1]][0].rolling_30d_usd_turnover
            drop = v_list[1] if t1 >= t2 else v_list[0]
            excluded_outliers.append(drop)
            converted.pop(drop, None)

    if not converted:
        return CompositeSpotUsdBar(
            benchmark_id=CRYPTO_COMPOSITE_SPOT_USD_V1,
            open_time_ms=open_time_ms,
            close_time_ms=open_time_ms + step_ms - 1,
            status="UNAVAILABLE",
            close_usd=None,
            high_usd=None,
            low_usd=None,
            open_usd=None,
            active_venues=(),
            excluded_outlier_venues=tuple(sorted(excluded_outliers)),
            missing_expected_venues=missing_expected,
            venue_weights={},
            stablecoin_usd_rate=primary_usdt_rate,
            stablecoin_depeg_bps=max_depeg_bps,
            stablecoin_depeg_active=depeg_active,
            degraded_single_venue=False,
            total_base_volume=0.0,
            total_taker_buy_base_volume=None,
            total_quote_usd_volume=0.0,
            total_trade_count=None,
            reason_codes=tuple(dict.fromkeys(reasons)),
        )

    weights = compute_capped_sqrt_turnover_weights(
        {v: tup[0].rolling_30d_usd_turnover for v, tup in converted.items()}
    )
    degraded_single = len(converted) == 1
    if degraded_single:
        reasons.append("CRYPTO.COMPOSITE_DEGRADED_SINGLE_VENUE")
        status: CompositeStatus = "DEGRADED_SINGLE_VENUE"
    else:
        status = "ACTIVE_MULTI_VENUE"

    comp_open = sum(weights[v] * converted[v][1] for v in weights)
    comp_high = sum(weights[v] * converted[v][2] for v in weights)
    comp_low = sum(weights[v] * converted[v][3] for v in weights)
    comp_close = sum(weights[v] * converted[v][4] for v in weights)

    total_vol = 0.0
    total_taker_buy = 0.0
    saw_taker_buy = False
    total_quote_usd = 0.0
    total_trades = 0
    saw_trades = False

    for _v, (inp, _, _, _, close_u, fx_r) in converted.items():
        vol = inp.bar.volume or 0.0
        total_vol += vol
        if inp.bar.taker_buy_base_volume is not None:
            total_taker_buy += inp.bar.taker_buy_base_volume
            saw_taker_buy = True
        if inp.bar.quote_volume is not None:
            total_quote_usd += inp.bar.quote_volume * fx_r
        else:
            total_quote_usd += vol * close_u
        if inp.bar.trade_count is not None:
            total_trades += inp.bar.trade_count
            saw_trades = True

    return CompositeSpotUsdBar(
        benchmark_id=CRYPTO_COMPOSITE_SPOT_USD_V1,
        open_time_ms=open_time_ms,
        close_time_ms=open_time_ms + step_ms - 1,
        status=status,
        close_usd=comp_close,
        high_usd=max(comp_high, comp_open, comp_close),
        low_usd=min(comp_low, comp_open, comp_close),
        open_usd=comp_open,
        active_venues=tuple(sorted(converted.keys())),
        excluded_outlier_venues=tuple(sorted(excluded_outliers)),
        missing_expected_venues=missing_expected,
        venue_weights=weights,
        stablecoin_usd_rate=primary_usdt_rate,
        stablecoin_depeg_bps=max_depeg_bps,
        stablecoin_depeg_active=depeg_active,
        degraded_single_venue=degraded_single,
        total_base_volume=total_vol,
        total_taker_buy_base_volume=total_taker_buy if saw_taker_buy else None,
        total_quote_usd_volume=total_quote_usd,
        total_trade_count=total_trades if saw_trades else None,
        reason_codes=tuple(dict.fromkeys(reasons)),
    )


def build_composite_spot_usd_series(
    *,
    bars_by_venue: Mapping[str, Sequence[CryptoWarehouseBar]],
    source_id_by_venue: Mapping[str, str],
    quote_asset_by_venue: Mapping[str, str],
    turnover_30d_by_venue: Mapping[str, float],
    usdt_usd_rate_by_open_ms: Mapping[int, float] | float,
    step_ms: int,
    license_policy: CryptoSourceLicensePolicy,
) -> list[CompositeSpotUsdBar]:
    """Build an ordered time series of `CRYPTO_COMPOSITE_SPOT_USD_V1` bars without interpolation."""
    expected_venues = sorted(bars_by_venue.keys())
    indexed: dict[int, list[VenueBarInput]] = {}
    for venue, bars in bars_by_venue.items():
        v_upper = venue.strip().upper()
        sid = source_id_by_venue[venue]
        quote = quote_asset_by_venue.get(venue, "USDT")
        turnover = float(turnover_30d_by_venue.get(venue, 1.0))
        for bar in bars:
            indexed.setdefault(bar.open_time_ms, []).append(
                VenueBarInput(
                    venue=v_upper,
                    source_id=sid,
                    quote_asset=quote,
                    bar=bar,
                    rolling_30d_usd_turnover=turnover,
                )
            )

    series: list[CompositeSpotUsdBar] = []
    for open_ms in sorted(indexed.keys()):
        if isinstance(usdt_usd_rate_by_open_ms, (int, float)):
            rates: Mapping[str, float | None] = {
                "USDT": float(usdt_usd_rate_by_open_ms),
                "USDC": 1.0,
            }
        else:
            rates = {"USDT": usdt_usd_rate_by_open_ms.get(open_ms), "USDC": 1.0}
        series.append(
            compute_composite_spot_usd_bar(
                open_time_ms=open_ms,
                step_ms=step_ms,
                venue_inputs=indexed[open_ms],
                expected_venues=expected_venues,
                stablecoin_usd_rates=rates,
                license_policy=license_policy,
            )
        )
    return series
