"""Persistence, compliance-redacted DTOs, and strict PIT reference series for 6-horizon forecasts."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset_forecast import AssetTermForecast, AssetTermMetricProjection
from app.models.asset_research import (
    AssetInstrument,
    AssetSignalOutcome,
    AssetSignalPrediction,
    AssetSourceSnapshot,
)
from app.schemas.asset_research import (
    AssetReferenceSeriesResponse,
    FeatureSet,
    InstrumentIdentity,
    PublicTermForecastResponse,
    QualityAssessment,
    RawAssetSnapshot,
    RawObservation,
    TermForecastRecord,
    TermMetricProjectionRecord,
)
from app.services.asset_research.calendar import (
    STANDARD_HORIZON_CODES,
    HorizonMaturity,
    _instrument_expiry_cap,
    resolve_six_horizon_maturities_from_db,
)
from app.services.asset_research.compliance import (
    AssetResearchCompliancePolicy,
    _redact_term_forecasts_for_restricted,
)
from app.services.asset_research.orchestrator_payload import AssetResearchOrchestrationError
from app.services.asset_research.term_outcome_quotes import TERM_DISTRIBUTION_EVALUATOR_VERSION
from app.services.asset_research.types import AssetResearchPlugin, AssetResearchPluginRegistry

_HORIZON_ORDER: dict[str, int] = {code: idx for idx, code in enumerate(STANDARD_HORIZON_CODES)}
_PROB_QUANT = Decimal("0.000000001")
_NEFF_QUANT = Decimal("0.000001")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _quantize_probabilities(
    up: float | None,
    flat: float | None,
    down: float | None,
    gross_up: float | None,
) -> tuple[Decimal | None, Decimal | None, Decimal | None, Decimal | None]:
    if up is None or flat is None or down is None or gross_up is None:
        return None, None, None, None
    up_d = min(max(Decimal(str(up)).quantize(_PROB_QUANT), Decimal("0")), Decimal("1"))
    down_d = min(
        max(Decimal(str(down)).quantize(_PROB_QUANT), Decimal("0")),
        max(Decimal("0"), Decimal("1") - up_d),
    )
    flat_d = max(Decimal("0"), (Decimal("1.000000000") - up_d - down_d).quantize(_PROB_QUANT))
    gross_d = min(
        max(Decimal(str(gross_up)).quantize(_PROB_QUANT), up_d),
        Decimal("1"),
    )
    return up_d, flat_d, down_d, gross_d


def _default_calendar_code(snapshot: RawAssetSnapshot) -> str:
    asset_type = snapshot.identity.asset_type
    details = snapshot.identity.details
    if asset_type == "crypto":
        return "UTC_24X7"
    if asset_type == "bond":
        return str(getattr(details, "settlement_calendar_id", None) or "IB_CN_BOND")
    if asset_type == "futures":
        return str(
            getattr(details, "trading_calendar_id", None) or snapshot.identity.venue or "CFFEX"
        )
    if asset_type == "fx":
        return str(getattr(details, "calendar_id", None) or "FX_NY17")
    if asset_type == "fund":
        return str(getattr(details, "nav_calendar_id", None) or "SSE_FUND_NAV")
    return str(getattr(details, "trading_calendar_id", None) or "SSE")


async def _resolve_maturities_if_snapshot_has_no_sessions(
    db: AsyncSession,
    *,
    snapshot: RawAssetSnapshot,
    cutoff_at: datetime,
) -> Mapping[str, HorizonMaturity] | None:
    if snapshot.identity.asset_type == "crypto":
        return None
    raw_cal = snapshot.raw_fields.get("calendar")
    if isinstance(raw_cal, Mapping) and raw_cal.get("sessions") is not None:
        return None
    cal_code = (
        str(raw_cal.get("calendar_id"))
        if isinstance(raw_cal, Mapping) and raw_cal.get("calendar_id")
        else _default_calendar_code(snapshot)
    )
    return await resolve_six_horizon_maturities_from_db(
        db,
        calendar_code=cal_code,
        as_of=cutoff_at,
        knowledge_cutoff=cutoff_at,
        expiry_cap_at=_instrument_expiry_cap(snapshot),
    )


async def persist_prediction_term_forecasts(
    db: AsyncSession,
    *,
    prediction: AssetSignalPrediction,
    plugin: AssetResearchPlugin,
    raw_snapshot: RawAssetSnapshot,
    features: FeatureSet | None,
    quality: QualityAssessment,
    cutoff_at: datetime,
) -> list[TermForecastRecord]:
    """Generate and persist 6-horizon primary + auxiliary rows and scorable term outcomes."""
    pre_resolved = await _resolve_maturities_if_snapshot_has_no_sessions(
        db,
        snapshot=raw_snapshot,
        cutoff_at=cutoff_at,
    )
    records = plugin.build_term_forecasts(
        snapshot=raw_snapshot,
        features=features,
        quality=quality,
        pre_resolved_maturities=pre_resolved,
    )
    if not records:
        return []

    for rec in records:
        up_d, flat_d, down_d, gross_d = _quantize_probabilities(
            rec.up_probability,
            rec.flat_probability,
            rec.down_probability,
            rec.gross_up_probability,
        )
        n_eff_d = Decimal(str(rec.n_eff)).quantize(_NEFF_QUANT) if rec.n_eff is not None else None
        tf_row = AssetTermForecast(
            prediction_id=prediction.id,
            horizon_code=rec.horizon_code,
            requested_horizon_code=rec.requested_horizon_code,
            effective_horizon_code=rec.effective_horizon_code,
            primary_metric_code=rec.primary_metric_code,
            unit="ratio",
            return_basis=rec.return_basis,
            price_basis=rec.price_basis,
            currency=rec.currency,
            base_reference_value=rec.base_reference_value,
            neutral_band_tau=rec.neutral_band_tau,
            cost_rate_assumed=rec.cost_rate_assumed,
            up_probability=up_d,
            flat_probability=flat_d,
            down_probability=down_d,
            gross_up_probability=gross_d,
            return_quantiles_json=dict(rec.return_quantiles),
            price_quantiles_json=dict(rec.price_quantiles),
            n_eff=n_eff_d,
            disclosure_tier=rec.disclosure_tier,
            maturity_at=rec.maturity_at,
            maturity_reason=rec.maturity_reason,
            calendar_code=rec.calendar_code,
            calendar_version=rec.calendar_version,
            head_spec_hash=rec.head_spec_hash,
            head_lineage=rec.head_lineage,
            model_version=rec.model_version,
            calibration_version=rec.calibration_version,
            probability_artifact_hash=rec.probability_artifact_hash,
            calibration_artifact_hash=rec.calibration_artifact_hash,
            reason_codes_json=list(rec.reason_codes),
        )
        db.add(tf_row)
        await db.flush()

        for aux in rec.auxiliary_projections:
            db.add(
                AssetTermMetricProjection(
                    term_forecast_id=tf_row.id,
                    metric_code=aux.metric_code,
                    unit=aux.unit,
                    base_value=aux.base_value,
                    point_estimate=(
                        Decimal(f"{aux.point_estimate:.10f}")
                        if aux.point_estimate is not None
                        else None
                    ),
                    quantiles_json=dict(aux.quantiles),
                    outcome_kind=aux.outcome_kind,
                    reason_codes_json=list(aux.reason_codes),
                )
            )

        if rec.disclosure_tier != "INSUFFICIENT_DATA" and rec.maturity_at is not None:
            db.add(
                AssetSignalOutcome(
                    prediction_id=prediction.id,
                    outcome_kind=f"{prediction.asset_type}.term_distribution",
                    head_spec_hash=rec.head_spec_hash,
                    horizon_code=rec.horizon_code,
                    evaluator_version=TERM_DISTRIBUTION_EVALUATOR_VERSION,
                    status="PENDING",
                    maturity_reason=rec.maturity_reason,
                    maturity_at=rec.maturity_at,
                    currency=rec.currency,
                    metrics_json={
                        "effective_horizon_code": rec.effective_horizon_code,
                        "primary_metric_code": rec.primary_metric_code,
                        "disclosure_tier": rec.disclosure_tier,
                    },
                    reason_codes_json=list(rec.reason_codes),
                )
            )

    await db.flush()
    return records


def serialize_public_term_forecasts_for_mode(
    records: list[TermForecastRecord],
    *,
    disclosure_mode: str | None,
) -> list[dict[str, Any]]:
    """Serialize TermForecastRecord items into public JSON payloads honoring disclosure_mode."""
    raw_items: list[dict[str, Any]] = []
    for rec in records:
        payload = rec.model_dump(mode="json")
        payload.pop("probability_artifact_hash", None)
        payload.pop("calibration_artifact_hash", None)
        raw_items.append(payload)
    if disclosure_mode == "REGION_RESTRICTED":
        return _redact_term_forecasts_for_restricted(raw_items)
    return raw_items


async def load_public_term_forecasts(
    db: AsyncSession,
    *,
    prediction: AssetSignalPrediction,
    compliance_policy: AssetResearchCompliancePolicy,
    explicit_disclosure_mode: str | None = None,
) -> list[PublicTermForecastResponse]:
    """Load persisted 6-horizon rows for ``prediction`` and apply jurisdiction compliance redaction."""
    tf_rows = list(
        (
            await db.execute(
                select(AssetTermForecast).where(AssetTermForecast.prediction_id == prediction.id)
            )
        )
        .scalars()
        .all()
    )
    if not tf_rows:
        return []
    tf_rows.sort(key=lambda row: _HORIZON_ORDER.get(row.horizon_code, 99))
    tf_ids = [row.id for row in tf_rows]
    aux_rows = list(
        (
            await db.execute(
                select(AssetTermMetricProjection)
                .where(AssetTermMetricProjection.term_forecast_id.in_(tf_ids))
                .order_by(AssetTermMetricProjection.metric_code)
            )
        )
        .scalars()
        .all()
    )
    aux_by_tf: dict[str, list[AssetTermMetricProjection]] = defaultdict(list)
    for aux_row in aux_rows:
        aux_by_tf[aux_row.term_forecast_id].append(aux_row)

    effective_mode = explicit_disclosure_mode
    if effective_mode is None:
        if prediction.actionability == "REGION_RESTRICTED":
            effective_mode = "REGION_RESTRICTED"
        else:
            snap = await db.get(AssetSourceSnapshot, prediction.snapshot_id)
            manifest = dict(snap.source_manifest_json or {}) if snap is not None else {}
            effective_mode = compliance_policy.disclosure_mode(
                asset_type=prediction.asset_type,
                source_manifest=manifest,
            )

    raw_dicts: list[dict[str, Any]] = []
    for row in tf_rows:
        aux_dtos = [
            TermMetricProjectionRecord(
                metric_code=a.metric_code,
                unit=a.unit,
                base_value=a.base_value,
                point_estimate=float(a.point_estimate) if a.point_estimate is not None else None,
                quantiles=(
                    {str(k): float(v) for k, v in a.quantiles_json.items()}
                    if isinstance(a.quantiles_json, Mapping)
                    else {}
                ),
                outcome_kind=a.outcome_kind,
                reason_codes=[str(c) for c in (a.reason_codes_json or [])],
            ).model_dump(mode="json")
            for a in aux_by_tf.get(row.id, [])
        ]
        raw_dicts.append(
            {
                "horizon_code": row.horizon_code,
                "requested_horizon_code": row.requested_horizon_code,
                "effective_horizon_code": row.effective_horizon_code,
                "primary_metric_code": row.primary_metric_code,
                "unit": "ratio",
                "return_basis": row.return_basis,
                "price_basis": row.price_basis,
                "currency": row.currency,
                "base_reference_value": row.base_reference_value,
                "neutral_band_tau": row.neutral_band_tau,
                "cost_rate_assumed": row.cost_rate_assumed,
                "up_probability": float(row.up_probability)
                if row.up_probability is not None
                else None,
                "flat_probability": (
                    float(row.flat_probability) if row.flat_probability is not None else None
                ),
                "down_probability": (
                    float(row.down_probability) if row.down_probability is not None else None
                ),
                "gross_up_probability": (
                    float(row.gross_up_probability)
                    if row.gross_up_probability is not None
                    else None
                ),
                "return_quantiles": (
                    {str(k): float(v) for k, v in row.return_quantiles_json.items()}
                    if isinstance(row.return_quantiles_json, Mapping)
                    else {}
                ),
                "price_quantiles": (
                    {str(k): float(v) for k, v in row.price_quantiles_json.items()}
                    if isinstance(row.price_quantiles_json, Mapping)
                    else {}
                ),
                "n_eff": float(row.n_eff) if row.n_eff is not None else None,
                "disclosure_tier": row.disclosure_tier,
                "maturity_at": row.maturity_at,
                "maturity_reason": row.maturity_reason,
                "calendar_code": row.calendar_code,
                "calendar_version": row.calendar_version,
                "head_spec_hash": row.head_spec_hash,
                "head_lineage": row.head_lineage,
                "model_version": row.model_version,
                "calibration_version": row.calibration_version,
                "reason_codes": [str(c) for c in (row.reason_codes_json or [])],
                "auxiliary_projections": aux_dtos,
            }
        )

    if effective_mode == "REGION_RESTRICTED":
        raw_dicts = _redact_term_forecasts_for_restricted(raw_dicts)

    return [PublicTermForecastResponse.model_validate(item) for item in raw_dicts]


def reconstruct_raw_snapshot(
    *,
    instrument: AssetInstrument,
    snapshot_row: AssetSourceSnapshot,
) -> RawAssetSnapshot:
    """Rehydrate a persisted ``AssetSourceSnapshot`` into a validated ``RawAssetSnapshot``."""
    identity = InstrumentIdentity.model_validate(instrument.identity_json)
    envelope = (
        snapshot_row.raw_fields_json if isinstance(snapshot_row.raw_fields_json, Mapping) else {}
    )
    raw_fields = envelope.get("fields")
    history_rows = envelope.get("history_rows")
    raw_obs = envelope.get("observations")
    retrieved_raw = envelope.get("retrieved_at")
    retrieved_at = _as_utc(snapshot_row.cutoff_at)
    if isinstance(retrieved_raw, str) and retrieved_raw.strip():
        try:
            retrieved_at = _as_utc(datetime.fromisoformat(retrieved_raw.replace("Z", "+00:00")))
        except ValueError:
            retrieved_at = _as_utc(snapshot_row.cutoff_at)
    observations = (
        {
            str(k): RawObservation.model_validate(v)
            for k, v in raw_obs.items()
            if isinstance(v, Mapping)
        }
        if isinstance(raw_obs, Mapping)
        else {}
    )
    return RawAssetSnapshot(
        identity=identity,
        cutoff_at=_as_utc(snapshot_row.cutoff_at),
        retrieved_at=retrieved_at,
        raw_schema_version=snapshot_row.raw_schema_version,
        raw_fields=dict(raw_fields) if isinstance(raw_fields, Mapping) else {},
        history_rows=[dict(r) for r in history_rows if isinstance(r, Mapping)]
        if isinstance(history_rows, list)
        else [],
        observations=observations,
        source_manifest=dict(snapshot_row.source_manifest_json or {}),
        license_tags=[str(t) for t in (snapshot_row.license_tags_json or [])],
        content_hash=snapshot_row.content_hash,
    )


async def load_public_reference_series(
    db: AsyncSession,
    *,
    prediction: AssetSignalPrediction,
    registry: AssetResearchPluginRegistry,
    cutoff_at: datetime | None = None,
    limit: int = 365,
) -> AssetReferenceSeriesResponse:
    """Return strictly PIT-truncated reference series (observed_at <= cutoff_at <= prediction.as_of_at)."""
    pred_cutoff = _as_utc(prediction.as_of_at)
    if cutoff_at is not None:
        if cutoff_at.tzinfo is None:
            raise AssetResearchOrchestrationError("REFERENCE_CUTOFF_NAIVE")
        req_cutoff = _as_utc(cutoff_at)
        if req_cutoff > pred_cutoff:
            raise AssetResearchOrchestrationError("REFERENCE_CUTOFF_EXCEEDS_PREDICTION")
        effective_cutoff = req_cutoff
    else:
        effective_cutoff = pred_cutoff

    instrument = await db.get(AssetInstrument, prediction.instrument_id)
    snapshot_row = await db.get(AssetSourceSnapshot, prediction.snapshot_id)
    if instrument is None or snapshot_row is None:
        raise AssetResearchOrchestrationError("SNAPSHOT_NOT_FOUND")

    raw_snapshot = reconstruct_raw_snapshot(instrument=instrument, snapshot_row=snapshot_row)
    plugin = registry.get(prediction.asset_type)
    metric_code, price_basis, convention_or_bench, points = plugin.extract_reference_series(
        raw_snapshot,
        cutoff_at=effective_cutoff,
    )
    bounded = points[-max(1, min(int(limit), 2000)) :] if points else []
    return AssetReferenceSeriesResponse(
        prediction_id=prediction.id,
        asset_type=prediction.asset_type,
        canonical_id=prediction.canonical_id,
        cutoff_at=effective_cutoff,
        primary_metric_code=metric_code,
        price_basis=price_basis,
        currency=instrument.currency,
        price_convention=convention_or_bench,
        points=bounded,
    )
