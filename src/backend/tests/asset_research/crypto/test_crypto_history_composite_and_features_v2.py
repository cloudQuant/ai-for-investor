"""Unit, contract, and adversarial tests for IT209-19 & IT209-20 (209D FR-09)."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.services.asset_research.model_artifacts import compute_term_forecast_head_spec_hash
from app.services.asset_research.plugins.crypto import (
    CRYPTO_COMPOSITE_SPOT_USD_V1,
    CRYPTO_SINGLE_VENUE_BINANCE_USDT,
    AuditedArchiveBar,
    CryptoPitUniverseRegistry,
    CryptoSourceLicensePolicy,
    CryptoTierBFeatureStore,
    CryptoUniverseGovernanceError,
    CryptoWarehouseBar,
    CryptoWarehousePitReader,
    ForwardOnlyFeatureAccessError,
    InMemoryOnchainMetricsAdapter,
    InMemoryOrderBookDepthAdapter,
    InMemoryWarehouseChunkSource,
    OnchainFlowObservation,
    OrderBookDepthObservation,
    PitTurnoverObservation,
    VenueBarInput,
    build_composite_spot_usd_series,
    build_tier_a_features,
    compute_composite_spot_usd_bar,
    points_from_composite_bars,
    points_from_single_venue_bars,
    run_per_key_crypto_history_audit,
    write_per_key_gap_audit_report,
)

HOUR_MS = 3_600_000


class _SyntheticAuditBackend:
    def __init__(
        self,
        bars_by_key: dict[tuple[str, str], Sequence[AuditedArchiveBar]],
        absent_by_key: dict[tuple[str, str], frozenset[int]],
    ) -> None:
        self._bars = bars_by_key
        self._absent = absent_by_key

    def fetch_bars(
        self,
        *,
        venue: str,
        table: str,
        symbol: str,
        start_open_ms: int,
        end_open_ms: int,
    ) -> Sequence[AuditedArchiveBar]:
        return [
            b
            for b in self._bars.get((table, symbol), ())
            if start_open_ms <= b.open_time_ms <= end_open_ms
        ]

    def evidenced_source_absent_open_times(
        self,
        *,
        venue: str,
        symbol: str,
        interval: str,
        start_open_ms: int,
        end_open_ms: int,
    ) -> frozenset[int]:
        return frozenset(
            t
            for t in self._absent.get((interval, symbol), frozenset())
            if start_open_ms <= t <= end_open_ms
        )


def _mk_warehouse_bar(
    *,
    venue: str = "BINANCE",
    symbol: str = "BTCUSDT",
    open_ms: int,
    close_price: float,
    volume: float = 120.0,
    taker_buy_base: float | None = 72.0,
    trade_count: int | None = 1500,
) -> CryptoWarehouseBar:
    return CryptoWarehouseBar(
        venue=venue,
        symbol=symbol,
        interval="1h",
        open_time_ms=open_ms,
        close_time_ms=open_ms + HOUR_MS - 1,
        open_price=close_price * 0.998,
        high_price=close_price * 1.004,
        low_price=close_price * 0.995,
        close_price=close_price,
        volume=volume,
        quote_volume=volume * close_price,
        trade_count=trade_count,
        taker_buy_base_volume=taker_buy_base,
        taker_buy_quote_volume=(taker_buy_base * close_price) if taker_buy_base else None,
    )


def test_per_key_gap_audit_classifies_head_middle_tail_and_never_fabricates_bars(
    tmp_path: Path,
) -> None:
    universe = CryptoPitUniverseRegistry.from_json_path()
    policy = CryptoSourceLicensePolicy.from_config_files()
    sol_spec = universe.get_asset("SOL")
    assert sol_spec is not None
    t0 = sol_spec.first_open_ms_by_interval["1h"]
    # Audit 8 hourly slots [t0 .. t0 + 7h] with cutoff at t0 + 8h:
    # t0: head unresolved
    # t0+1h, t0+2h: closed valid
    # t0+3h: source_absent (evidenced exchange maintenance)
    # t0+4h: archive_invalid_bar (empty close_price=None -> kept None, never fabricated!)
    # t0+5h, t0+6h: closed valid
    # t0+7h: tail unresolved
    bars = [
        AuditedArchiveBar(t0 + 1 * HOUR_MS, t0 + 2 * HOUR_MS - 1, 3.0, 3.2, 2.9, 3.1, 1000.0),
        AuditedArchiveBar(t0 + 2 * HOUR_MS, t0 + 3 * HOUR_MS - 1, 3.1, 3.3, 3.0, 3.2, 1100.0),
        AuditedArchiveBar(t0 + 4 * HOUR_MS, t0 + 5 * HOUR_MS - 1, 3.2, 3.3, 3.1, None, 0.0),
        AuditedArchiveBar(t0 + 5 * HOUR_MS, t0 + 6 * HOUR_MS - 1, 3.2, 3.4, 3.1, 3.3, 950.0),
        AuditedArchiveBar(t0 + 6 * HOUR_MS, t0 + 7 * HOUR_MS - 1, 3.3, 3.5, 3.2, 3.4, 980.0),
    ]
    backend = _SyntheticAuditBackend(
        bars_by_key={("CRYPTO_HOURLY_MARKET", "SOLUSDT"): bars},
        absent_by_key={("1h", "SOLUSDT"): frozenset({t0 + 3 * HOUR_MS})},
    )
    cutoff_dt = datetime.fromtimestamp((t0 + 8 * HOUR_MS) / 1000.0, tz=UTC)
    report = run_per_key_crypto_history_audit(
        universe=universe,
        license_policy=policy,
        backend=backend,
        audit_cutoff_at=cutoff_dt,
        intervals=("1h",),
        asset_codes=("SOL",),
    )
    assert report.fabricated_bars == 0
    assert len(report.pair_audits) == 1
    pa = report.pair_audits[0]
    assert pa.expected_bars == 8
    assert pa.closed_bars == 4
    assert pa.source_absent_bars == 1
    assert pa.archive_invalid_bars == 1
    assert pa.unresolved_coverage_bars == 2
    assert pa.head_gap_bars == 1
    assert pa.middle_gap_bars == 2
    assert pa.tail_gap_bars == 1
    assert (
        pa.closed_bars
        + pa.source_absent_bars
        + pa.archive_invalid_bars
        + pa.unresolved_coverage_bars
        == pa.expected_bars
    )

    out_json = write_per_key_gap_audit_report(report, tmp_path / "gap_audit.json")
    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert loaded["fabricated_bars"] == 0
    assert loaded["report_sha256"] == report.report_sha256


def test_license_gate_blocks_unapproved_or_research_only_sources_for_training() -> None:
    policy = CryptoSourceLicensePolicy.from_config_files()

    # Approved archive source passes both HISTORICAL_TRAINING and PUBLIC_RESEARCH
    ok_verdict = policy.require_authorized(
        source_id="binance_public_spot_archive",
        as_of_at="2024-06-01T00:00:00Z",
        purposes=("HISTORICAL_TRAINING", "PUBLIC_RESEARCH"),
    )
    assert ok_verdict.authorized is True

    # akshare_crypto_okx is RESEARCH_ONLY (no HISTORICAL_TRAINING right) -> Fail-Closed
    with pytest.raises(CryptoUniverseGovernanceError) as exc_train:
        policy.require_authorized(
            source_id="akshare_crypto_okx",
            as_of_at="2026-09-01T00:00:00Z",
            purposes=("HISTORICAL_TRAINING", "PUBLIC_RESEARCH"),
        )
    assert exc_train.value.reason_code == "CRYPTO.TRAINING_USE_NOT_AUTHORIZED"

    # Unregistered third-party scraper source -> Fail-Closed
    with pytest.raises(CryptoUniverseGovernanceError) as exc_unreg:
        policy.require_authorized(
            source_id="unlicensed_scraped_exchange_feed",
            as_of_at="2024-06-01T00:00:00Z",
        )
    assert exc_unreg.value.reason_code == "CRYPTO.SOURCE_LICENSE_UNAPPROVED"


def test_pit_universe_visibility_covers_delisted_and_migrated_tokens_without_lookahead() -> None:
    universe = CryptoPitUniverseRegistry.from_json_path()

    # 1. Nov 2021: LUNA, FTT, MATIC, FTM, EOS are alive and liquid; POL and S do not exist
    nov_2021 = {m.asset_code: m for m in universe.visible_members_at("2021-11-02T00:00:00Z")}
    assert {"BTC", "ETH", "SOL", "LUNA", "FTT", "MATIC", "FTM", "EOS"}.issubset(nov_2021.keys())
    assert "POL" not in nov_2021
    assert "S" not in nov_2021

    # 2. Sep 5, 2024: LUNA & FTT delisted long ago; MATIC delisting/migration announced
    sep_5_2024 = {m.asset_code: m for m in universe.visible_members_at("2024-09-05T12:00:00Z")}
    assert "LUNA" not in sep_5_2024
    assert "FTT" not in sep_5_2024
    assert "MATIC" in sep_5_2024
    assert sep_5_2024["MATIC"].delisting_announced_at_cutoff is True
    assert sep_5_2024["MATIC"].migration_transition_active is True
    assert "POL" not in sep_5_2024

    # 3. Sep 11, 2024 (during MATIC->POL spot suspension window): neither MATIC nor POL active
    sep_11_2024 = {m.asset_code: m for m in universe.visible_members_at("2024-09-11T12:00:00Z")}
    assert "MATIC" not in sep_11_2024
    assert "POL" not in sep_11_2024

    # 4. Oct 20, 2024: POL active with predecessor lineage MATIC; MATIC retired
    oct_20_2024 = {m.asset_code: m for m in universe.visible_members_at("2024-10-20T12:00:00Z")}
    assert "POL" in oct_20_2024
    assert oct_20_2024["POL"].predecessor_asset == "MATIC"
    assert "MATIC" not in oct_20_2024

    # 5. Passing a future turnover vintage into a 2021 query is rejected Fail-Closed
    future_obs = PitTurnoverObservation(
        snapshot_id="lookahead-2026",
        as_of_utc=datetime(2026, 8, 1, tzinfo=UTC),
        vintage_available_at=datetime(2026, 8, 1, 0, 5, tzinfo=UTC),
        rolling_30d_usd_turnover={"BTC": 9e10},
    )
    with pytest.raises(CryptoUniverseGovernanceError) as exc_la:
        universe.visible_members_at("2021-11-02T00:00:00Z", turnover_observation=future_obs)
    assert exc_la.value.reason_code == "CRYPTO.UNIVERSE_LOOKAHEAD_REJECTED"


@pytest.mark.asyncio
async def test_warehouse_pit_reader_streams_beyond_1000_limit_with_taker_buy_and_pit_gate() -> None:
    base_ms = 1_700_000_400_000  # aligned to hour
    rows = []
    # 2,450 closed hourly bars + 1 unclosed bar opening 30m before cutoff + 1 future bar
    for i in range(2452):
        open_ms = base_ms + i * HOUR_MS
        rows.append(
            {
                "_table": "CRYPTO_HOURLY_MARKET",
                "MARKET": "BINANCE",
                "SYMBOL": "BTCUSDT",
                "OPEN_TIME_MS": open_ms,
                "CLOSE_TIME_MS": open_ms + HOUR_MS - 1,
                "OPEN_PRICE": 40000.0 + i,
                "HIGH_PRICE": 40050.0 + i,
                "LOW_PRICE": 39950.0 + i,
                "CLOSE_PRICE": 40010.0 + i,
                "VOLUME": 100.0,
                "TURNOVER": 4_001_000.0,
                "TRADE_COUNT": 2500 + i,
                "TAKER_BUY_VOLUME": 58.5,
                "TAKER_BUY_TURNOVER": 2_340_585.0,
            }
        )
    # Cutoff sits 30 minutes into bar #2450, so bars [0..2449] (2,450 bars) are closed,
    # while bar #2450 (unclosed!) and bar #2451 (future) must be excluded.
    cutoff_ms = base_ms + 2450 * HOUR_MS + (HOUR_MS // 2)
    reader = CryptoWarehousePitReader(
        InMemoryWarehouseChunkSource(rows),
        chunk_size=350,
    )
    loaded = await reader.read_all_bars(
        venue="BINANCE",
        symbol="BTCUSDT",
        interval="1h",
        cutoff_at=cutoff_ms,
    )
    assert len(loaded) == 2450
    assert loaded[0].open_time_ms == base_ms
    assert loaded[-1].open_time_ms == base_ms + 2449 * HOUR_MS
    assert loaded[-1].taker_buy_base_volume == pytest.approx(58.5)
    assert loaded[-1].trade_count == 2500 + 2449


def test_composite_usd_vs_single_venue_usdt_isolation_outlier_outage_and_depeg() -> None:
    # 1. Physical isolation of head_spec_hash between the two frozen benchmark IDs
    hash_single = compute_term_forecast_head_spec_hash(
        asset_type="crypto",
        horizon_code="7d",
        primary_metric_code="crypto.spot_return_ratio",
        return_basis="spot_close",
        price_benchmark_id=CRYPTO_SINGLE_VENUE_BINANCE_USDT,
    )
    hash_composite = compute_term_forecast_head_spec_hash(
        asset_type="crypto",
        horizon_code="7d",
        primary_metric_code="crypto.spot_return_ratio",
        return_basis="spot_close",
        price_benchmark_id=CRYPTO_COMPOSITE_SPOT_USD_V1,
    )
    assert hash_single != hash_composite

    policy = CryptoSourceLicensePolicy.from_config_files()
    t_open = 1_720_000_800_000

    # 2. 3 venues: BINANCE (huge turnover -> capped at 0.70), OKX, COINBASE (bad +320 bps outlier)
    # Plus USDT depeg at 0.9920 (80 bps > 50 bps threshold)
    b_bar = _mk_warehouse_bar(venue="BINANCE", open_ms=t_open, close_price=60000.0)
    o_bar = _mk_warehouse_bar(venue="OKX", open_ms=t_open, close_price=60030.0)
    # USD median of BINANCE (60000*0.992=59520) and OKX (60030*0.992=59549.76) vs COINBASE 61500 (+327 bps)
    c_bar = _mk_warehouse_bar(venue="COINBASE", open_ms=t_open, close_price=61500.0)

    comp = compute_composite_spot_usd_bar(
        open_time_ms=t_open,
        step_ms=HOUR_MS,
        venue_inputs=(
            VenueBarInput(
                "BINANCE", "binance_public_spot_archive", "USDT", b_bar, 90_000_000_000.0
            ),
            VenueBarInput("OKX", "okx_public_spot_archive", "USDT", o_bar, 4_000_000_000.0),
            VenueBarInput(
                "COINBASE", "coinbase_public_spot_reference", "USD", c_bar, 8_000_000_000.0
            ),
        ),
        expected_venues=("BINANCE", "OKX", "COINBASE"),
        stablecoin_usd_rates={"USDT": 0.9920, "USDC": 1.0},
        license_policy=policy,
    )
    assert comp.status == "ACTIVE_MULTI_VENUE"
    assert comp.excluded_outlier_venues == ("COINBASE",)
    assert comp.active_venues == ("BINANCE", "OKX")
    # 90B vs 4B sqrt ratio is 300k vs 63.2k (~82.6%), must be capped to 0.70 / 0.30!
    assert comp.venue_weights["BINANCE"] == pytest.approx(0.70)
    assert comp.venue_weights["OKX"] == pytest.approx(0.30)
    assert comp.stablecoin_depeg_bps == pytest.approx(80.0)
    assert comp.stablecoin_depeg_active is True
    assert "CRYPTO.COMPOSITE_VENUE_OUTLIER_EXCLUDED" in comp.reason_codes
    assert "CRYPTO.STABLECOIN_DEPEG_ACTIVE" in comp.reason_codes
    expected_usd = 0.70 * (60000.0 * 0.9920) + 0.30 * (60030.0 * 0.9920)
    assert comp.close_usd == pytest.approx(expected_usd)

    # 3. Single-venue temporary outage (OKX missing at t_open + 1h)
    outage_bar = compute_composite_spot_usd_bar(
        open_time_ms=t_open + HOUR_MS,
        step_ms=HOUR_MS,
        venue_inputs=(
            VenueBarInput(
                "BINANCE", "binance_public_spot_archive", "USDT", b_bar, 90_000_000_000.0
            ),
        ),
        expected_venues=("BINANCE", "OKX"),
        stablecoin_usd_rates={"USDT": 1.0},
        license_policy=policy,
    )
    assert outage_bar.status == "DEGRADED_SINGLE_VENUE"
    assert outage_bar.degraded_single_venue is True
    assert outage_bar.missing_expected_venues == ("OKX",)
    assert "CRYPTO.COMPOSITE_DEGRADED_SINGLE_VENUE" in outage_bar.reason_codes


def test_tier_a_features_handle_intermediate_1h_gap_token_migration_outage_and_depeg() -> None:
    policy = CryptoSourceLicensePolicy.from_config_files()
    t0 = 1_726_200_000_000

    # Build 26 hours of 2-venue bars where:
    # - hour 24 (`anchor - 1h`) is missing (`source_absent` intermediate 1-hour gap!)
    # - hour 25 (`anchor`) has OKX outage + USDT depeg (0.9935 -> 65 bps)
    binance_bars: list[CryptoWarehouseBar] = []
    okx_bars: list[CryptoWarehouseBar] = []
    rates: dict[int, float] = {}
    for h in range(26):
        open_ms = t0 + h * HOUR_MS
        rates[open_ms] = 0.9935 if h == 25 else 1.0000
        if h == 24:
            # Intermediate 1-hour source_absent hole across venues
            continue
        px = 50000.0 * math.exp(0.002 * h)
        binance_bars.append(_mk_warehouse_bar(venue="BINANCE", open_ms=open_ms, close_price=px))
        if h != 25:
            # OKX temporarily drops out at hour 25
            okx_bars.append(
                _mk_warehouse_bar(venue="OKX", open_ms=open_ms, close_price=px * 1.0002)
            )

    comp_series = build_composite_spot_usd_series(
        bars_by_venue={"BINANCE": binance_bars, "OKX": okx_bars},
        source_id_by_venue={
            "BINANCE": "binance_public_spot_archive",
            "OKX": "okx_public_spot_archive",
        },
        quote_asset_by_venue={"BINANCE": "USDT", "OKX": "USDT"},
        turnover_30d_by_venue={"BINANCE": 50e9, "OKX": 25e9},
        usdt_usd_rate_by_open_ms=rates,
        step_ms=HOUR_MS,
        license_policy=policy,
    )
    pts = points_from_composite_bars(comp_series)
    cutoff_ms = t0 + 26 * HOUR_MS
    feat = build_tier_a_features(pts, cutoff_ms=cutoff_ms)

    # Intermediate 1h gap at hour 24 means exact 1h lag from hour 25 is None (not 2h jump!)
    assert feat.values["ret_1h_exact"] is None
    assert feat.values["ret_24h_exact"] is not None
    assert feat.values["has_gap_24h_flag"] == 1.0
    assert feat.values["missing_hours_24h"] == pytest.approx(1.0)
    assert "CRYPTO.INTERMEDIATE_BAR_GAP_DETECTED" in feat.reason_codes
    # Outage + depeg flags propagated cleanly into Tier-A features
    assert feat.values["composite_degraded_single_venue_flag"] == 1.0
    assert "CRYPTO.COMPOSITE_DEGRADED_SINGLE_VENUE" in feat.reason_codes
    assert feat.values["stablecoin_depeg_bps"] == pytest.approx(65.0)
    assert feat.values["stablecoin_depeg_active_flag"] == 1.0
    assert "CRYPTO.STABLECOIN_DEPEG_ACTIVE" in feat.reason_codes
    assert feat.values["taker_buy_ratio_24h"] == pytest.approx(72.0 / 120.0)

    # Token migration scenario (MATIC -> POL cutover at hour 20): pre-cutover bars isolated!
    cutover_ms = t0 + 20 * HOUR_MS
    raw_mix = [
        _mk_warehouse_bar(symbol="MATICUSDT", open_ms=t0 + h * HOUR_MS, close_price=0.40)
        for h in range(18)
    ] + [
        _mk_warehouse_bar(symbol="POLUSDT", open_ms=t0 + h * HOUR_MS, close_price=0.42)
        for h in range(20, 26)
    ]
    mig_feat = build_tier_a_features(
        points_from_single_venue_bars(raw_mix),
        cutoff_ms=cutoff_ms,
        benchmark_id=CRYPTO_SINGLE_VENUE_BINANCE_USDT,
        migration_cutover_open_ms=cutover_ms,
    )
    assert "CRYPTO.TOKEN_MIGRATION_WINDOW" in mig_feat.reason_codes
    assert mig_feat.values["hours_since_migration_cutover"] == pytest.approx(6.0)
    # 24h lag from hour 25 would land at hour 1 (pre-migration MATIC) -> must be None, not stitched!
    assert mig_feat.values["ret_24h_exact"] is None


def test_tier_b_forward_only_raises_in_backtest_and_serves_live_after_archive_start() -> None:
    archive_start = datetime(2026, 10, 1, 0, 0, tzinfo=UTC)
    depth_adapter = InMemoryOrderBookDepthAdapter(
        archive_started_at=archive_start,
        observations=(
            OrderBookDepthObservation(
                venue="BINANCE",
                symbol="BTCUSDT",
                captured_at=datetime(2026, 10, 2, 11, 58, tzinfo=UTC),
                best_bid=62000.0,
                best_ask=62012.4,
                bid_depth_usd_1pct=4_500_000.0,
                ask_depth_usd_1pct=3_500_000.0,
            ),
        ),
    )
    onchain_adapter = InMemoryOnchainMetricsAdapter(
        archive_started_at=archive_start,
        observations=(
            OnchainFlowObservation(
                asset_code="BTC",
                provider_id="glassnode_forward_archive",
                block_window_end_at=datetime(2026, 10, 2, 11, 0, tzinfo=UTC),
                vintage_available_at=datetime(2026, 10, 2, 11, 30, tzinfo=UTC),
                exchange_netflow_usd_24h=-125_000_000.0,
                active_addresses_24h=842_000,
            ),
        ),
    )
    store = CryptoTierBFeatureStore(
        depth_adapter=depth_adapter,
        onchain_adapter=onchain_adapter,
    )

    # 1. Reading FORWARD_ONLY in HISTORICAL_BACKTEST or WALK_FORWARD_OOF raises directly
    for forbidden_mode in ("HISTORICAL_BACKTEST", "WALK_FORWARD_OOF"):
        with pytest.raises(ForwardOnlyFeatureAccessError) as exc_bt:
            store.read_features(
                asset_code="BTC",
                symbol="BTCUSDT",
                cutoff_at="2026-10-02T12:00:00Z",
                execution_mode=forbidden_mode,
            )
        assert exc_bt.value.reason_code == "CRYPTO.FORWARD_ONLY_BACKTEST_FORBIDDEN"

    # 2. Reading even in FORWARD_SHADOW before archive_started_at raises directly
    with pytest.raises(ForwardOnlyFeatureAccessError) as exc_pre:
        store.read_features(
            asset_code="BTC",
            symbol="BTCUSDT",
            cutoff_at="2026-09-15T00:00:00Z",
            execution_mode="FORWARD_SHADOW",
        )
    assert exc_pre.value.reason_code == "CRYPTO.FORWARD_ONLY_PRE_ARCHIVE_CUTOFF"

    # 3. Reading in FORWARD_SHADOW after archive_started_at succeeds cleanly
    live_vec = store.read_features(
        asset_code="BTC",
        symbol="BTCUSDT",
        cutoff_at="2026-10-02T12:00:00Z",
        execution_mode="FORWARD_SHADOW",
    )
    assert live_vec.visibility_scope == "FORWARD_ONLY"
    assert live_vec.values["total_depth_usd_1pct"] == pytest.approx(8_000_000.0)
    assert live_vec.values["orderbook_imbalance_1pct"] == pytest.approx(
        (4_500_000.0 - 3_500_000.0) / 8_000_000.0
    )
    assert live_vec.values["onchain_exchange_netflow_usd_24h"] == pytest.approx(-125_000_000.0)
