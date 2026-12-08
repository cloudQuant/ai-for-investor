"""Stable v2 head specification hashing and content-addressed JSON model artifact storage (IT209-08)."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from hmac import compare_digest
from pathlib import Path
from typing import Any

from app.schemas.asset_research_parts.common import AssetType, HeadLineage, HorizonCode
from app.services.asset_research.data import canonical_json_hash

_VALID_HORIZONS: frozenset[str] = frozenset({"1d", "7d", "30d", "90d", "180d", "365d"})
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
TERM_FORECAST_HEAD_SCHEMA_VERSION = "term-forecast-head-v2"
MODEL_ARTIFACT_ENVELOPE_VERSION = "asset-forecast-artifact-v2"


class ModelArtifactError(ValueError):
    """Fail-closed error raised on invalid head specifications or tampered model artifacts."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


def _normalize_utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ModelArtifactError(
            "HEAD_TRAINING_CUTOFF_NAIVE",
            "frozen_training_cutoff_at must be timezone-aware",
        )
    return value.astimezone(UTC).isoformat()


def build_term_forecast_head_spec_payload(
    *,
    asset_type: AssetType,
    horizon_code: HorizonCode,
    primary_metric_code: str,
    return_basis: str,
    target_spec_version: str = "term-target-v2",
    scoreability_rule_version: str = "term-scoreability-v2",
    unit: str = "ratio",
    price_benchmark_id: str | None = None,
    frozen_training_cutoff_at: datetime | None = None,
) -> dict[str, Any]:
    """Build the canonical v2 head specification payload.

    Unlike v1 ``PredictionHead`` (which bound per-request ``snapshot.cutoff_at``
    when ``training_cutoff_at`` fell back to the live snapshot), v2 explicitly
    excludes request-time ``snapshot.cutoff_at`` so repeated predictions across
    dates share one stable ``head_spec_hash`` per economic event and frozen model.
    """
    if horizon_code not in _VALID_HORIZONS:
        raise ModelArtifactError("HEAD_HORIZON_INVALID", f"unsupported horizon_code={horizon_code}")
    if unit != "ratio":
        raise ModelArtifactError(
            "HEAD_PRIMARY_UNIT_NOT_RATIO",
            f"primary term forecast event must use ratio unit, got {unit!r}",
        )
    metric = primary_metric_code.strip()
    basis = return_basis.strip()
    if not metric or not basis:
        raise ModelArtifactError(
            "HEAD_SPEC_INCOMPLETE", "primary_metric_code and return_basis must be non-empty"
        )
    payload: dict[str, Any] = {
        "schema_version": TERM_FORECAST_HEAD_SCHEMA_VERSION,
        "asset_type": asset_type,
        "horizon_code": horizon_code,
        "primary_metric_code": metric,
        "unit": "ratio",
        "return_basis": basis,
        "target_spec_version": target_spec_version.strip(),
        "scoreability_rule_version": scoreability_rule_version.strip(),
        "price_benchmark_id": price_benchmark_id.strip() if price_benchmark_id else None,
        "frozen_training_cutoff_at": _normalize_utc_iso(frozen_training_cutoff_at),
    }
    return payload


def compute_term_forecast_head_spec_hash(
    *,
    asset_type: AssetType,
    horizon_code: HorizonCode,
    primary_metric_code: str,
    return_basis: str,
    target_spec_version: str = "term-target-v2",
    scoreability_rule_version: str = "term-scoreability-v2",
    unit: str = "ratio",
    price_benchmark_id: str | None = None,
    frozen_training_cutoff_at: datetime | None = None,
) -> str:
    """Compute the stable SHA-256 ``head_spec_hash`` for a v2 term forecast head."""
    payload = build_term_forecast_head_spec_payload(
        asset_type=asset_type,
        horizon_code=horizon_code,
        primary_metric_code=primary_metric_code,
        return_basis=return_basis,
        target_spec_version=target_spec_version,
        scoreability_rule_version=scoreability_rule_version,
        unit=unit,
        price_benchmark_id=price_benchmark_id,
        frozen_training_cutoff_at=frozen_training_cutoff_at,
    )
    return canonical_json_hash(payload)


def classify_head_spec_lineage(spec_or_version: Mapping[str, Any] | str | None) -> HeadLineage:
    """Classify a head specification or target_spec_version into v2_stable or v1_legacy_cutoff_bound."""
    if isinstance(spec_or_version, str):
        if spec_or_version.startswith("term-target-v2") or spec_or_version == "v2_stable":
            return "v2_stable"
        return "v1_legacy_cutoff_bound"
    if isinstance(spec_or_version, Mapping):
        if spec_or_version.get("schema_version") == TERM_FORECAST_HEAD_SCHEMA_VERSION:
            return "v2_stable"
        if spec_or_version.get("head_lineage") == "v2_stable":
            return "v2_stable"
    return "v1_legacy_cutoff_bound"


@dataclass(frozen=True, slots=True)
class StoredModelArtifact:
    """Verified, content-addressed JSON model or calibrator artifact."""

    artifact_hash: str
    artifact_kind: str
    model_version: str
    head_spec_hash: str
    training_cutoff_at: datetime
    parameters: Mapping[str, Any]
    storage_path: Path | None = None


