"""Controlled dual-write coordinator and 6-horizon shadow writer for stock signals (IT209-13)."""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any, TypeVar

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset_research import (
    AssetInstrument,
    AssetSignalOutcome,
    AssetSignalPrediction,
    AssetSourceSnapshot,
)
from app.models.stock_signal import StockSignalPrediction
from app.schemas.asset_research import (
    InstrumentIdentity,
    RawAssetSnapshot,
    RawObservation,
    StockIdentityDetails,
)
from app.services.asset_research.compliance import AssetResearchCompliancePolicy
from app.services.asset_research.data import canonical_json_hash, sanitize_raw_snapshot
from app.services.asset_research.decision import apply_publication_gate
from app.services.asset_research.plugins.stock.plugin import (
    StockAssetResearchPlugin,
    enrich_stock_total_return_rows,
)
from app.services.asset_research.providers.akshare_parts.pit_vintage import (
    daily_bar_available_at,
    filter_closed_daily_bars,
)
from app.services.asset_research.term_forecast_service import persist_prediction_term_forecasts

logger = logging.getLogger(__name__)
WriteResult = TypeVar("WriteResult")

STOCK_DUAL_WRITE_SOURCE_ID = "stock_signal_dual_write_v1"
STOCK_DUAL_WRITE_IDENTITY_VERSION = "stock-dual-write-v1"
STOCK_DUAL_WRITE_POLICY_VERSION = "asset-research-policy-v2"
STOCK_DUAL_WRITE_FEATURE_VERSION = "stock-domain-features-v2"
STOCK_DUAL_WRITE_MODEL_VERSION = "stock-total-return-shadow-v2"
STOCK_DUAL_WRITE_CALIBRATION_VERSION = "not-promoted-v2"
STOCK_DUAL_WRITE_CAPABILITY_VERSION = "asset-research-capabilities-v1"
STOCK_DUAL_WRITE_COMPLIANCE_VERSION = "asset-research-compliance-v1"
STOCK_DUAL_WRITE_CUTOFF_VERSION = "stock-cn-session-close-v1"


class DualWriteMode(StrEnum):
    OFF = "OFF"
    SHADOW = "SHADOW"
    ENFORCE = "ENFORCE"


@dataclass(frozen=True, slots=True)
class DualWriteOutcome:
    """Audit outcome for one dual-write operation."""

    mode: DualWriteMode
    primary_succeeded: bool
    shadow_succeeded: bool
    shadow_error: str | None = None

    @property
    def operation_succeeded(self) -> bool:
        if self.mode == DualWriteMode.ENFORCE:
            return self.primary_succeeded and self.shadow_succeeded
        return self.primary_succeeded


class StockDualWriteCoordinator:
    """Apply OFF/SHADOW/ENFORCE semantics without coupling to one DB session."""

    def __init__(self, mode: DualWriteMode | str = DualWriteMode.OFF) -> None:
        if isinstance(mode, str):
            mode = DualWriteMode(mode.strip().upper())
        self.mode = mode

    async def write(
        self,
        *,
        primary_write: Callable[[], Awaitable[WriteResult]],
        shadow_write: Callable[[], Awaitable[Any]],
    ) -> DualWriteOutcome:
        """Execute the configured write policy with fail-closed ENFORCE semantics."""
        if self.mode == DualWriteMode.OFF:
            await primary_write()
            return DualWriteOutcome(
                mode=self.mode,
                primary_succeeded=True,
                shadow_succeeded=False,
            )

        primary_result = await primary_write()
        try:
            await shadow_write()
            shadow_result: str | None = None
            shadow_succeeded = True
        except Exception as exc:
            error_code = getattr(exc, "code", None)
            shadow_result = str(error_code) if error_code else str(exc)
            shadow_succeeded = False
            if self.mode == DualWriteMode.SHADOW:
                logger.warning("Stock dual-write SHADOW failure ignored: %s", shadow_result)

        if self.mode == DualWriteMode.ENFORCE and not shadow_succeeded:
            raise RuntimeError(f"SHADOW_WRITE_FAILED:{shadow_result}")
        return DualWriteOutcome(
            mode=self.mode,
            primary_succeeded=primary_result is not None or primary_result is None,
            shadow_succeeded=shadow_succeeded,
            shadow_error=shadow_result,
        )


