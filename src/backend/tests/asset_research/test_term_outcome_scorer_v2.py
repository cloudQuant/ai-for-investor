"""IT209-09 tests: historical maturity-anchored term outcome scoring & SCENARIO_CONE_ONLY denominators."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db.database import async_session_maker
from app.models.asset_forecast import AssetTermForecast, AssetTermMetricProjection
from app.models.asset_research import (
    AssetDataSourceRegistry,
    AssetSignalOutcome,
    AssetSignalPrediction,
    AssetSourceSnapshot,
)
from app.models.user import User
from app.schemas.asset_research import (
    BondIdentityDetails,
    CryptoProductIdentityDetails,
    FuturesIdentityDetails,
    InstrumentIdentity,
    OptionIdentityDetails,
    RawAssetSnapshot,
)
from app.services.asset_research.data import canonical_json_hash
from app.services.asset_research.orchestrator import AssetResearchOrchestrator
from app.services.asset_research.outcome_scheduler import (
    AssetResearchOutcomeRunner,
    list_due_term_maturity_targets,
)
from app.services.asset_research.outcomes import AssetOutcomeEvaluator
from app.services.asset_research.term_outcome_scorer import (
    TERM_DISTRIBUTION_EVALUATOR_VERSION,
    aggregate_term_distribution_scorecard,
)

_DAY0 = datetime(2026, 8, 20, 0, 0, tzinfo=UTC)
_DAY1 = datetime(2026, 8, 21, 0, 0, tzinfo=UTC)
_DAY7 = datetime(2026, 8, 27, 0, 0, tzinfo=UTC)
_DAY8 = datetime(2026, 8, 28, 12, 0, tzinfo=UTC)


def _utc(dt: datetime | None) -> datetime:
    assert dt is not None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _crypto_identity() -> InstrumentIdentity:
    return InstrumentIdentity(
        asset_type="crypto",
        identity_level="PRODUCT",
        canonical_id="crypto:BINANCE:BTCUSDT:USDT",
        display_symbol="BTCUSDT",
        name="BTC/USDT Spot",
        venue="BINANCE",
        currency="USDT",
        timezone="UTC",
        identifier_type="VENUE_SYMBOL",
        identifier_value="BTCUSDT",
        product_type="SPOT",
        metadata_version="it209-09-v1",
        details=CryptoProductIdentityDetails(
            base_asset_id="BTC",
            quote_asset_id="USDT",
            settlement_asset_id="USDT",
            market_type="SPOT",
            linear_or_inverse="NOT_APPLICABLE",
        ),
    )


def _futures_identity(expiry_at: datetime) -> InstrumentIdentity:
    return InstrumentIdentity(
        asset_type="futures",
        identity_level="CONTRACT",
        canonical_id="futures:CFFEX:IF2609:CNY",
        display_symbol="IF2609",
        name="IF2609",
        venue="CFFEX",
        currency="CNY",
        timezone="Asia/Shanghai",
        identifier_type="CONTRACT_CODE",
        identifier_value="IF2609",
        product_type="FUTURE",
        metadata_version="it209-09-v1",
        details=FuturesIdentityDetails(
            product_code="IF",
            contract_month="2609",
            expiry_at=expiry_at,
            contract_multiplier=Decimal("300"),
            trading_calendar_id="CFFEX",
        ),
    )


def _bond_identity() -> InstrumentIdentity:
    return InstrumentIdentity(
        asset_type="bond",
        identity_level="PRODUCT",
        canonical_id="bond:IB_CN:240011:CNY",
        display_symbol="240011.IB",
        name="24附息国债11",
        venue="IB_CN",
        currency="CNY",
        timezone="Asia/Shanghai",
        identifier_type="SECURITY_CODE",
        identifier_value="240011",
        product_type="TREASURY_BOND",
        metadata_version="it209-09-v1",
        details=BondIdentityDetails(
            bond_identity_kind="LISTING",
            issuer_id="CN_MOF",
            maturity_date=date(2034, 5, 15),
            settlement_calendar_id="IB_CN_BOND",
        ),
    )


def _option_identity(last_trade_at: datetime) -> InstrumentIdentity:
    return InstrumentIdentity(
        asset_type="option",
        identity_level="CONTRACT",
        canonical_id="option:SSE:10007501:CNY",
        display_symbol="10007501",
        name="50ETF购9月2500",
        venue="SSE",
        currency="CNY",
        timezone="Asia/Shanghai",
        identifier_type="CONTRACT_CODE",
        identifier_value="10007501",
        product_type="VANILLA_OPTION",
        metadata_version="it209-09-v1",
        details=OptionIdentityDetails(
            option_contract_id="10007501",
            exchange="SSE",
            underlying_instrument_id="fund:SSE:510050:CNY",
            underlying_contract_id="510050",
            expiry_at=last_trade_at,
            last_trade_at=last_trade_at,
            strike=Decimal("2.500"),
            option_right="CALL",
            exercise_style="EUROPEAN",
            contract_multiplier=Decimal("10000"),
            settlement_type="PHYSICAL",
            deliverable="510050",
            quote_unit="CNY_PER_SHARE",
            tick_size=Decimal("0.0001"),
            trading_calendar_id="SSE",
            automatic_exercise_rule="SSE_AUTO_EXERCISE_V1",
            position_limit_rule="SSE_STD_V1",
            margin_rule_version="SSE_MARGIN_V1",
        ),
    )


def _empty_decision(asset_type: str, canonical_id: str) -> dict:
    return {
        "asset_type": asset_type,
        "canonical_id": canonical_id,
        "identity_version": "it209-09-v1",
        "position_context": "UNKNOWN",
        "horizon_code": "7d",
        "horizon_spec": {"unit": "CALENDAR_DAY", "count": 7},
        "recommendation": "HOLD",
        "normalized_direction": "NEUTRAL",
        "trade_intent": "NONE",
        "actionability": "RESEARCH_ONLY",
        "confidence": None,
        "calibrated": False,
        "quality_status": "ELIGIBLE",
        "primary_head_code": None,
        "prediction_heads": [],
        "reason_codes": [],
        "invalidation_conditions": [],
        "risk_warnings": [],
        "execution_disabled": True,
    }


class _HistoricalByCutoffAdapter:
    """Historical PIT adapter that serves exact close by cutoff and forbids live Day-8 fetches."""

    declared_source_ids = ("it209-09-fixture",)

    def __init__(self, quotes_by_cutoff: dict[datetime, dict]) -> None:
        self.quotes_by_cutoff = quotes_by_cutoff
        self.requested_cutoffs: list[datetime] = []

    async def collect(
        self, identity: InstrumentIdentity, *, cutoff_at: datetime
    ) -> RawAssetSnapshot:
        utc_cutoff = _utc(cutoff_at)
        self.requested_cutoffs.append(utc_cutoff)
        if utc_cutoff not in self.quotes_by_cutoff:
            raise AssertionError(f"Unexpected non-maturity cutoff fetch: {utc_cutoff.isoformat()}")
        raw_fields = dict(self.quotes_by_cutoff[utc_cutoff])
        return RawAssetSnapshot(
            identity=identity,
            cutoff_at=utc_cutoff,
            retrieved_at=utc_cutoff,
            raw_schema_version="it209-09-v1",
            raw_fields=raw_fields,
            history_rows=[],
            source_manifest={
                "provider": "it209-09-fixture",
                "source_id": "it209-09-fixture",
                "license_status": "APPROVED",
            },
            license_tags=["APPROVED"],
            content_hash=canonical_json_hash(
                {"id": identity.canonical_id, "c": utc_cutoff.isoformat(), "f": raw_fields}
            ),
        )


async def _seed_user_and_source(db, *, asset_types: list[str]) -> User:
    suffix = uuid4().hex[:8]
    user = User(
        username=f"it209_09_{suffix}",
        email=f"it209-09-{suffix}@example.test",
        hashed_password="hash",
    )
    existing = await db.get(AssetDataSourceRegistry, "it209-09-fixture")
    if existing is None:
        db.add(
            AssetDataSourceRegistry(
                source_id="it209-09-fixture",
                asset_types=asset_types,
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
    else:
        existing.asset_types = sorted({*(existing.asset_types or []), *asset_types})
    db.add(user)
    await db.flush()
    return user


async def _seed_prediction_with_terms(
    db,
    *,
    user_id: str,
    identity: InstrumentIdentity,
    as_of_at: datetime,
    entry_fields: dict,
    terms: list[dict],
) -> AssetSignalPrediction:
    instrument = await AssetResearchOrchestrator(db).persist_identity(
        identity, valid_from=datetime(2025, 1, 1, tzinfo=UTC)
    )
    snap = AssetSourceSnapshot(
        instrument_id=instrument.id,
        asset_type=identity.asset_type,
        canonical_id=identity.canonical_id,
        identity_version=identity.metadata_version,
        cutoff_at=as_of_at,
        raw_schema_version="it209-09-v1",
        raw_fields_json={"fields": entry_fields, "history_rows": []},
        source_manifest_json={"source_id": "it209-09-fixture", "license_status": "APPROVED"},
        content_hash=canonical_json_hash({"id": uuid4().hex}),
        license_tags_json=["APPROVED"],
    )
    db.add(snap)
    await db.flush()
    decision = _empty_decision(identity.asset_type, identity.canonical_id)
    pred_hash = canonical_json_hash({"snap": snap.id, "u": user_id})
    prediction = AssetSignalPrediction(
        prediction_key=pred_hash,
        decision_input_hash=pred_hash,
        owner_scope="USER",
        user_id=user_id,
        instrument_id=instrument.id,
        asset_type=identity.asset_type,
        canonical_id=identity.canonical_id,
        identity_version=identity.metadata_version,
        as_of_at=as_of_at,
        horizon_code="7d",
        horizon_spec_json={"unit": "CALENDAR_DAY", "count": 7},
        position_context="UNKNOWN",
        candidate_decision_json=decision,
        published_decision_json=decision,
        actionability="RESEARCH_ONLY",
        quality_status="ELIGIBLE",
        quality_json={"status": "ELIGIBLE"},
        snapshot_id=snap.id,
        head_spec_set_hash=canonical_json_hash([]),
        feature_version="f1",
        policy_version="p1",
        model_version="m1",
        calibration_version="c1",
        capability_version="v1",
        compliance_policy_version="v1",
        cutoff_policy_version="v1",
        cost_snapshot_json={"cost_model_version": "v1", "total_cost_rate": 0.002},
    )
    db.add(prediction)
    await db.flush()
    for spec in terms:
        head_hash = canonical_json_hash({"c": identity.canonical_id, "h": spec["horizon_code"]})
        tf = AssetTermForecast(
            prediction_id=prediction.id,
            horizon_code=spec["horizon_code"],
            requested_horizon_code=spec["horizon_code"],
            effective_horizon_code=spec.get("effective_horizon_code", spec["horizon_code"]),
            maturity_at=spec["maturity_at"],
            maturity_reason=spec.get("maturity_reason", "HORIZON_REACHED"),
            primary_metric_code=spec["primary_metric_code"],
            unit="ratio",
            return_basis=spec.get("return_basis", "spot_close"),
            price_basis="spot_close",
            currency=identity.currency,
            base_reference_value=Decimal(str(spec["base_reference_value"])),
            cost_rate_assumed=Decimal(str(spec.get("cost_rate_assumed", "0.002"))),
            neutral_band_tau=Decimal(str(spec.get("neutral_band_tau", "0.005"))),
            up_probability=spec.get("up_probability"),
            flat_probability=spec.get("flat_probability"),
            down_probability=spec.get("down_probability"),
            gross_up_probability=spec.get("gross_up_probability"),
            return_quantiles_json=spec["return_quantiles_json"],
            price_quantiles_json={},
            disclosure_tier=spec["disclosure_tier"],
            head_spec_hash=head_hash,
            model_version="m1",
            calibration_version="c1",
            n_eff=Decimal(str(spec.get("n_eff", "40.0"))),
            reason_codes_json=spec.get("reason_codes", []),
        )
        db.add(tf)
        await db.flush()
        for aux in spec.get("aux_projections", []):
            db.add(
                AssetTermMetricProjection(
                    term_forecast_id=tf.id,
                    metric_code=aux["metric_code"],
                    unit=aux["unit"],
                    point_estimate=Decimal(str(aux["point_estimate"]))
                    if aux.get("point_estimate") is not None
                    else None,
                    quantiles_json=aux.get("quantiles_json", {}),
                    outcome_kind=aux["metric_code"],
                )
            )
        db.add(
            AssetSignalOutcome(
                prediction_id=prediction.id,
                outcome_kind=f"{identity.asset_type}.term_distribution",
                head_spec_hash=head_hash,
                horizon_code=spec["horizon_code"],
                evaluator_version=TERM_DISTRIBUTION_EVALUATOR_VERSION,
                status="PENDING",
                maturity_reason=spec.get("maturity_reason", "HORIZON_REACHED"),
                maturity_at=spec["maturity_at"],
                metrics_json={},
                reason_codes_json=[],
            )
        )
    await db.flush()
    return prediction


@pytest.mark.asyncio
async def test_delayed_day8_runner_fetches_exact_day1_and_day7_closes_with_empty_parent_heads() -> (
    None
):
    async with async_session_maker() as db:
        user = await _seed_user_and_source(db, asset_types=["crypto"])
        pred = await _seed_prediction_with_terms(
            db,
            user_id=str(user.id),
            identity=_crypto_identity(),
            as_of_at=_DAY0,
            entry_fields={"snapshot": {"price": 60000.0}, "crypto": {"stablecoin_depeg_bps": 1.0}},
            terms=[
                {
                    "horizon_code": "1d",
                    "maturity_at": _DAY1,
                    "primary_metric_code": "crypto.binance_usdt_spot_return_ratio",
                    "base_reference_value": "60000.0",
                    "up_probability": Decimal("0.55"),
                    "flat_probability": Decimal("0.20"),
                    "down_probability": Decimal("0.25"),
                    "gross_up_probability": Decimal("0.62"),
                    "return_quantiles_json": {
                        "p10": -0.04,
                        "p25": -0.01,
                        "p50": 0.01,
                        "p75": 0.035,
                        "p90": 0.06,
                    },
                    "disclosure_tier": "OOF_CALIBRATED",
                    "aux_projections": [
                        {
                            "metric_code": "crypto.stablecoin_depeg_bps",
                            "unit": "bps",
                            "point_estimate": "2.0",
                        }
                    ],
                },
                {
                    "horizon_code": "7d",
                    "maturity_at": _DAY7,
                    "primary_metric_code": "crypto.binance_usdt_spot_return_ratio",
                    "base_reference_value": "60000.0",
                    "up_probability": Decimal("0.30"),
                    "flat_probability": Decimal("0.15"),
                    "down_probability": Decimal("0.55"),
                    "gross_up_probability": Decimal("0.38"),
                    "return_quantiles_json": {
                        "p10": -0.10,
                        "p25": -0.06,
                        "p50": -0.02,
                        "p75": 0.02,
                        "p90": 0.07,
                    },
                    "disclosure_tier": "OOF_CALIBRATED",
                },
            ],
        )
        assert await list_due_term_maturity_targets(
            db, prediction_id=pred.id, evaluated_at=_DAY8
        ) == [_DAY1, _DAY7]
        await db.commit()
        prediction_id = pred.id

    adapter = _HistoricalByCutoffAdapter(
        {
            _DAY1: {
                "snapshot": {"price": 61800.0, "session_close_at": _DAY1.isoformat()},
                "crypto": {"stablecoin_depeg_bps": 3.5},
            },
            _DAY7: {
                "snapshot": {"price": 57000.0, "session_close_at": _DAY7.isoformat()},
                "crypto": {"stablecoin_depeg_bps": -2.0},
            },
        }
    )
    runner = AssetResearchOutcomeRunner(
        session_maker=async_session_maker,
        orchestrator_factory=lambda db: AssetResearchOrchestrator(db, data_adapter=adapter),
        lease_seconds=120,
        max_batch=10,
    )
    assert await runner.run_due(now=_DAY8) == 1
    assert adapter.requested_cutoffs == [_DAY1, _DAY7]

    async with async_session_maker() as db:
        rows = {
            row.horizon_code: row
            for row in (
                await db.execute(
                    select(AssetSignalOutcome).where(
                        AssetSignalOutcome.prediction_id == prediction_id
                    )
                )
            ).scalars()
        }

    assert rows["1d"].status == "SCORED"
    assert _utc(rows["1d"].entry_at) == _DAY0
    assert _utc(rows["1d"].maturity_at) == _DAY1
    assert _utc(rows["1d"].exit_at) == _DAY1
    assert _utc(rows["1d"].scored_at) == _DAY8
    assert rows["1d"].exit_price == Decimal("61800.0")
    assert rows["1d"].gross_return == Decimal("0.03")
    assert rows["1d"].net_return == Decimal("0.028")
    assert rows["1d"].metrics_json["actual_band_label"] == "UP"
    assert rows["1d"].metrics_json["exit_observed_at"] == _DAY1.isoformat()
    assert rows["1d"].metrics_json["scored_at"] == _DAY8.isoformat()
    assert rows["1d"].metrics_json["auxiliary_outcomes"][0]["actual_value"] == pytest.approx(3.5)

    assert rows["7d"].status == "SCORED"
    assert _utc(rows["7d"].maturity_at) == _DAY7
    assert _utc(rows["7d"].exit_at) == _DAY7
    assert _utc(rows["7d"].scored_at) == _DAY8
    assert rows["7d"].exit_price == Decimal("57000.0")
    assert rows["7d"].gross_return == Decimal("-0.05")
    assert rows["7d"].metrics_json["actual_band_label"] == "DOWN"
    assert rows["7d"].success_label is True

    assert await runner.run_due(now=_DAY8 + timedelta(hours=2)) == 0
    assert adapter.requested_cutoffs == [_DAY1, _DAY7]


@pytest.mark.asyncio
async def test_later_live_snapshot_never_pollutes_historical_maturity_when_called_directly() -> (
    None
):
    async with async_session_maker() as db:
        user = await _seed_user_and_source(db, asset_types=["crypto"])
        identity = _crypto_identity()
        pred = await _seed_prediction_with_terms(
            db,
            user_id=str(user.id),
            identity=identity,
            as_of_at=_DAY0,
            entry_fields={"snapshot": {"price": 100.0}},
            terms=[
                {
                    "horizon_code": "1d",
                    "maturity_at": _DAY1,
                    "primary_metric_code": "crypto.binance_usdt_spot_return_ratio",
                    "base_reference_value": "100.0",
                    "up_probability": Decimal("0.40"),
                    "flat_probability": Decimal("0.20"),
                    "down_probability": Decimal("0.40"),
                    "gross_up_probability": Decimal("0.50"),
                    "return_quantiles_json": {
                        "p10": -0.05,
                        "p25": -0.02,
                        "p50": 0.0,
                        "p75": 0.02,
                        "p90": 0.05,
                    },
                    "disclosure_tier": "OOF_CALIBRATED",
                }
            ],
        )
        evaluator = AssetOutcomeEvaluator(db)
        poison_live = RawAssetSnapshot(
            identity=identity,
            cutoff_at=_DAY1 + timedelta(hours=12),
            retrieved_at=_DAY1 + timedelta(hours=12),
            raw_schema_version="it209-09-v1",
            raw_fields={
                "snapshot": {
                    "price": 999.0,
                    "observed_at": (_DAY1 + timedelta(hours=12)).isoformat(),
                }
            },
            history_rows=[],
            source_manifest={"source_id": "it209-09-fixture", "license_status": "APPROVED"},
            license_tags=["APPROVED"],
            content_hash="c" * 64,
        )
        res_missing = await evaluator.score_term_distribution_outcomes(
            prediction_id=pred.id,
            observed_snapshot=poison_live,
            target_maturity_at=_DAY1,
            evaluated_at=_DAY1 + timedelta(hours=12),
        )
        assert res_missing[0].status == "PENDING"
        assert res_missing[0].exit_price is None

        with_exact_bar = poison_live.model_copy(
            update={
                "history_rows": [
                    {"date": "2026-08-21", "close_at": _DAY1.isoformat(), "close": 104.0}
                ]
            }
        )
        res_scored = await evaluator.score_term_distribution_outcomes(
            prediction_id=pred.id,
            observed_snapshot=with_exact_bar,
            target_maturity_at=_DAY1,
            evaluated_at=_DAY8,
        )
        assert res_scored[0].status == "SCORED"
        assert res_scored[0].exit_price == Decimal("104.0")
        assert _utc(res_scored[0].exit_at) == _DAY1


@pytest.mark.asyncio
async def test_multi_horizon_same_day_expiry_capped_fetches_once_and_deduplicates_scorecard() -> (
    None
):
    expiry_close = datetime(2026, 9, 18, 7, 0, tzinfo=UTC)
    async with async_session_maker() as db:
        user = await _seed_user_and_source(db, asset_types=["futures"])
        pred = await _seed_prediction_with_terms(
            db,
            user_id=str(user.id),
            identity=_futures_identity(expiry_close),
            as_of_at=_DAY0,
            entry_fields={"snapshot": {"settlement": 3500.0}},
            terms=[
                {
                    "horizon_code": h_code,
                    "effective_horizon_code": "29d",
                    "maturity_at": expiry_close,
                    "maturity_reason": "EXPIRY_CAPPED",
                    "primary_metric_code": "futures.contract_settlement_return_ratio",
                    "return_basis": "contract_settlement",
                    "base_reference_value": "3500.0",
                    "up_probability": Decimal("0.50"),
                    "flat_probability": Decimal("0.20"),
                    "down_probability": Decimal("0.30"),
                    "gross_up_probability": Decimal("0.60"),
                    "return_quantiles_json": {
                        "p10": -0.05,
                        "p25": -0.02,
                        "p50": 0.01,
                        "p75": 0.04,
                        "p90": 0.08,
                    },
                    "disclosure_tier": "OOF_CALIBRATED",
                }
                for h_code in ("90d", "180d", "365d")
            ],
        )
        adapter = _HistoricalByCutoffAdapter(
            {
                expiry_close: {
                    "snapshot": {"settlement": 3605.0, "settlement_at": expiry_close.isoformat()}
                }
            }
        )
        scored_n = await AssetResearchOrchestrator(db, data_adapter=adapter).evaluate_due_outcomes(
            cutoff_at=datetime(2026, 9, 19, 12, 0, tzinfo=UTC), prediction_ids=[pred.id]
        )
        assert scored_n == 3
        assert adapter.requested_cutoffs == [expiry_close]

        outcomes = list(
            (
                await db.execute(
                    select(AssetSignalOutcome).where(AssetSignalOutcome.prediction_id == pred.id)
                )
            ).scalars()
        )
        assert all(o.status == "SCORED" and o.maturity_reason == "EXPIRY_CAPPED" for o in outcomes)
        report = aggregate_term_distribution_scorecard(outcomes)
        assert (report.n_total_scored_rows, report.n_deduplicated_events) == (3, 1)
        assert (report.n_interval_scored, report.n_probability_scored) == (1, 1)


@pytest.mark.asyncio
async def test_scenario_cone_only_separates_interval_and_probability_denominators_and_aux_units() -> (
    None
):
    bond_mat_30d = datetime(2026, 9, 18, 9, 0, tzinfo=UTC)
    bond_mat_365d = datetime(2027, 8, 20, 9, 0, tzinfo=UTC)
    opt_expiry = datetime(2026, 9, 23, 7, 0, tzinfo=UTC)
    async with async_session_maker() as db:
        user = await _seed_user_and_source(db, asset_types=["bond", "option"])
        bond_pred = await _seed_prediction_with_terms(
            db,
            user_id=str(user.id),
            identity=_bond_identity(),
            as_of_at=_DAY0,
            entry_fields={"bond": {"dirty_price": 102.0, "yield_to_maturity": 0.0215}},
            terms=[
                {
                    "horizon_code": "30d",
                    "maturity_at": bond_mat_30d,
                    "primary_metric_code": "bond.dirty_total_return_ratio",
                    "return_basis": "dirty_total_return_equiv",
                    "base_reference_value": "102.0",
                    "cost_rate_assumed": "0.0005",
                    "neutral_band_tau": "0.001",
                    "up_probability": Decimal("0.50"),
                    "flat_probability": Decimal("0.30"),
                    "down_probability": Decimal("0.20"),
                    "gross_up_probability": Decimal("0.65"),
                    "return_quantiles_json": {
                        "p10": -0.01,
                        "p25": -0.003,
                        "p50": 0.002,
                        "p75": 0.008,
                        "p90": 0.015,
                    },
                    "disclosure_tier": "OOF_CALIBRATED",
                    "aux_projections": [
                        {
                            "metric_code": "bond.ytm_change_bps",
                            "unit": "bps",
                            "point_estimate": "-5.0",
                        }
                    ],
                },
                {
                    "horizon_code": "365d",
                    "maturity_at": bond_mat_365d,
                    "primary_metric_code": "bond.dirty_total_return_ratio",
                    "return_basis": "dirty_total_return_equiv",
                    "base_reference_value": "102.0",
                    "cost_rate_assumed": "0.0005",
                    "neutral_band_tau": "0.003",
                    "return_quantiles_json": {
                        "p10": -0.03,
                        "p25": -0.01,
                        "p50": 0.02,
                        "p75": 0.04,
                        "p90": 0.06,
                    },
                    "disclosure_tier": "SCENARIO_CONE_ONLY",
                    "n_eff": "4.0",
                },
            ],
        )
        opt_pred = await _seed_prediction_with_terms(
            db,
            user_id=str(user.id),
            identity=_option_identity(opt_expiry),
            as_of_at=_DAY0,
            entry_fields={
                "option": {"ask": 0.1200, "implied_volatility": 0.22, "underlying_price": 2.45}
            },
            terms=[
                {
                    "horizon_code": "90d",
                    "maturity_at": opt_expiry,
                    "maturity_reason": "EXPIRY_CAPPED",
                    "primary_metric_code": "option.contract_bounded_return_ratio",
                    "return_basis": "ask",
                    "base_reference_value": "0.1200",
                    "return_quantiles_json": {
                        "p10": -1.0,
                        "p25": -1.0,
                        "p50": -1.0,
                        "p75": -0.2,
                        "p90": 0.5,
                    },
                    "disclosure_tier": "SCENARIO_CONE_ONLY",
                    "n_eff": "5.0",
                    "aux_projections": [
                        {
                            "metric_code": "option.iv_change_vol_pts",
                            "unit": "vol_pts",
                            "point_estimate": "0.0",
                        },
                        {
                            "metric_code": "option.underlying_return_ratio",
                            "unit": "ratio",
                            "point_estimate": "0.01",
                        },
                    ],
                }
            ],
        )
        adapter = _HistoricalByCutoffAdapter(
            {
                bond_mat_30d: {
                    "bond": {
                        "dirty_price": 102.51,
                        "yield_to_maturity": 0.0209,
                        "session_close_at": bond_mat_30d.isoformat(),
                    }
                },
                bond_mat_365d: {
                    "bond": {
                        "dirty_price": 103.02,
                        "coupon_paid_in_window": 2.15,
                        "session_close_at": bond_mat_365d.isoformat(),
                    }
                },
                opt_expiry: {
                    "option": {
                        "official_settlement": 0.0,
                        "underlying_price": 2.40,
                        "settlement_at": opt_expiry.isoformat(),
                    }
                },
            }
        )
        assert (
            await AssetResearchOrchestrator(db, data_adapter=adapter).evaluate_due_outcomes(
                cutoff_at=datetime(2027, 8, 25, 0, 0, tzinfo=UTC),
                prediction_ids=[bond_pred.id, opt_pred.id],
            )
            == 3
        )

        all_outcomes = list(
            (
                await db.execute(
                    select(AssetSignalOutcome).where(
                        AssetSignalOutcome.prediction_id.in_([bond_pred.id, opt_pred.id])
                    )
                )
            ).scalars()
        )
        by_key = {(o.outcome_kind, o.horizon_code): o for o in all_outcomes}

        assert (
            by_key[("bond.term_distribution", "30d")].metrics_json["probability_metrics_applicable"]
            is True
        )
        assert by_key[("bond.term_distribution", "30d")].metrics_json["auxiliary_outcomes"][0][
            "actual_value"
        ] == pytest.approx(-6.0)

        bond_365d = by_key[("bond.term_distribution", "365d")]
        assert bond_365d.status == "SCORED"
        assert bond_365d.metrics_json["probability_metrics_applicable"] is False
        assert bond_365d.metrics_json["brier_score"] is None
        assert bond_365d.metrics_json["log_loss"] is None
        assert bond_365d.success_label is None
        assert bond_365d.metrics_json["in_p10_p90"] is True

        opt_90d = by_key[("option.term_distribution", "90d")]
        assert opt_90d.gross_return == Decimal("-1")
        aux_by_code = {a["metric_code"]: a for a in opt_90d.metrics_json["auxiliary_outcomes"]}
        assert aux_by_code["option.iv_change_vol_pts"]["status"] == "NOT_APPLICABLE"
        assert aux_by_code["option.underlying_return_ratio"]["status"] == "SCORED"

        agg = aggregate_term_distribution_scorecard(all_outcomes)
        assert (agg.n_interval_scored, agg.n_probability_scored) == (3, 1)


@pytest.mark.asyncio
async def test_missing_maturity_observation_stays_pending_in_grace_window_then_fails_closed() -> (
    None
):
    term_1d = [
        {
            "horizon_code": "1d",
            "maturity_at": _DAY1,
            "primary_metric_code": "crypto.binance_usdt_spot_return_ratio",
            "base_reference_value": "60000.0",
            "up_probability": Decimal("0.50"),
            "flat_probability": Decimal("0.25"),
            "down_probability": Decimal("0.25"),
            "gross_up_probability": Decimal("0.60"),
            "return_quantiles_json": {
                "p10": -0.05,
                "p25": -0.02,
                "p50": 0.01,
                "p75": 0.03,
                "p90": 0.06,
            },
            "disclosure_tier": "OOF_CALIBRATED",
        }
    ]
    async with async_session_maker() as db:
        user = await _seed_user_and_source(db, asset_types=["crypto"])
        pred_recover = await _seed_prediction_with_terms(
            db,
            user_id=str(user.id),
            identity=_crypto_identity(),
            as_of_at=_DAY0,
            entry_fields={"snapshot": {"price": 60000.0}},
            terms=term_1d,
        )
        pred_expire = await _seed_prediction_with_terms(
            db,
            user_id=str(user.id),
            identity=_crypto_identity(),
            as_of_at=_DAY0,
            entry_fields={"snapshot": {"price": 60000.0}},
            terms=term_1d,
        )
        await db.commit()
        recover_id, expire_id = pred_recover.id, pred_expire.id

    stale_adapter = _HistoricalByCutoffAdapter(
        {_DAY1: {"snapshot": {"price": 60000.0, "observed_at": _DAY0.isoformat()}}}
    )
    runner_stale = AssetResearchOutcomeRunner(
        session_maker=async_session_maker,
        orchestrator_factory=lambda db: AssetResearchOrchestrator(db, data_adapter=stale_adapter),
        lease_seconds=120,
        max_batch=10,
    )
    await runner_stale.run_due(now=_DAY1 + timedelta(hours=6))

    async with async_session_maker() as db:
        out_rec = (
            await db.execute(
                select(AssetSignalOutcome).where(AssetSignalOutcome.prediction_id == recover_id)
            )
        ).scalar_one()
        pred_rec = await db.get(AssetSignalPrediction, recover_id)
        assert out_rec.status == "PENDING"
        assert out_rec.reason_codes_json == ["COMMON.MATURITY_OBSERVATION_PENDING"]
        assert (
            pred_rec is not None
            and pred_rec.outcome_last_error_code == "MATURITY_OBSERVATION_PENDING"
        )

    arrived_adapter = _HistoricalByCutoffAdapter(
        {_DAY1: {"snapshot": {"price": 61200.0, "session_close_at": _DAY1.isoformat()}}}
    )
    async with async_session_maker() as db:
        assert (
            await AssetResearchOrchestrator(db, data_adapter=arrived_adapter).evaluate_due_outcomes(
                cutoff_at=_DAY1 + timedelta(hours=12), prediction_ids=[recover_id]
            )
            == 1
        )
        assert (
            await AssetResearchOrchestrator(db, data_adapter=stale_adapter).evaluate_due_outcomes(
                cutoff_at=_DAY1 + timedelta(hours=96), prediction_ids=[expire_id]
            )
            == 0
        )
        await db.commit()

    async with async_session_maker() as db:
        out_rec_final = (
            await db.execute(
                select(AssetSignalOutcome).where(AssetSignalOutcome.prediction_id == recover_id)
            )
        ).scalar_one()
        out_exp_final = (
            await db.execute(
                select(AssetSignalOutcome).where(AssetSignalOutcome.prediction_id == expire_id)
            )
        ).scalar_one()
        assert (out_rec_final.status, out_rec_final.exit_price) == ("SCORED", Decimal("61200.0"))
        assert (out_exp_final.status, out_exp_final.reason_codes_json) == (
            "UNSCORABLE",
            ["COMMON.MATURITY_OBSERVATION_MISSING"],
        )