class ModelArtifactStore:
    """Immutable, content-addressed JSON store for forecasting and calibration artifacts.

    Pickle, joblib, and arbitrary code deserialization are strictly forbidden;
    every artifact is serialized as canonical UTF-8 JSON and verified by SHA-256
    digest before returning to callers.
    """

    def __init__(self, root_dir: Path) -> None:
        self._root_dir = Path(root_dir).resolve()

    @property
    def root_dir(self) -> Path:
        return self._root_dir

    def _artifact_path(self, artifact_hash: str) -> Path:
        if not _SHA256_RE.fullmatch(artifact_hash):
            raise ModelArtifactError("MODEL_ARTIFACT_HASH_INVALID", artifact_hash)
        candidate = (self._root_dir / artifact_hash[:2] / f"{artifact_hash}.json").resolve()
        if not candidate.is_relative_to(self._root_dir):
            raise ModelArtifactError("MODEL_ARTIFACT_PATH_ESCAPE", artifact_hash)
        return candidate

    @staticmethod
    def build_envelope(
        *,
        artifact_kind: str,
        model_version: str,
        head_spec_hash: str,
        training_cutoff_at: datetime,
        parameters: Mapping[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        if not _SHA256_RE.fullmatch(head_spec_hash):
            raise ModelArtifactError("HEAD_SPEC_HASH_INVALID", head_spec_hash)
        cutoff_iso = _normalize_utc_iso(training_cutoff_at)
        assert cutoff_iso is not None
        kind = artifact_kind.strip()
        version = model_version.strip()
        if not kind or not version:
            raise ModelArtifactError(
                "MODEL_ARTIFACT_METADATA_INVALID",
                "artifact_kind and model_version must be non-empty",
            )
        envelope: dict[str, Any] = {
            "envelope_version": MODEL_ARTIFACT_ENVELOPE_VERSION,
            "artifact_kind": kind,
            "model_version": version,
            "head_spec_hash": head_spec_hash,
            "training_cutoff_at": cutoff_iso,
            "parameters": json.loads(
                json.dumps(dict(parameters), ensure_ascii=False, sort_keys=True)
            ),
        }
        digest = canonical_json_hash(envelope)
        return digest, envelope

    def save_artifact(
        self,
        *,
        artifact_kind: str,
        model_version: str,
        head_spec_hash: str,
        training_cutoff_at: datetime,
        parameters: Mapping[str, Any],
    ) -> StoredModelArtifact:
        """Persist an immutable JSON artifact under its SHA-256 content address."""
        digest, envelope = self.build_envelope(
            artifact_kind=artifact_kind,
            model_version=model_version,
            head_spec_hash=head_spec_hash,
            training_cutoff_at=training_cutoff_at,
            parameters=parameters,
        )
        path = self._artifact_path(digest)
        path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(
            envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        if path.exists():
            existing = json.loads(path.read_bytes().decode("utf-8"))
            if not compare_digest(canonical_json_hash(existing), digest):
                raise ModelArtifactError("MODEL_ARTIFACT_CORRUPTED_ON_DISK", digest)
        else:
            tmp_path = path.with_suffix(".json.tmp")
            tmp_path.write_bytes(serialized)
            tmp_path.replace(path)
        return StoredModelArtifact(
            artifact_hash=digest,
            artifact_kind=envelope["artifact_kind"],
            model_version=envelope["model_version"],
            head_spec_hash=head_spec_hash,
            training_cutoff_at=training_cutoff_at.astimezone(UTC),
            parameters=envelope["parameters"],
            storage_path=path,
        )

    def load_artifact(
        self,
        artifact_hash: str,
        *,
        expected_head_spec_hash: str | None = None,
    ) -> StoredModelArtifact:
        """Load and verify a JSON model artifact by its SHA-256 content hash."""
        path = self._artifact_path(artifact_hash)
        if not path.is_file():
            raise ModelArtifactError("MODEL_ARTIFACT_NOT_FOUND", artifact_hash)
        try:
            payload = json.loads(path.read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ModelArtifactError("MODEL_ARTIFACT_PARSE_FAILED", artifact_hash) from exc
        if not isinstance(payload, dict):
            raise ModelArtifactError("MODEL_ARTIFACT_INVALID_OBJECT", artifact_hash)
        actual_hash = canonical_json_hash(payload)
        if not compare_digest(actual_hash, artifact_hash):
            raise ModelArtifactError("MODEL_ARTIFACT_HASH_MISMATCH", artifact_hash)
        head_hash = str(payload.get("head_spec_hash") or "")
        if expected_head_spec_hash is not None and not compare_digest(
            head_hash, expected_head_spec_hash
        ):
            raise ModelArtifactError("MODEL_ARTIFACT_HEAD_MISMATCH", head_hash)
        cutoff_raw = payload.get("training_cutoff_at")
        if not isinstance(cutoff_raw, str):
            raise ModelArtifactError("MODEL_ARTIFACT_CUTOFF_MISSING", artifact_hash)
        cutoff_dt = datetime.fromisoformat(cutoff_raw)
        if cutoff_dt.tzinfo is None or cutoff_dt.utcoffset() is None:
            raise ModelArtifactError("MODEL_ARTIFACT_CUTOFF_NAIVE", artifact_hash)
        params = payload.get("parameters")
        if not isinstance(params, Mapping):
            raise ModelArtifactError("MODEL_ARTIFACT_PARAMETERS_INVALID", artifact_hash)
        return StoredModelArtifact(
            artifact_hash=artifact_hash,
            artifact_kind=str(payload.get("artifact_kind") or ""),
            model_version=str(payload.get("model_version") or ""),
            head_spec_hash=head_hash,
            training_cutoff_at=cutoff_dt.astimezone(UTC),
            parameters=params,
            storage_path=path,
        )