def normalize_stock_canonical_parts(
    symbol: str,
    market_type: str = "A股",
) -> tuple[str, str, str, str]:
    """Normalize ``(canonical_id, exchange_symbol, venue, currency)`` deterministically."""
    raw = str(symbol or "").strip().upper()
    mkt = str(market_type or "A股").strip()
    if re.fullmatch(r"\d{6}\.SH", raw):
        ex_sym, venue, ccy = raw, "SSE", "CNY"
    elif re.fullmatch(r"\d{6}\.SZ", raw):
        ex_sym, venue, ccy = raw, "SZSE", "CNY"
    elif re.fullmatch(r"\d{6}\.BJ", raw):
        ex_sym, venue, ccy = raw, "BSE", "CNY"
    elif re.fullmatch(r"\d{6}", raw):
        if raw.startswith(("6", "5", "9")):
            ex_sym, venue, ccy = f"{raw}.SH", "SSE", "CNY"
        elif raw.startswith(("4", "8")):
            ex_sym, venue, ccy = f"{raw}.BJ", "BSE", "CNY"
        else:
            ex_sym, venue, ccy = f"{raw}.SZ", "SZSE", "CNY"
    elif mkt == "港股" or raw.endswith(".HK"):
        ex_sym = raw if raw.endswith(".HK") else f"{raw}.HK"
        venue, ccy = "HKEX", "HKD"
    elif mkt == "美股" or re.fullmatch(r"[A-Z]{1,6}", raw):
        ex_sym, venue, ccy = raw, "US", "USD"
    else:
        ex_sym, venue, ccy = raw, "SSE", "CNY"
    return f"stock:{venue}:{ex_sym}:{ccy}", ex_sym, venue, ccy


def map_legacy_owner_scope(legacy_owner_scope: str) -> tuple[str, str | None, str]:
    """Map legacy ``system`` / ``user:<id>`` to ``(asset_owner_scope, user_id, scope_key)``."""
    cleaned = str(legacy_owner_scope or "").strip()
    if cleaned == "system":
        return "PUBLIC_SHADOW", None, "system"
    if cleaned.startswith("user:") and len(cleaned) > 5:
        uid = cleaned.split(":", 1)[1].strip()
        return "USER", uid, f"user:{uid}"
    return "USER", cleaned or None, f"user:{cleaned}"


def _parse_iso_date(value: object) -> date | None:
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


