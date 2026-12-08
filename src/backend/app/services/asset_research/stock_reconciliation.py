"""Structured legacy/new stock signal reconciliation & full-outer-join dual-write audit (IT209-13)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.middleware.metrics import record_asset_research_migration_reconciliation
from app.models.asset_forecast import AssetTermForecast
from app.models.asset_research import AssetSignalPrediction, AssetSourceSnapshot
from app.models.stock_signal import StockSignalPrediction
from app.services.asset_research.stock_dual_write import (
    map_legacy_owner_scope,
    normalize_stock_canonical_parts,
)

_SHANGHAI = ZoneInfo("Asia/Shanghai")


@dataclass(frozen=True, slots=True)
class ReconciliationRow:
    """One pair classified by semantic mapping, never by hash equality."""

    mapping_version: str
    classification: str
    legacy_reference: str
    reason: str


@dataclass(frozen=True, slots=True)
class ReconciliationSummary:
    """Aggregated structured reconciliation evidence."""

    mapping_version: str
    rows: tuple[ReconciliationRow, ...]
    defect_count: int

    @property
    def has_unsupported_defect(self) -> bool:
        return self.defect_count != 0


def reconcile_pair(
    *,
    mapping_version: str,
    legacy_reference: str,
    legacy: Mapping[str, Any],
    generic: Mapping[str, Any],
    expected_mapping: bool = True,
) -> ReconciliationRow:
    """Classify one old/new pair using semantic invariants.

    Identity, cutoff, quality, action and outcome mismatches are ``DEFECT``.
    Versioned field name or narrative differences are ``EXPECTED_MAPPING`` or
    ``NONDETERMINISTIC_PRESENTATION``.  Source/timing differences that cannot
    be compared are ``SOURCE_OR_TIMING``.
    """
    legacy_identity = str(legacy.get("canonical_id") or legacy.get("symbol") or "")
    generic_identity = str(generic.get("canonical_id") or "")
    if legacy_identity and generic_identity and legacy_identity != generic_identity:
        return _row(mapping_version, "DEFECT", legacy_reference, "IDENTITY_MISMATCH")

    legacy_cutoff = legacy.get("cutoff_at") or legacy.get("as_of_at")
    generic_cutoff = generic.get("cutoff_at") or generic.get("as_of_at")
    if legacy_cutoff and generic_cutoff and str(legacy_cutoff) != str(generic_cutoff):
        return _row(mapping_version, "SOURCE_OR_TIMING", legacy_reference, "CUTOFF_DIFFERENT")

    legacy_action = str(legacy.get("signal_action") or legacy.get("recommendation") or "")
    generic_action = str(generic.get("recommendation") or "")
    if legacy_action and generic_action and legacy_action != generic_action:
        return _row(mapping_version, "DEFECT", legacy_reference, "ACTION_MISMATCH")

    if (
        legacy.get("narrative")
        and generic.get("narrative")
        and (legacy["narrative"] != generic["narrative"])
    ):
        return _row(
            mapping_version,
            "NONDETERMINISTIC_PRESENTATION",
            legacy_reference,
            "NARRATIVE_DIFFERENT",
        )

    return _row(
        mapping_version,
        "EXPECTED_MAPPING" if expected_mapping else "SOURCE_OR_TIMING",
        legacy_reference,
        "MAPPED" if expected_mapping else "SOURCE_OR_TIMING_UNRESOLVED",
    )


def reconcile_batch(
    *,
    mapping_version: str,
    pairs: Sequence[tuple[Mapping[str, Any], Mapping[str, Any]]],
) -> ReconciliationSummary:
    """Classify and emit a bounded reconciliation metric for each row."""
    rows: list[ReconciliationRow] = []
    for index, (legacy, generic) in enumerate(pairs):
        row = reconcile_pair(
            mapping_version=mapping_version,
            legacy_reference=str(legacy.get("reference") or index),
            legacy=legacy,
            generic=generic,
        )
        record_asset_research_migration_reconciliation(
            mapping_version=mapping_version,
            classification=row.classification,
        )
        rows.append(row)
    return ReconciliationSummary(
        mapping_version=mapping_version,
        rows=tuple(rows),
        defect_count=sum(row.classification == "DEFECT" for row in rows),
    )


def _row(
    mapping_version: str,
    classification: str,
    legacy_reference: str,
    reason: str,
) -> ReconciliationRow:
    return ReconciliationRow(
        mapping_version=mapping_version,
        classification=classification,
        legacy_reference=legacy_reference,
        reason=reason,
    )


@dataclass(frozen=True, slots=True, order=True)
class DualWritePairKey:
    """Natural business join key bridging independent UUID primary keys."""

    scope_key: str
    canonical_symbol: str
    as_of_trading_date: str
    trigger_source: str


@dataclass(frozen=True, slots=True)
class DualWriteReconciliationItem:
    """One full-outer-join reconciliation verdict between legacy and 6-horizon stock tables."""

    key: DualWritePairKey
    status: str
    has_drift: bool
    legacy_prediction_id: str | None
    new_prediction_id: str | None
    term_forecast_count: int
    reason: str


@dataclass(frozen=True, slots=True)
class DualWriteReconciliationReport:
    """Aggregated full-outer-join dual-write reconciliation report (ADR-209-04)."""

    mapping_version: str
    items: tuple[DualWriteReconciliationItem, ...]
    drift_count: int
    missing_new_count: int
    missing_legacy_count: int
    versioned_model_delta_count: int

    @property
    def zero_invariant_drift(self) -> bool:
        return self.drift_count == 0


def _new_prediction_pair_key(
    pred: AssetSignalPrediction,
    manifest: Mapping[str, Any],
) -> DualWritePairKey:
    dual_meta = (
        (pred.quality_json or {}).get("dual_write_meta")
        if isinstance(pred.quality_json, Mapping)
        else None
    )
    meta_map = dual_meta if isinstance(dual_meta, Mapping) else {}

    scope_key = str(
        meta_map.get("scope_key")
        or manifest.get("scope_key")
        or ("system" if pred.owner_scope == "PUBLIC_SHADOW" else f"user:{pred.user_id}")
    )
    as_of_str = str(meta_map.get("as_of_trading_date") or manifest.get("as_of_trading_date") or "")
    if not as_of_str:
        dt = (
            pred.as_of_at.replace(tzinfo=UTC)
            if pred.as_of_at.tzinfo is None
            else pred.as_of_at.astimezone(UTC)
        )
        as_of_str = dt.astimezone(_SHANGHAI).date().isoformat()
    trigger = str(meta_map.get("trigger_source") or manifest.get("trigger_source") or "manual")
    return DualWritePairKey(
        scope_key=scope_key,
        canonical_symbol=pred.canonical_id,
        as_of_trading_date=as_of_str,
        trigger_source=trigger,
    )


async def reconcile_stock_dual_write_tables(
    db: AsyncSession,
    *,
    as_of_start: date | None = None,
    as_of_end: date | None = None,
    trigger_source: str | None = None,
    scope_key: str | None = None,
    mapping_version: str = "stock-dual-write-full-outer-v1",
) -> DualWriteReconciliationReport:
    """Full-outer-join ``StockSignalPrediction`` vs ``AssetSignalPrediction(asset_type='stock')``."""
    legacy_stmt = select(StockSignalPrediction)
    if as_of_start is not None:
        legacy_stmt = legacy_stmt.where(StockSignalPrediction.as_of_date >= as_of_start)
    if as_of_end is not None:
        legacy_stmt = legacy_stmt.where(StockSignalPrediction.as_of_date <= as_of_end)
    if trigger_source is not None:
        legacy_stmt = legacy_stmt.where(StockSignalPrediction.source == trigger_source)
    if scope_key is not None:
        legacy_stmt = legacy_stmt.where(StockSignalPrediction.owner_scope == scope_key)

    legacy_rows = list((await db.execute(legacy_stmt)).scalars().all())
    legacy_by_key: dict[DualWritePairKey, StockSignalPrediction] = {}
    for leg in legacy_rows:
        canonical_id, _, _, _ = normalize_stock_canonical_parts(leg.symbol, leg.market_type)
        _, _, norm_scope = map_legacy_owner_scope(leg.owner_scope)
        key = DualWritePairKey(
            scope_key=norm_scope,
            canonical_symbol=canonical_id,
            as_of_trading_date=leg.as_of_date.isoformat(),
            trigger_source=str(leg.source),
        )
        legacy_by_key[key] = leg

    new_stmt = (
        select(AssetSignalPrediction, AssetSourceSnapshot)
        .outerjoin(AssetSourceSnapshot, AssetSourceSnapshot.id == AssetSignalPrediction.snapshot_id)
        .where(AssetSignalPrediction.asset_type == "stock")
    )
    new_pairs = list((await db.execute(new_stmt)).all())
    pred_ids = [pred.id for pred, _ in new_pairs]
    tf_counts: dict[str, int] = {}
    if pred_ids:
        count_rows = list(
            (
                await db.execute(
                    select(AssetTermForecast.prediction_id, func.count(AssetTermForecast.id))
                    .where(AssetTermForecast.prediction_id.in_(pred_ids))
                    .group_by(AssetTermForecast.prediction_id)
                )
            ).all()
        )
        tf_counts = {str(pid): int(cnt or 0) for pid, cnt in count_rows}

    new_by_key: dict[DualWritePairKey, tuple[AssetSignalPrediction, int]] = {}
    for pred, snap in new_pairs:
        manifest = (
            dict(snap.source_manifest_json or {})
            if snap is not None and isinstance(snap.source_manifest_json, Mapping)
            else {}
        )
        key = _new_prediction_pair_key(pred, manifest)
        if scope_key is not None and key.scope_key != scope_key:
            continue
        if trigger_source is not None and key.trigger_source != trigger_source:
            continue
        try:
            key_date = date.fromisoformat(key.as_of_trading_date[:10])
        except ValueError:
            key_date = None
        if as_of_start is not None and (key_date is None or key_date < as_of_start):
            continue
        if as_of_end is not None and (key_date is None or key_date > as_of_end):
            continue
        new_by_key[key] = (pred, tf_counts.get(pred.id, 0))

    all_keys = sorted(set(legacy_by_key) | set(new_by_key))
    items: list[DualWriteReconciliationItem] = []
    missing_new = 0
    missing_legacy = 0
    model_deltas = 0

    legacy_action_map = {"BUY": "BUY", "SELL": "SELL", "WATCH": "HOLD"}

    for key in all_keys:
        leg_opt = legacy_by_key.get(key)
        new_entry = new_by_key.get(key)
        if leg_opt is not None and new_entry is None:
            missing_new += 1
            items.append(
                DualWriteReconciliationItem(
                    key=key,
                    status="MISSING_NEW_PREDICTION_DRIFT",
                    has_drift=True,
                    legacy_prediction_id=leg_opt.id,
                    new_prediction_id=None,
                    term_forecast_count=0,
                    reason="Legacy stock prediction has no matching 6-horizon AssetSignalPrediction",
                )
            )
            record_asset_research_migration_reconciliation(
                mapping_version=mapping_version,
                classification="MISSING_NEW_PREDICTION_DRIFT",
            )
            continue

        if leg_opt is None and new_entry is not None:
            pred, tf_cnt = new_entry
            missing_legacy += 1
            items.append(
                DualWriteReconciliationItem(
                    key=key,
                    status="MISSING_LEGACY_PREDICTION_DRIFT",
                    has_drift=True,
                    legacy_prediction_id=None,
                    new_prediction_id=pred.id,
                    term_forecast_count=tf_cnt,
                    reason="New stock AssetSignalPrediction has no matching legacy StockSignalPrediction",
                )
            )
            record_asset_research_migration_reconciliation(
                mapping_version=mapping_version,
                classification="MISSING_LEGACY_PREDICTION_DRIFT",
            )
            continue

        assert leg_opt is not None and new_entry is not None
        leg = leg_opt
        pred, tf_cnt = new_entry
        if tf_cnt != 6:
            missing_new += 1
            items.append(
                DualWriteReconciliationItem(
                    key=key,
                    status="MISSING_NEW_PREDICTION_DRIFT",
                    has_drift=True,
                    legacy_prediction_id=leg.id,
                    new_prediction_id=pred.id,
                    term_forecast_count=tf_cnt,
                    reason=f"Expected 6 AssetTermForecast rows, found {tf_cnt}",
                )
            )
            continue

        pub = (
            pred.published_decision_json
            if isinstance(pred.published_decision_json, Mapping)
            else {}
        )
        if pub.get("execution_disabled") is not True:
            items.append(
                DualWriteReconciliationItem(
                    key=key,
                    status="EXECUTION_DISABLED_DRIFT",
                    has_drift=True,
                    legacy_prediction_id=leg.id,
                    new_prediction_id=pred.id,
                    term_forecast_count=tf_cnt,
                    reason="New published decision violated execution_disabled=True invariant",
                )
            )
            continue

        leg_rejected = str(leg.eligibility_status).lower() == "rejected"
        new_rejected = str(pred.quality_status).upper() == "REJECTED"
        if leg_rejected != new_rejected:
            items.append(
                DualWriteReconciliationItem(
                    key=key,
                    status="QUALITY_GATE_DRIFT",
                    has_drift=True,
                    legacy_prediction_id=leg.id,
                    new_prediction_id=pred.id,
                    term_forecast_count=tf_cnt,
                    reason=f"Quality rejection mismatch: legacy={leg.eligibility_status} vs new={pred.quality_status}",
                )
            )
            continue

        mapped_leg_rec = legacy_action_map.get(str(leg.signal_action), "HOLD")
        new_rec = str(pub.get("recommendation") or "HOLD")
        if mapped_leg_rec != new_rec:
            model_deltas += 1
            status = "ALIGNED_WITH_VERSIONED_MODEL_DELTA"
            reason = (
                f"Invariants aligned; versioned model delta legacy_20d={mapped_leg_rec} "
                f"vs new_30d_gated={new_rec}"
            )
        else:
            status = "ALIGNED"
            reason = (
                "All identity, date, quality, 6-horizon, and execution_disabled invariants aligned"
            )

        items.append(
            DualWriteReconciliationItem(
                key=key,
                status=status,
                has_drift=False,
                legacy_prediction_id=leg.id,
                new_prediction_id=pred.id,
                term_forecast_count=tf_cnt,
                reason=reason,
            )
        )
        record_asset_research_migration_reconciliation(
            mapping_version=mapping_version,
            classification=status,
        )

    drift_total = sum(1 for item in items if item.has_drift)
    return DualWriteReconciliationReport(
        mapping_version=mapping_version,
        items=tuple(items),
        drift_count=drift_total,
        missing_new_count=missing_new,
        missing_legacy_count=missing_legacy,
        versioned_model_delta_count=model_deltas,
    )
