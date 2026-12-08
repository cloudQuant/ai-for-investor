#!/usr/bin/env python3
"""Run six Iteration 191/209 asset tasks and maturity scoring through a disposable schema.

This acceptance profile runs one deterministic fixture task for each public
asset type: bond, fund, futures, option, FX and crypto, verifies initial
immutable prediction and pending outcome creation, and then advances to
horizon maturity to verify ``SCORED`` outcomes and exact cost deductions.

The CLI entry point deliberately refuses shared schemas and accepts only a
disposable MySQL database named ``codex_iter191_six_asset_<suffix>`` with
``--confirm-disposable``.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy.engine import make_url

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "src" / "backend"
DISPOSABLE_DATABASE_RE = re.compile(r"^codex_iter191_six_asset_[A-Za-z0-9_]{1,48}$")
SOURCE_ID = "iter191-six-asset-fixture-source"
FIXTURE_VERSION = "iter209-six-asset-fixture-v2"
ASSET_TYPES = ("bond", "fund", "futures", "option", "fx", "crypto")
REQUIRED_TABLES = frozenset(
    {
        "alembic_version",
        "asset_analysis_reports",
        "asset_analysis_tasks",
        "asset_data_source_registry",
        "asset_instruments",
        "asset_signal_outcomes",
        "asset_signal_predictions",
        "asset_signal_runs",
        "asset_source_snapshots",
        "users",
    }
)
EXPECTED_OUTCOME_KINDS = {
    "bond": {
        "bond.executable_total_return",
        "bond.valuation_total_return",
        "bond.credit_event",
    },
    "fund": {"fund.etf_market_return", "fund.dealing_event"},
    "futures": {
        "futures.contract_pnl",
        "futures.roll_aware_pnl",
        "futures.close_avoided_loss",
    },
    "option": {
        "option.underlying_direction",
        "option.iv_direction",
        "option.exact_contract_net_profit",
        "option.close_avoided_loss",
    },
    "fx": {"fx.direction_pnl", "fx.action_utility", "fx.risk_path"},
    "crypto": {"crypto.spot_pnl", "crypto.benchmark_excess", "crypto.risk_path"},
}
EXPECTED_PRIMARY_SCORED_OUTCOMES = {
    "bond": "bond.executable_total_return",
    "fund": "fund.etf_market_return",
    "futures": "futures.contract_pnl",
    "option": "option.exact_contract_net_profit",
    "fx": "fx.direction_pnl",
    "crypto": "crypto.spot_pnl",
}


def validate_disposable_mysql_url(raw_url: str) -> str:
    """Return a safe disposable database name or reject the target."""
    url = make_url(raw_url)
    if url.get_backend_name() != "mysql":
        raise ValueError("six-asset fixture runner only accepts a MySQL database URL")
    database = url.database or ""
    if not DISPOSABLE_DATABASE_RE.fullmatch(database):
        raise ValueError(
            "six-asset fixture runner requires a disposable database named "
            "codex_iter191_six_asset_<suffix>"
        )
    return database


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url", required=True, help="Disposable MySQL schema URL"
    )
    parser.add_argument(
        "--confirm-disposable",
        action="store_true",
        help="Acknowledge that the target is an empty, disposable schema",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional new JSON evidence file; an existing file is never overwritten",
    )
    return parser.parse_args()


def _write_result(result: dict[str, Any], output: Path | None) -> None:
    payload = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
    print(payload)
    if output is None:
        return
    resolved = output.resolve()
    if resolved.exists():
        raise FileExistsError(
            f"refusing to overwrite existing evidence file: {resolved}"
        )
    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(payload + "\n", encoding="utf-8")


def _content_hash(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


async def _run_profile(
    database_url: str,
    *,
    require_alembic_table: bool = True,
) -> dict[str, Any]:
    """Seed, execute six asset tasks, and advance to maturity outcome scoring."""
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))

    from app.models.asset_research import (
        AssetAnalysisReport,
        AssetAnalysisTask,
        AssetDataSourceRegistry,
        AssetInstrument,
        AssetSignalOutcome,
        AssetSignalPrediction,
        AssetSignalRun,
        AssetSourceSnapshot,
    )
    from app.models.user import User
    from app.schemas.asset_research import (
        AssetAnalysisCreateRequest,
        BondIdentityDetails,
        CryptoProductIdentityDetails,
        FundIdentityDetails,
        FuturesIdentityDetails,
        FxIdentityDetails,
        InstrumentIdentity,
        OptionIdentityDetails,
        RawAssetSnapshot,
    )
    from app.services.asset_research.orchestrator import AssetResearchOrchestrator
    from app.services.asset_research.plugins.option.pricing import (
        OptionPricingInput,
        calculate_option_analytics,
    )
    from app.services.asset_research.task_runner import AssetResearchTaskRunner
    from sqlalchemy import func, inspect, select, text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    def identity_for(asset_type: str, *, anchor_at: datetime) -> InstrumentIdentity:
        common: dict[str, Any] = {
            "canonical_id": f"{asset_type}:fixture:iter191",
            "display_symbol": f"{asset_type.upper()}-FIXTURE",
            "name": f"Iteration 191 {asset_type} fixture",
            "venue": "FIXTURE",
            "currency": "USD",
            "timezone": "UTC",
            "identifier_type": "FIXTURE",
            "identifier_value": f"{asset_type}-fixture",
            "product_type": asset_type.upper(),
            "metadata_version": FIXTURE_VERSION,
        }
        if asset_type == "bond":
            return InstrumentIdentity(
                asset_type="bond",
                identity_level="PRODUCT",
                details=BondIdentityDetails(
                    bond_identity_kind="LISTING",
                    issuer_id="fixture-issuer",
                    maturity_date=(anchor_at + timedelta(days=365 * 4)).date(),
                    settlement_calendar_id="FIXTURE",
                ),
                **common,
            )
        if asset_type == "fund":
            return InstrumentIdentity(
                asset_type="fund",
                identity_level="PRODUCT",
                details=FundIdentityDetails(
                    fund_identity_kind="LISTING",
                    fund_id="fixture-fund",
                    share_class_id="fixture-share-class",
                    official_benchmark_id="fixture-benchmark",
                    nav_calendar_id="FIXTURE",
                ),
                **common,
            )
        if asset_type == "futures":
            return InstrumentIdentity(
                asset_type="futures",
                identity_level="CONTRACT",
                details=FuturesIdentityDetails(
                    product_code="FUT",
                    contract_month="fixture",
                    expiry_at=anchor_at + timedelta(days=120),
                    contract_multiplier=Decimal("300"),
                    trading_calendar_id="FIXTURE",
                ),
                **common,
            )
        if asset_type == "option":
            expiry_at = anchor_at + timedelta(days=120)
            return InstrumentIdentity(
                asset_type="option",
                identity_level="CONTRACT",
                details=OptionIdentityDetails(
                    option_contract_id="option-fixture",
                    exchange="FIXTURE",
                    underlying_instrument_id="fixture-underlying",
                    underlying_contract_id="fixture-underlying-contract",
                    expiry_at=expiry_at,
                    last_trade_at=expiry_at,
                    strike=Decimal("100"),
                    option_right="CALL",
                    exercise_style="EUROPEAN",
                    contract_multiplier=Decimal("100"),
                    settlement_type="CASH",
                    deliverable="100 cash units",
                    quote_unit="USD_PER_UNIT",
                    tick_size=Decimal("0.01"),
                    trading_calendar_id="FIXTURE",
                    automatic_exercise_rule="EXERCISE_IF_ITM",
                    position_limit_rule="FIXTURE_LIMIT_V1",
                    margin_rule_version="FIXTURE_MARGIN_V1",
                ),
                **common,
            )
        if asset_type == "fx":
            return InstrumentIdentity(
                asset_type="fx",
                identity_level="PRODUCT",
                details=FxIdentityDetails(
                    base_currency="EUR",
                    quote_currency="USD",
                    settlement_type="SPOT",
                    settlement_currency="USD",
                    calendar_id="FX",
                    price_convention="EUR_PER_USD",
                ),
                **common,
            )
        return InstrumentIdentity(
            asset_type="crypto",
            identity_level="PRODUCT",
            details=CryptoProductIdentityDetails(
                base_asset_id="btc",
                quote_asset_id="usd",
                market_type="SPOT",
                linear_or_inverse="NOT_APPLICABLE",
            ),
            **common,
        )

    def option_chain_fields(
        cutoff_at: datetime,
        *,
        first_expiry: datetime,
        underlying_price: float,
    ) -> dict[str, Any]:
        policy: dict[str, float | int | str] = {
            "version": FIXTURE_VERSION,
            "min_expiries": 2,
            "min_strikes_per_expiry": 3,
            "min_calendar_pairs": 2,
            "max_quote_age_seconds": 60.0,
            "max_underlying_lag_seconds": 60.0,
            "max_relative_spread": 0.10,
            "min_visible_size": 1.0,
            "min_volume": 1.0,
            "min_open_interest": 1.0,
            "parity_tolerance": 0.02,
            "static_arbitrage_tolerance": 1e-8,
        }
        records: list[dict[str, float | str]] = []
        for expiry_index, expiry_at in enumerate(
            (first_expiry, first_expiry + timedelta(days=90))
        ):
            time_to_expiry = (expiry_at - cutoff_at).total_seconds() / (
                365.0 * 24 * 60 * 60
            )
            for strike in (90.0, 100.0, 110.0):
                for option_right in ("CALL", "PUT"):
                    analytics = calculate_option_analytics(
                        OptionPricingInput(
                            model="BSM",
                            option_right=option_right,
                            underlying_price=underlying_price,
                            strike=strike,
                            time_to_expiry_years=time_to_expiry,
                            risk_free_rate=0.05,
                            dividend_yield=0.0,
                            volatility=0.20 + 0.03 * expiry_index,
                        )
                    )
                    if analytics.theoretical_value is None:
                        raise RuntimeError(
                            "fixture option pricing returned no theoretical value"
                        )
                    records.append(
                        {
                            "expiry_at": expiry_at.isoformat(),
                            "strike": strike,
                            "option_right": option_right,
                            "bid": analytics.theoretical_value * 0.995,
                            "ask": analytics.theoretical_value * 1.005,
                            "bid_size": 100.0,
                            "ask_size": 100.0,
                            "volume": 500.0,
                            "open_interest": 1000.0,
                            "quote_at": cutoff_at.isoformat(),
                        }
                    )
        return {
            "chain_quality_policy": policy,
            "underlying_quote_at": cutoff_at.isoformat(),
            "cost_snapshot": {
                "cost_model_version": FIXTURE_VERSION,
                "cost_source": "RESEARCH_ASSUMPTION",
                "commission_rate": 0.002,
                "exchange_fee_rate": 0.001,
                "entry_slippage_rate": 0.002,
                "exit_slippage_rate": 0.002,
                "funding_cost_rate": 0.001,
                "exercise_settlement_cost_rate": 0.001,
                "other_cost_rate": 0.001,
            },
            "chain": records,
        }

    def raw_for(
        identity: InstrumentIdentity,
        *,
        cutoff_at: datetime,
        is_matured: bool,
    ) -> RawAssetSnapshot:
        asset_type = identity.asset_type
        requirements = {
            "bond": ["price", "official_valuation", "curve", "cashflows"],
            "fund": ["official_nav", "benchmark"],
            "futures": ["price", "contract_calendar"],
            "option": ["price", "option_chain", "contract_terms"],
            "fx": ["price", "calendar", "price_convention"],
            "crypto": ["price", "venue"],
        }
        cost_envelope = {
            "cost_model_version": FIXTURE_VERSION,
            "cost_source": "RESEARCH_ASSUMPTION",
            "total_cost_rate": 0.001,
        }
        spot_price = 108.0 if is_matured else 104.0
        spot_bid = 107.9 if is_matured else 103.9
        spot_ask = 108.1 if is_matured else 104.1
        nav_value = 106.0 if is_matured else 103.0

        fields: dict[str, Any] = {
            "bond": {
                "bond": {
                    "maturity_date": (cutoff_at + timedelta(days=365 * 4))
                    .date()
                    .isoformat(),
                    "cashflows": [
                        {
                            "date": (cutoff_at + timedelta(days=365 * 4))
                            .date()
                            .isoformat(),
                            "amount": 100,
                        }
                    ],
                    "curve": "USD_GOVT_FIXTURE",
                    "benchmark": "FIXTURE_BOND_INDEX",
                    "cost_snapshot": cost_envelope,
                }
            },
            "fund": {
                "fund": {
                    "fund_type": "ETF",
                    "official_nav": nav_value,
                    "benchmark": "FIXTURE_BENCHMARK",
                    "fee_schedule": "fixture",
                    "holdings_as_of": (cutoff_at - timedelta(days=1))
                    .date()
                    .isoformat(),
                    "cost_snapshot": cost_envelope,
                }
            },
            "futures": {
                "futures": {
                    "contract_calendar": "FIXTURE",
                    "contract_terms": "fixture",
                    "cost_snapshot": cost_envelope,
                }
            },
            "fx": {
                "fx": {
                    "completed_bar": True,
                    "price_convention": "EUR_PER_USD",
                    "cost_snapshot": cost_envelope,
                }
            },
            "crypto": {
                "crypto": {
                    "venue_verified": True,
                    "depth_1pct": 1_000_000,
                    "cost_snapshot": cost_envelope,
                }
            },
        }
        snapshot: dict[str, Any] = {"price": spot_price}
        if asset_type == "bond":
            snapshot.update(
                {"official_valuation": spot_price, "bid": spot_bid, "ask": spot_ask}
            )
        if asset_type in {"futures", "option", "fx", "crypto"}:
            snapshot.update({"bid": spot_bid, "ask": spot_ask})
        if asset_type == "option":
            details = identity.details
            if not isinstance(details, OptionIdentityDetails):
                raise RuntimeError("option fixture identity lost its contract terms")
            underlying_price = 106.0 if is_matured else 100.0
            time_to_expiry = (details.expiry_at - cutoff_at).total_seconds() / (
                365.0 * 24 * 60 * 60
            )
            call_analytics = calculate_option_analytics(
                OptionPricingInput(
                    model="BSM",
                    option_right="CALL",
                    underlying_price=underlying_price,
                    strike=100.0,
                    time_to_expiry_years=time_to_expiry,
                    risk_free_rate=0.05,
                    dividend_yield=0.0,
                    volatility=0.22 if is_matured else 0.20,
                )
            )
            theo = float(call_analytics.theoretical_value or 5.90)
            fields["option"] = {
                "option": {
                    "contract_terms": "fixture",
                    "underlying_price": underlying_price,
                    "underlying_return_20": 0.08,
                    "underlying_kind": "SPOT",
                    "risk_free_rate": 0.05,
                    "dividend_yield": 0.0,
                    "implied_volatility": 0.22 if is_matured else 0.20,
                    **option_chain_fields(
                        cutoff_at,
                        first_expiry=details.expiry_at,
                        underlying_price=underlying_price,
                    ),
                }
            }
            snapshot.update(
                {
                    "price": round(theo, 4),
                    "bid": round(theo * 0.99, 4),
                    "ask": round(theo * 1.01, 4),
                    "quote_at": cutoff_at.isoformat(),
                }
            )

        calendar_id = "FX" if asset_type == "fx" else "FIXTURE"
        raw_payload: dict[str, Any] = {"snapshot": snapshot, **fields[asset_type]}
        if asset_type != "crypto":
            raw_payload["calendar"] = {
                "calendar_id": calendar_id,
                "sessions": [
                    (cutoff_at + timedelta(days=idx + 1, hours=4)).isoformat()
                    for idx in range(25)
                ],
            }
        if is_matured:
            raw_payload["outcomes"] = {
                "bond.credit_event": False,
                "fund.dealing_event": False,
                "fx.risk_path": False,
                "crypto.risk_path": False,
            }

        return RawAssetSnapshot(
            identity=identity,
            cutoff_at=cutoff_at,
            retrieved_at=cutoff_at,
            raw_schema_version=FIXTURE_VERSION,
            raw_fields=raw_payload,
            history_rows=[
                {
                    "date": (cutoff_at - timedelta(days=1)).date().isoformat(),
                    "close": 100.0,
                },
                {"date": cutoff_at.date().isoformat(), "close": spot_price},
            ],
            source_manifest={
                "source_id": SOURCE_ID,
                "provider": SOURCE_ID,
                "capabilities": requirements[asset_type],
                "point_in_time_status": "VERIFIED",
                "fixture_only": True,
            },
            license_tags=["FIXTURE_ONLY"],
            content_hash=_content_hash(
                FIXTURE_VERSION,
                identity.canonical_id,
                cutoff_at.isoformat(),
                "matured" if is_matured else "entry",
            ),
        )

    class SixAssetFixtureData:
        """Server-declared deterministic source used only by this disposable profile."""

        declared_source_ids = (SOURCE_ID,)

        def __init__(self, *, maturity_threshold: datetime) -> None:
            self.collection_count = 0
            self.maturity_threshold = maturity_threshold

        async def collect(
            self, identity: InstrumentIdentity, *, cutoff_at: datetime
        ) -> RawAssetSnapshot:
            self.collection_count += 1
            cutoff_utc = (
                cutoff_at
                if cutoff_at.tzinfo is not None
                else cutoff_at.replace(tzinfo=UTC)
            )
            return raw_for(
                identity,
                cutoff_at=cutoff_utc,
                is_matured=cutoff_utc >= self.maturity_threshold,
            )

    url_obj = make_url(database_url)
    backend_name = url_obj.get_backend_name()
    engine = create_async_engine(database_url, poolclass=NullPool, pool_pre_ping=True)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    started_at = datetime.now(UTC)
    try:
        async with engine.connect() as connection:
            table_names = await connection.run_sync(
                lambda sync_connection: set(inspect(sync_connection).get_table_names())
            )
            required = (
                REQUIRED_TABLES
                if require_alembic_table
                else (REQUIRED_TABLES - {"alembic_version"})
            )
            missing_tables = sorted(required - table_names)
            if missing_tables:
                raise RuntimeError(
                    "target schema is not migrated to the required head; missing tables: "
                    + ", ".join(missing_tables)
                )
            schema_revision = (
                (
                    await connection.execute(
                        text("SELECT version_num FROM alembic_version")
                    )
                ).scalar_one_or_none()
                if "alembic_version" in table_names
                else "orm-metadata-head"
            )
            if backend_name == "sqlite":
                db_version = (
                    await connection.execute(text("SELECT sqlite_version()"))
                ).scalar_one()
                vendor_label = "SQLite"
            else:
                db_version = (
                    await connection.execute(text("SELECT VERSION()"))
                ).scalar_one()
                vendor_label = "MySQL"

        anchor_at = datetime.now(UTC)
        maturity_cutoff = anchor_at + timedelta(days=30)
        data = SixAssetFixtureData(maturity_threshold=anchor_at + timedelta(days=15))

        async with session_maker() as db:
            existing_counts = {
                "tasks": int(
                    await db.scalar(select(func.count()).select_from(AssetAnalysisTask))
                    or 0
                ),
                "instruments": int(
                    await db.scalar(select(func.count()).select_from(AssetInstrument))
                    or 0
                ),
                "snapshots": int(
                    await db.scalar(
                        select(func.count()).select_from(AssetSourceSnapshot)
                    )
                    or 0
                ),
                "predictions": int(
                    await db.scalar(
                        select(func.count()).select_from(AssetSignalPrediction)
                    )
                    or 0
                ),
            }
            if any(existing_counts.values()):
                raise RuntimeError(
                    "target disposable schema is not empty for this acceptance profile: "
                    + json.dumps(existing_counts, sort_keys=True)
                )

            source = AssetDataSourceRegistry(
                source_id=SOURCE_ID,
                asset_types=list(ASSET_TYPES),
                jurisdictions=["GLOBAL"],
                license_status="RESEARCH_APPROVED",
                allowed_uses=["RESEARCH_ONLY"],
                redistribution_policy="NO_REDISTRIBUTION",
                derived_data_policy="ALLOWED",
                retention_policy=FIXTURE_VERSION,
                effective_from=datetime(2020, 1, 1, tzinfo=UTC),
                freshness_sla={},
                enabled=True,
            )
            user = User(
                username="iter191_six_asset_fixture",
                email="iter191-six-asset-fixture@example.test",
                hashed_password="fixture-not-a-secret",
            )
            db.add_all([source, user])
            await db.flush()

            service = AssetResearchOrchestrator(db, data_adapter=data)
            identities = {
                asset_type: identity_for(asset_type, anchor_at=anchor_at)
                for asset_type in ASSET_TYPES
            }
            for identity in identities.values():
                await service.persist_identity(
                    identity, valid_from=anchor_at - timedelta(days=1)
                )
            tasks = []
            for asset_type, identity in identities.items():
                tasks.append(
                    await service.create_pending(
                        user_id=user.id,
                        request=AssetAnalysisCreateRequest(
                            asset_type=asset_type,
                            canonical_id=identity.canonical_id,
                        ),
                    )
                )
            await db.commit()

        task_ids = [task.id for task in tasks]
        worker_concurrency = 1 if backend_name == "sqlite" else 3
        runner = AssetResearchTaskRunner(
            session_maker=session_maker,
            orchestrator_factory=lambda db: AssetResearchOrchestrator(
                db, data_adapter=data
            ),
            lease_seconds=60,
            max_batch=len(ASSET_TYPES),
            max_concurrency=worker_concurrency,
        )
        claimed_count = 0
        for _ in range(len(ASSET_TYPES) + 1):
            batch_claimed = await runner.run_due(now=datetime.now(UTC))
            if batch_claimed == 0:
                break
            claimed_count += batch_claimed

        # Advance to horizon maturity and score all due outcomes across the 6 assets.
        outcome_errors: dict[str, str] = {}
        async with session_maker() as db:
            eval_service = AssetResearchOrchestrator(db, data_adapter=data)
            scored_outcomes_count = await eval_service.evaluate_due_outcomes(
                cutoff_at=maturity_cutoff,
                errors=outcome_errors,
            )
            await db.commit()

        async with session_maker() as db:
            tasks = list(
                (
                    await db.execute(
                        select(AssetAnalysisTask)
                        .where(AssetAnalysisTask.id.in_(task_ids))
                        .order_by(AssetAnalysisTask.asset_type)
                    )
                ).scalars()
            )
            reports = list(
                (
                    await db.execute(
                        select(AssetAnalysisReport).where(
                            AssetAnalysisReport.task_id.in_(task_ids)
                        )
                    )
                ).scalars()
            )
            runs = list(
                (
                    await db.execute(
                        select(AssetSignalRun).where(
                            AssetSignalRun.task_id.in_(task_ids)
                        )
                    )
                ).scalars()
            )
            prediction_ids = [run.prediction_id for run in runs if run.prediction_id]
            predictions = list(
                (
                    await db.execute(
                        select(AssetSignalPrediction).where(
                            AssetSignalPrediction.id.in_(prediction_ids)
                        )
                    )
                ).scalars()
            )
            outcomes = list(
                (
                    await db.execute(
                        select(AssetSignalOutcome).where(
                            AssetSignalOutcome.prediction_id.in_(prediction_ids)
                        )
                    )
                ).scalars()
            )
            snapshots = list(
                (
                    await db.execute(
                        select(AssetSourceSnapshot).where(
                            AssetSourceSnapshot.canonical_id.in_(
                                [
                                    identity.canonical_id
                                    for identity in identities.values()
                                ]
                            )
                        )
                    )
                ).scalars()
            )

        task_by_id = {task.id: task for task in tasks}
        prediction_by_id = {prediction.id: prediction for prediction in predictions}
        reports_by_task = {report.task_id: report for report in reports}
        runs_by_task = {run.task_id: run for run in runs if run.task_id is not None}
        outcomes_by_prediction: dict[str, list[Any]] = defaultdict(list)
        for outcome in outcomes:
            outcomes_by_prediction[outcome.prediction_id].append(outcome)
        snapshots_by_asset: dict[str, list[Any]] = defaultdict(list)
        for snapshot in snapshots:
            snapshots_by_asset[snapshot.asset_type].append(snapshot)

        violations: list[str] = []
        if outcome_errors:
            violations.append(f"outcome_errors={outcome_errors}")
        if claimed_count != len(ASSET_TYPES):
            violations.append(
                f"claimed_count={claimed_count}, expected={len(ASSET_TYPES)}"
            )
        if len(task_by_id) != len(ASSET_TYPES):
            violations.append(
                f"task_count={len(task_by_id)}, expected={len(ASSET_TYPES)}"
            )
        if len(runs) != len(ASSET_TYPES):
            violations.append(f"run_count={len(runs)}, expected={len(ASSET_TYPES)}")
        if len(predictions) != len(ASSET_TYPES):
            violations.append(
                f"prediction_count={len(predictions)}, expected={len(ASSET_TYPES)}"
            )
        if len(reports) != len(ASSET_TYPES):
            violations.append(
                f"report_count={len(reports)}, expected={len(ASSET_TYPES)}"
            )
        # 6 entry snapshots + 6 maturity snapshots = 12 persisted snapshots
        if len(snapshots) != len(ASSET_TYPES) * 2:
            violations.append(
                f"snapshot_count={len(snapshots)}, expected={len(ASSET_TYPES) * 2}"
            )

        asset_summaries: list[dict[str, Any]] = []
        for asset_type in ASSET_TYPES:
            task = next((item for item in tasks if item.asset_type == asset_type), None)
            if task is None:
                violations.append(f"{asset_type}: missing task")
                continue
            if (
                task.status != "SUCCEEDED"
                or task.progress != 100
                or task.error_code is not None
            ):
                violations.append(
                    f"{asset_type}: task status={task.status}, progress={task.progress}, "
                    f"error={task.error_code}"
                )
            if task.completed_at is None or task.attempt_count != 1:
                violations.append(
                    f"{asset_type}: completed_at={task.completed_at}, "
                    f"attempt_count={task.attempt_count}"
                )
            if any(
                value is not None
                for value in (
                    task.lease_token,
                    task.lease_expires_at,
                    task.lease_heartbeat_at,
                )
            ):
                violations.append(f"{asset_type}: terminal task still holds a lease")

            report = reports_by_task.get(task.id)
            if (
                report is None
                or not report.rendered_markdown
                or not report.sections_json
            ):
                violations.append(f"{asset_type}: missing or empty report")
            run = runs_by_task.get(task.id)
            if run is None or run.status != "SUCCEEDED" or run.prediction_id is None:
                violations.append(
                    f"{asset_type}: missing successful run with prediction"
                )
                prediction = None
            else:
                prediction = prediction_by_id.get(run.prediction_id)

            primary_outcome_summary: dict[str, Any] = {}
            if prediction is None:
                violations.append(f"{asset_type}: missing immutable prediction")
                outcome_kinds: set[str] = set()
                published: dict[str, Any] = {}
            else:
                pred_outcomes = outcomes_by_prediction[prediction.id]
                outcome_kinds = {item.outcome_kind for item in pred_outcomes}
                published = dict(prediction.published_decision_json or {})
                cost_snap = dict(prediction.cost_snapshot_json or {})
                if cost_snap.get("cost_source") != "RESEARCH_ASSUMPTION":
                    violations.append(
                        f"{asset_type}: missing cost_source=RESEARCH_ASSUMPTION ({cost_snap})"
                    )
                if prediction.quality_status != "ELIGIBLE":
                    violations.append(
                        f"{asset_type}: fixture quality status={prediction.quality_status}, "
                        "expected=ELIGIBLE"
                    )
                if (
                    asset_type not in {"fx", "crypto"}
                    and prediction.actionability != "RESEARCH_ONLY"
                ):
                    violations.append(
                        f"{asset_type}: fixture actionability={prediction.actionability}, "
                        "expected=RESEARCH_ONLY"
                    )
                if asset_type in {"fx", "crypto"} and prediction.actionability not in {
                    "RESEARCH_ONLY",
                    "REGION_RESTRICTED",
                }:
                    violations.append(
                        f"{asset_type}: fixture actionability={prediction.actionability}, "
                        "expected=RESEARCH_ONLY|REGION_RESTRICTED"
                    )
                if prediction.actionability == "ACTIONABLE":
                    violations.append(
                        f"{asset_type}: fixture produced an actionable decision"
                    )
                if published.get("execution_disabled") is not True:
                    violations.append(
                        f"{asset_type}: publication did not disable execution"
                    )
                if published.get("actionability") == "ACTIONABLE":
                    violations.append(f"{asset_type}: published decision is actionable")
                if outcome_kinds != EXPECTED_OUTCOME_KINDS[asset_type]:
                    violations.append(
                        f"{asset_type}: outcome kinds={sorted(outcome_kinds)}, "
                        f"expected={sorted(EXPECTED_OUTCOME_KINDS[asset_type])}"
                    )

                expected_primary_kind = EXPECTED_PRIMARY_SCORED_OUTCOMES[asset_type]
                primary_row = next(
                    (
                        item
                        for item in pred_outcomes
                        if item.outcome_kind == expected_primary_kind
                    ),
                    None,
                )
                if primary_row is None:
                    violations.append(
                        f"{asset_type}: missing primary outcome {expected_primary_kind}"
                    )
                else:
                    if primary_row.status != "SCORED":
                        violations.append(
                            f"{asset_type}: primary outcome {expected_primary_kind} status={primary_row.status}, "
                            f"reasons={primary_row.reason_codes_json}"
                        )
                    elif (
                        primary_row.gross_return is None
                        or primary_row.net_return is None
                        or primary_row.total_cost is None
                        or primary_row.total_cost <= Decimal("0")
                        or abs(
                            (primary_row.gross_return - primary_row.total_cost)
                            - primary_row.net_return
                        )
                        > Decimal("1e-9")
                    ):
                        violations.append(
                            f"{asset_type}: invalid cost deduction on {expected_primary_kind}: "
                            f"gross={primary_row.gross_return}, cost={primary_row.total_cost}, "
                            f"net={primary_row.net_return}"
                        )
                    primary_outcome_summary = {
                        "outcome_kind": primary_row.outcome_kind,
                        "status": primary_row.status,
                        "gross_return": str(primary_row.gross_return),
                        "total_cost": str(primary_row.total_cost),
                        "net_return": str(primary_row.net_return),
                        "success_label": primary_row.success_label,
                    }

            asset_snaps = snapshots_by_asset.get(asset_type, [])
            if len(asset_snaps) != 2:
                violations.append(
                    f"{asset_type}: persisted snapshot count={len(asset_snaps)}, expected=2"
                )
                source_status = None
            else:
                source_status = (asset_snaps[0].source_manifest_json or {}).get(
                    "source_registry_status"
                )
                if source_status != "ACTIVE":
                    violations.append(
                        f"{asset_type}: source registry status={source_status}"
                    )

            asset_summaries.append(
                {
                    "asset_type": asset_type,
                    "task_status": task.status,
                    "run_status": run.status if run is not None else None,
                    "report_present": report is not None,
                    "prediction_actionability": prediction.actionability
                    if prediction
                    else None,
                    "published_recommendation": published.get("recommendation"),
                    "published_execution_disabled": published.get("execution_disabled"),
                    "outcome_kinds": sorted(outcome_kinds),
                    "primary_scored_outcome": primary_outcome_summary,
                    "source_registry_status": source_status,
                }
            )

        return {
            "iteration": 209,
            "profile": "SIX_ASSET_INTERACTIVE_TASK_AND_MATURITY_SCORING_FIXTURE",
            "passed": not violations,
            "violations": violations,
            "started_at": started_at.isoformat(),
            "completed_at": datetime.now(UTC).isoformat(),
            "timezone": "UTC",
            "database": {
                "vendor": vendor_label,
                "version": str(db_version),
                "schema_revision": str(schema_revision)
                if schema_revision is not None
                else None,
                "connection_pool": "NullPool",
                "disposable_schema": True,
            },
            "fixture": {
                "version": FIXTURE_VERSION,
                "source_id": SOURCE_ID,
                "source_mode": "in_memory_deterministic_fixture",
                "external_network_used": False,
                "market_data_used": False,
                "investment_advice": False,
                "execution_enabled": False,
            },
            "task_runner": {
                "asset_types": list(ASSET_TYPES),
                "claimed_count": claimed_count,
                "scored_outcomes_count": scored_outcomes_count,
                "worker_concurrency": 3,
                "source_collections": data.collection_count,
                "task_status_counts": dict(Counter(task.status for task in tasks)),
                "run_status_counts": dict(Counter(run.status for run in runs)),
                "outcome_status_counts": dict(
                    Counter(outcome.status for outcome in outcomes)
                ),
            },
            "records": {
                "tasks": len(tasks),
                "snapshots": len(snapshots),
                "predictions": len(predictions),
                "outcomes": len(outcomes),
                "reports": len(reports),
            },
            "assets": asset_summaries,
        }
    finally:
        await engine.dispose()


def main() -> int:
    args = _parse_args()
    try:
        validate_disposable_mysql_url(args.database_url)
        if not args.confirm_disposable:
            raise ValueError("--confirm-disposable is required")
        os.environ["DATABASE_URL"] = args.database_url
        os.environ["AI_CHAT_ENABLED"] = "false"
        result = asyncio.run(_run_profile(args.database_url))
        _write_result(result, args.output)
        if not result["passed"]:
            print(
                "six-asset fixture profile failed; inspect the JSON evidence above.",
                file=sys.stderr,
            )
            return 1
        return 0
    except Exception as exc:
        print(f"six-asset fixture profile could not run: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