def _build_stock_dual_write_raw_snapshot(
    *,
    identity: InstrumentIdentity,
    legacy_prediction: StockSignalPrediction,
    snapshot: Mapping[str, Any],
    cutoff_at: datetime,
    trigger_source: str,
) -> RawAssetSnapshot:
    raw_hist = (
        (snapshot.get("history") or {}).get("rows")
        if isinstance(snapshot.get("history"), Mapping)
        else []
    )
    hist_list = (
        [dict(r) for r in raw_hist if isinstance(r, Mapping)] if isinstance(raw_hist, list) else []
    )
    closed_bars = filter_closed_daily_bars(
        hist_list,
        cutoff_at=cutoff_at,
        date_parser=_parse_iso_date,
        timezone_name="Asia/Shanghai",
        close_hour=15,
        close_minute=0,
    )
    enriched_bars = enrich_stock_total_return_rows(closed_bars)

    raw_quote_in = snapshot.get("quote")
    quote_in: Mapping[str, Any] = raw_quote_in if isinstance(raw_quote_in, Mapping) else {}
    raw_stock_in = snapshot.get("stock")
    stock_in: Mapping[str, Any] = raw_stock_in if isinstance(raw_stock_in, Mapping) else {}
    latest_bar = enriched_bars[-1] if enriched_bars else {}

    raw_close = (
        quote_in.get("raw_close")
        or quote_in.get("price")
        or quote_in.get("close")
        or latest_bar.get("raw_close")
        or latest_bar.get("close")
    )
    tr_hfq = (
        stock_in.get("total_return_hfq")
        or quote_in.get("total_return_hfq")
        or latest_bar.get("total_return_hfq")
        or raw_close
    )
    legacy_reasons = [str(r) for r in (legacy_prediction.quality_reasons_json or [])]
    halted = bool(
        stock_in.get("trading_halted") is True
        or quote_in.get("trading_halted") is True
        or any("halt" in r.lower() or "suspend" in r.lower() for r in legacy_reasons)
    )

    quote_payload: dict[str, Any] = {
        key: val
        for key, val in {
            "price": raw_close,
            "raw_close": raw_close,
            "total_return_hfq": tr_hfq,
            "bid": quote_in.get("bid"),
            "ask": quote_in.get("ask"),
            "trading_halted": halted,
            "quote_at": cutoff_at.isoformat(),
        }.items()
        if val is not None
    }
    raw_cost_bps = (legacy_prediction.policy_snapshot_json or {}).get("round_trip_cost_bps")
    cost_bps = float(raw_cost_bps) if isinstance(raw_cost_bps, (int, float, str)) else 11.0
    stock_payload: dict[str, Any] = {
        **dict(stock_in),
        "market_type": legacy_prediction.market_type,
        "trading_halted": halted,
        "total_return_hfq": tr_hfq,
        "raw_close": raw_close,
        "benchmark_code": str(stock_in.get("benchmark_code") or "000016.SH"),
        "cost_snapshot": {
            "cost_model_version": "cn-a-share-stamp-commission-v1",
            "cost_source": "SERVER_POLICY_SNAPSHOT",
            "total_cost_rate": max(0.0, cost_bps / 10000.0),
        },
    }
    raw_cal = snapshot.get("calendar") if isinstance(snapshot.get("calendar"), Mapping) else None
    raw_fields: dict[str, Any] = {
        "snapshot": quote_payload,
        "stock": {k: v for k, v in stock_payload.items() if v is not None},
    }
    if raw_cal is not None:
        raw_fields["calendar"] = dict(raw_cal)

    retrieved_at = datetime.now(UTC)
    observations: dict[str, RawObservation] = {}
    if raw_close is not None:
        observations["snapshot.price"] = RawObservation(
            value=raw_close,
            source_id=STOCK_DUAL_WRITE_SOURCE_ID,
            observed_at=cutoff_at,
            published_at=cutoff_at,
            available_at=cutoff_at,
            retrieved_at=retrieved_at,
            license_tag="RESEARCH_APPROVED",
        )
    _, _, scope_key = map_legacy_owner_scope(legacy_prediction.owner_scope)
    source_manifest: dict[str, Any] = {
        "provider": STOCK_DUAL_WRITE_SOURCE_ID,
        "source_id": STOCK_DUAL_WRITE_SOURCE_ID,
        "source_registry_status": "ACTIVE",
        "observed_at": cutoff_at.isoformat(),
        "available_at": cutoff_at.isoformat(),
        "retrieved_at": retrieved_at.isoformat(),
        "point_in_time_status": "VERIFIED",
        "license_status": "RESEARCH_APPROVED",
        "allowed_use": "RESEARCH_ONLY",
        "capabilities": ["price"],
        "trigger_source": trigger_source,
        "as_of_trading_date": legacy_prediction.as_of_date.isoformat(),
        "scope_key": scope_key,
        "legacy_symbol": legacy_prediction.symbol,
        "legacy_universe_code": legacy_prediction.universe_code,
    }
    raw = RawAssetSnapshot(
        identity=identity,
        cutoff_at=cutoff_at,
        retrieved_at=retrieved_at,
        raw_schema_version="stock-dual-write-snapshot-v1",
        raw_fields=raw_fields,
        history_rows=enriched_bars,
        observations=observations,
        source_manifest=source_manifest,
        license_tags=["RESEARCH_APPROVED"],
        content_hash="0" * 64,
    )
    return sanitize_raw_snapshot(raw)


async def persist_stock_dual_write_shadow(
    db: AsyncSession,
    *,
    legacy_prediction: StockSignalPrediction,
    snapshot: Mapping[str, Any],
    trigger_source: str | None = None,
) -> AssetSignalPrediction:
    """Persist the independent-PK 6-horizon ``AssetSignalPrediction`` inside a savepoint."""
    eff_source = str(trigger_source or legacy_prediction.source or "manual").strip()
    canonical_id, ex_symbol, venue, currency = normalize_stock_canonical_parts(
        legacy_prediction.symbol,
        legacy_prediction.market_type,
    )
    owner_scope, user_id, scope_key = map_legacy_owner_scope(legacy_prediction.owner_scope)
    cutoff_at = daily_bar_available_at(
        legacy_prediction.as_of_date,
        timezone_name="Asia/Shanghai",
        close_hour=15,
        close_minute=0,
    )
    identity = InstrumentIdentity(
        asset_type="stock",
        identity_level="PRODUCT",
        canonical_id=canonical_id,
        display_symbol=ex_symbol,
        name=str(legacy_prediction.symbol_name or ex_symbol),
        venue=venue,
        currency=currency,
        timezone="Asia/Shanghai",
        identifier_type="EXCHANGE_SYMBOL",
        identifier_value=ex_symbol,
        product_type="EQUITY",
        metadata_version=STOCK_DUAL_WRITE_IDENTITY_VERSION,
        details=StockIdentityDetails(exchange_symbol=ex_symbol),
    )
    plugin = StockAssetResearchPlugin()
    compliance = AssetResearchCompliancePolicy.from_runtime_settings()

    async with db.begin_nested():
        instrument = (
            await db.execute(
                select(AssetInstrument).where(
                    AssetInstrument.canonical_id == identity.canonical_id,
                    AssetInstrument.metadata_version == identity.metadata_version,
                )
            )
        ).scalar_one_or_none()
        if instrument is None:
            instrument = AssetInstrument(
                canonical_id=identity.canonical_id,
                asset_type="stock",
                identity_level="PRODUCT",
                venue=venue,
                currency=currency,
                product_type="EQUITY",
                identity_json=identity.model_dump(mode="json"),
                metadata_version=identity.metadata_version,
                lifecycle_status="ACTIVE",
                valid_from=datetime(2000, 1, 1, tzinfo=UTC),
            )
            db.add(instrument)
            await db.flush()

        raw_snapshot = _build_stock_dual_write_raw_snapshot(
            identity=identity,
            legacy_prediction=legacy_prediction,
            snapshot=snapshot,
            cutoff_at=cutoff_at,
            trigger_source=eff_source,
        )
        quality = plugin.assess_quality(raw_snapshot)
        if legacy_prediction.eligibility_status == "rejected" and quality.status != "REJECTED":
            merged_reasons = list(
                dict.fromkeys([*quality.reason_codes, "STOCK.LEGACY_QUALITY_REJECTED"])
            )
            quality = quality.model_copy(
                update={"status": "REJECTED", "reason_codes": merged_reasons}
            )
        eligible = plugin.promote_snapshot(raw_snapshot, quality)
        features = plugin.compute_features(eligible) if eligible is not None else None
        candidate = plugin.make_decision(
            features,
            quality,
            position_context="UNKNOWN",
            horizon_code="30d",
            snapshot=raw_snapshot,
        )
        disclosure_mode = compliance.disclosure_mode(
            asset_type="stock",
            source_manifest=raw_snapshot.source_manifest,
        )
        published = apply_publication_gate(
            candidate,
            promoted=False,
            region_restricted=compliance.is_region_restricted(
                asset_type="stock",
                source_manifest=raw_snapshot.source_manifest,
            ),
            disclosure_mode=disclosure_mode,
        )

        decision_material = {
            "scope_key": scope_key,
            "canonical_id": canonical_id,
            "as_of_trading_date": legacy_prediction.as_of_date.isoformat(),
            "trigger_source": eff_source,
            "feature_version": STOCK_DUAL_WRITE_FEATURE_VERSION,
            "policy_version": STOCK_DUAL_WRITE_POLICY_VERSION,
            "model_version": STOCK_DUAL_WRITE_MODEL_VERSION,
        }
        decision_input_hash = canonical_json_hash(decision_material)
        prediction_key = hashlib.sha256(
            f"stock-dual-write|{scope_key}|{decision_input_hash}".encode()
        ).hexdigest()

        existing = (
            await db.execute(
                select(AssetSignalPrediction).where(
                    AssetSignalPrediction.prediction_key == prediction_key
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        snap_record = AssetSourceSnapshot(
            instrument_id=instrument.id,
            asset_type="stock",
            canonical_id=canonical_id,
            identity_version=instrument.metadata_version,
            cutoff_at=cutoff_at,
            raw_schema_version=raw_snapshot.raw_schema_version,
            raw_fields_json={
                "fields": raw_snapshot.raw_fields,
                "history_rows": raw_snapshot.history_rows,
                "observations": {
                    k: v.model_dump(mode="json") for k, v in raw_snapshot.observations.items()
                },
                "retrieved_at": raw_snapshot.retrieved_at.isoformat(),
            },
            source_manifest_json=raw_snapshot.source_manifest,
            content_hash=raw_snapshot.content_hash,
            license_tags_json=raw_snapshot.license_tags,
        )
        db.add(snap_record)
        await db.flush()

        candidate_json = candidate.model_dump(mode="json")
        published_json = published.model_dump(mode="json")
        quality_json = quality.model_dump(mode="json")
        cost_snap = dict((raw_snapshot.raw_fields.get("stock") or {}).get("cost_snapshot") or {})

        new_pred = AssetSignalPrediction(
            prediction_key=prediction_key,
            decision_input_hash=decision_input_hash,
            owner_scope=owner_scope,
            user_id=user_id,
            instrument_id=instrument.id,
            asset_type="stock",
            canonical_id=canonical_id,
            identity_version=instrument.metadata_version,
            as_of_at=cutoff_at,
            horizon_code="30d",
            horizon_spec_json=(published_json.get("horizon_spec") or {}),
            position_context="UNKNOWN",
            position_context_snapshot_id=None,
            candidate_decision_json=candidate_json,
            published_decision_json=published_json,
            actionability=published_json["actionability"],
            quality_status=quality_json["status"],
            quality_json={
                **quality_json,
                "features": features.model_dump(mode="json") if features is not None else {},
                "dual_write_meta": {
                    "trigger_source": eff_source,
                    "as_of_trading_date": legacy_prediction.as_of_date.isoformat(),
                    "scope_key": scope_key,
                },
            },
            snapshot_id=snap_record.id,
            mapped_contract_id=None,
            head_spec_set_hash=canonical_json_hash(
                [head["head_spec_hash"] for head in candidate_json.get("prediction_heads", [])]
            ),
            feature_version=STOCK_DUAL_WRITE_FEATURE_VERSION,
            policy_version=STOCK_DUAL_WRITE_POLICY_VERSION,
            model_version=STOCK_DUAL_WRITE_MODEL_VERSION,
            calibration_version=STOCK_DUAL_WRITE_CALIBRATION_VERSION,
            capability_version=STOCK_DUAL_WRITE_CAPABILITY_VERSION,
            compliance_policy_version=STOCK_DUAL_WRITE_COMPLIANCE_VERSION,
            cutoff_policy_version=STOCK_DUAL_WRITE_CUTOFF_VERSION,
            cost_snapshot_json=cost_snap,
        )
        try:
            async with db.begin_nested():
                db.add(new_pred)
                await db.flush()
        except IntegrityError:
            reused = (
                await db.execute(
                    select(AssetSignalPrediction).where(
                        AssetSignalPrediction.prediction_key == prediction_key
                    )
                )
            ).scalar_one_or_none()
            if reused is not None:
                return reused
            raise

        await persist_prediction_term_forecasts(
            db,
            prediction=new_pred,
            plugin=plugin,
            raw_snapshot=raw_snapshot,
            features=features,
            quality=quality,
            cutoff_at=cutoff_at,
        )
        for outcome in plugin.score_outcome(
            decision=candidate,
            horizon_code="30d",
            as_of=cutoff_at,
            snapshot=raw_snapshot,
        ):
            db.add(
                AssetSignalOutcome(
                    prediction_id=new_pred.id,
                    outcome_kind=outcome.outcome_kind,
                    head_spec_hash=outcome.head_spec_hash,
                    horizon_code=outcome.horizon_code,
                    evaluator_version=outcome.evaluator_version,
                    status=outcome.status,
                    maturity_reason=outcome.maturity_reason,
                    maturity_at=outcome.maturity_at,
                    metrics_json=outcome.metrics,
                    reason_codes_json=outcome.reason_codes,
                )
            )
        await db.flush()
        return new_pred
