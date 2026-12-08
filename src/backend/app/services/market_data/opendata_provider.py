"""Async OpenData provider adapter delegating wire transport to ``opendata_client``."""

from __future__ import annotations

import json
import math
import time as _time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Any

import httpx
from opendata_client.afi_provider_wire import (
    V1PagedFetchPayload,
    fetch_v1_paged_rows,
    fetch_v2_published_index,
    fetch_v2_published_stock_daily,
    normalize_v1_bar_rows,
)

from app.services.market_data.opendata_contracts import (
    OPENDATA_ALL_BAR_FREQUENCIES,
    OPENDATA_INDEX_BENCHMARK_DATASETS,
    OPENDATA_INDEX_BENCHMARK_V1_ENDPOINT,
    OPENDATA_MAX_PAGE_SIZE,
    OPENDATA_MAX_ROWS,
    OPENDATA_MINUTE_PROVIDER_CONTRACT,
    OPENDATA_PROVIDER_CONTRACT_REGISTRY,
    prepare_opendata_historical_request,
)
from app.services.market_data.opendata_credentials import OpendataCredentials
from app.services.market_data.opendata_snapshot_validators import (
    validate_index_snapshot_request,
    validate_stock_daily_snapshot_request,
)
from app.services.market_data.provider_contracts import ProviderContract, ProviderContractError
from app.services.market_data.providers import (
    MarketDataProviderRequest,
    ProviderFetchResult,
    ProviderMarketObservation,
)

_UTC = UTC
_MAX_PROVENANCE_BYTES = 10 * 1024 * 1024
_MAX_RESPONSE_BYTES = 32 * 1024 * 1024
_MAX_TOTAL_RESPONSE_BYTES = 64 * 1024 * 1024
_DEFAULT_TOTAL_DEADLINE_SECONDS = 60.0
_DEFAULT_RETRY_BACKOFF_SECONDS = 0.25
_MAX_RETRIES = 2
_MAX_RETRY_DELAY_SECONDS = 2.0
_PUBLISHED_SNAPSHOT_PAGE_SIZE = 1000
_PUBLISHED_SNAPSHOT_MAX_PAGES = 100
_PUBLISHED_SNAPSHOT_MAX_ROWS = 50_000
_PUBLISHED_SNAPSHOT_MAX_RESPONSE_BYTES = 8 * 1024 * 1024
_PUBLISHED_SNAPSHOT_MAX_TOTAL_BYTES = 64 * 1024 * 1024
_PUBLISHED_SNAPSHOT_DEADLINE_SECONDS = 60.0

_OPENDATA_REVIEWED_CONTRACTS: Mapping[tuple[str, str], ProviderContract] = MappingProxyType(
    {
        **{(c.provider, c.route_id): c for c in OPENDATA_PROVIDER_CONTRACT_REGISTRY.contracts},
        ("opendata", OPENDATA_MINUTE_PROVIDER_CONTRACT.route_id): OPENDATA_MINUTE_PROVIDER_CONTRACT,
    }
)


class OpendataProviderError(RuntimeError):
    """Stable error code raised by the OpenData provider adapter."""

    def __init__(self, code: str, *, detail: str | None = None) -> None:
        self.code, self.detail = code, detail
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class OpendataPublishedSnapshotResult:
    """One fully paged result tied to a fixed published dataset snapshot."""

    snapshot: Mapping[str, Any]
    coverage: Mapping[str, Any]
    records: tuple[Mapping[str, Any], ...]
    page_count: int


def _monotonic() -> float:
    return _time.monotonic()


def _encode_json(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def _reviewed_contract_for_request(request: MarketDataProviderRequest) -> ProviderContract:
    if request.route_id is None:
        raise ProviderContractError("PROVIDER_CONTRACT_ROUTE_REQUIRED")
    contract = _OPENDATA_REVIEWED_CONTRACTS.get((request.provider, request.route_id))
    if contract is None:
        if any(rid == request.route_id for _, rid in _OPENDATA_REVIEWED_CONTRACTS):
            raise ProviderContractError("PROVIDER_CONTRACT_PROVIDER_MISMATCH")
        raise ProviderContractError("PROVIDER_CONTRACT_UNREGISTERED")
    contract.assert_request_matches(request)
    return contract


class OpendataProvider:
    """In-process async OpenData provider backed by ``opendata_client``."""

    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        credentials: OpendataCredentials | None,
        timeout_seconds: float = 20.0,
        total_deadline_seconds: float = _DEFAULT_TOTAL_DEADLINE_SECONDS,
        max_retries: int = _MAX_RETRIES,
        retry_backoff_seconds: float = _DEFAULT_RETRY_BACKOFF_SECONDS,
        max_response_bytes: int = _MAX_RESPONSE_BYTES,
        max_total_response_bytes: int = _MAX_TOTAL_RESPONSE_BYTES,
        expected_contract_sha256: str | None = None,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be a finite positive number")
        if not math.isfinite(total_deadline_seconds) or total_deadline_seconds <= 0:
            raise ValueError("total_deadline_seconds must be a finite positive number")
        if (
            isinstance(max_retries, bool)
            or not isinstance(max_retries, int)
            or not 0 <= max_retries <= _MAX_RETRIES
        ):
            raise ValueError(f"max_retries must be between 0 and {_MAX_RETRIES}")
        if (
            not math.isfinite(retry_backoff_seconds)
            or not 0 <= retry_backoff_seconds <= _MAX_RETRY_DELAY_SECONDS
        ):
            raise ValueError(
                f"retry_backoff_seconds must be between 0 and {_MAX_RETRY_DELAY_SECONDS}"
            )
        self._client, self._credentials = client, credentials
        self._timeout_seconds, self._total_deadline_seconds = (
            timeout_seconds,
            total_deadline_seconds,
        )
        self._max_retries, self._retry_backoff_seconds = max_retries, retry_backoff_seconds
        self._max_response_bytes, self._max_total_response_bytes = (
            max_response_bytes,
            max_total_response_bytes,
        )
        self._expected_contract_sha256 = expected_contract_sha256

    @classmethod
    def from_environment(cls, *, require_config: bool = False) -> OpendataProvider | None:
        if not isinstance(require_config, bool):
            raise TypeError("require_config must be a bool")
        credentials = OpendataCredentials.from_environment()
        if credentials is None and not require_config:
            return None
        return cls(client=httpx.AsyncClient(trust_env=False), credentials=credentials)

    def _v1_kwargs(self, request_id: str, shell_bytes: int, **extra: Any) -> dict[str, Any]:
        assert self._credentials is not None
        return {
            "base_url": self._credentials.base_url,
            "api_key": self._credentials.api_key,
            "request_id": request_id,
            "provenance_shell_bytes": shell_bytes,
            "max_page_size": OPENDATA_MAX_PAGE_SIZE,
            "max_rows": OPENDATA_MAX_ROWS,
            "max_provenance_bytes": _MAX_PROVENANCE_BYTES,
            "max_response_bytes": self._max_response_bytes,
            "max_total_response_bytes": self._max_total_response_bytes,
            "timeout_seconds": self._timeout_seconds,
            "total_deadline_seconds": self._total_deadline_seconds,
            "max_retries": self._max_retries,
            "retry_backoff_seconds": self._retry_backoff_seconds,
            "expected_contract_sha256": self._expected_contract_sha256,
            "monotonic_fn": _monotonic,
            "error_cls": OpendataProviderError,
            **extra,
        }

    def _v2_kwargs(self, request_id: str, start_date: str, end_date: str) -> dict[str, Any]:
        assert self._credentials is not None
        return {
            "base_url": self._credentials.base_url,
            "api_key": self._credentials.api_key,
            "request_id": request_id,
            "start_date": start_date,
            "end_date": end_date,
            "timeout_seconds": self._timeout_seconds,
            "deadline_seconds": _PUBLISHED_SNAPSHOT_DEADLINE_SECONDS,
            "page_size": _PUBLISHED_SNAPSHOT_PAGE_SIZE,
            "max_pages": _PUBLISHED_SNAPSHOT_MAX_PAGES,
            "max_rows": _PUBLISHED_SNAPSHOT_MAX_ROWS,
            "max_response_bytes": _PUBLISHED_SNAPSHOT_MAX_RESPONSE_BYTES,
            "max_total_bytes": _PUBLISHED_SNAPSHOT_MAX_TOTAL_BYTES,
            "monotonic_fn": _monotonic,
            "error_cls": OpendataProviderError,
        }

    async def fetch(self, request: MarketDataProviderRequest) -> ProviderFetchResult:
        if request.provider != "opendata":
            raise OpendataProviderError("OPENDATA_PROVIDER_MISMATCH")
        if request.frequency not in OPENDATA_ALL_BAR_FREQUENCIES:
            raise OpendataProviderError("OPENDATA_FREQUENCY_UNSUPPORTED")
        if self._credentials is None:
            raise OpendataProviderError("OPENDATA_CREDENTIAL_MISSING")
        try:
            contract = _reviewed_contract_for_request(request)
            params = prepare_opendata_historical_request(contract, request)
        except ProviderContractError as exc:
            raise OpendataProviderError("OPENDATA_CONTRACT_INVALID", detail=exc.code) from exc

        shell: dict[str, Any] = {
            "request": {**request.dto_payload, "request_id": request.request_id},
            "provider_contract": dict(contract.summary),
            "opendata_pages": [],
            "response_rows": [],
        }
        fetched = await fetch_v1_paged_rows(
            self._client,
            endpoint=next(iter(contract.endpoints)),
            params=params,
            **self._v1_kwargs(request.request_id, len(_encode_json(shell))),
        )
        retrieved_at = datetime.now(_UTC)
        try:
            norm = normalize_v1_bar_rows(
                fetched.rows,
                timestamp_col=contract.timestamp_columns[0],
                excluded_cols=frozenset({*contract.timestamp_columns, *contract.symbol_columns}),
                provider_symbol=request.provider_symbol,
                start_at=request.start_at,
                end_at=request.end_at,
                client_filters_window=contract.client_filters_window,
                normalize_field_fn=contract.normalized_field_name,
                error_cls=OpendataProviderError,
            )
            observations = [
                ProviderMarketObservation(event_at=ev, available_at=retrieved_at, fields=flds)
                for ev, flds in norm
            ]
            shell["opendata_pages"] = [
                {
                    "page": p.get("page"),
                    "page_size": p.get("page_size"),
                    "count": p.get("count"),
                    "columns": list(p.get("columns") or ()),
                }
                for p in fetched.pages
            ]
            shell["response_rows"] = [list(p.get("rows") or ()) for p in fetched.pages]
            if fetched.attestation.contract_sha256:
                shell["attestation"] = {
                    "contract_sha256": fetched.attestation.contract_sha256,
                    "content_sha256": fetched.attestation.content_sha256,
                    "watermark_seq": fetched.attestation.watermark_seq,
                }
            if len(_encode_json(shell)) > _MAX_PROVENANCE_BYTES:
                raise OpendataProviderError("OPENDATA_PROVENANCE_TOO_LARGE")
        except OpendataProviderError:
            raise
        except Exception as exc:
            raise OpendataProviderError(
                "OPENDATA_RESPONSE_INVALID", detail=exc.__class__.__name__
            ) from exc

        return ProviderFetchResult(
            provider_id="opendata",
            source_revision="opendata-rest-v1",
            retrieved_at=retrieved_at,
            observations=tuple(observations),
            raw_payload=shell,
            request=request,
            warnings=(("OPENDATA_IDENTITY_SOURCE_RESPONSE_BOUND",) if observations else ()),
        )

    async def fetch_v1_index_daily(
        self, request: MarketDataProviderRequest, *, dataset_id: str
    ) -> V1PagedFetchPayload:
        if self._credentials is None:
            raise OpendataProviderError("OPENDATA_CREDENTIAL_MISSING")
        if (
            dict(OPENDATA_INDEX_BENCHMARK_DATASETS.values()).get(request.provider_symbol)
            != dataset_id
            or request.start_at >= request.end_at
        ):
            raise OpendataProviderError("OPENDATA_INDEX_SNAPSHOT_REQUEST_INVALID")
        params = {
            "symbols": request.provider_symbol,
            "start": request.start_at.date().isoformat(),
            "end": (request.end_at - timedelta(days=1)).date().isoformat(),
            "page_size": OPENDATA_MAX_PAGE_SIZE,
        }
        return await fetch_v1_paged_rows(
            self._client,
            endpoint=OPENDATA_INDEX_BENCHMARK_V1_ENDPOINT,
            params=params,
            **self._v1_kwargs(request.request_id, 128, require_adjust_echo=False),
        )

    async def fetch_published_index_snapshot(
        self, request: MarketDataProviderRequest, *, dataset_id: str
    ) -> OpendataPublishedSnapshotResult:
        start_date, end_date = validate_index_snapshot_request(
            request, dataset_id, error_cls=OpendataProviderError
        )
        if self._credentials is None:
            raise OpendataProviderError("OPENDATA_CREDENTIAL_MISSING")
        return OpendataPublishedSnapshotResult(
            *await fetch_v2_published_index(
                self._client,
                dataset_id=dataset_id,
                **self._v2_kwargs(request.request_id, start_date, end_date),
            )
        )

    async def fetch_published_stock_daily_snapshot(
        self, request: MarketDataProviderRequest, *, publication_id: str
    ) -> OpendataPublishedSnapshotResult:
        if self._credentials is None:
            if not isinstance(request, MarketDataProviderRequest):
                raise OpendataProviderError("OPENDATA_STOCK_DAILY_SNAPSHOT_REQUEST_INVALID")
            raise OpendataProviderError("OPENDATA_CREDENTIAL_MISSING")
        start_date, end_date = validate_stock_daily_snapshot_request(
            request,
            publication_id,
            reviewed_contract_fn=_reviewed_contract_for_request,
            error_cls=OpendataProviderError,
        )
        return OpendataPublishedSnapshotResult(
            *await fetch_v2_published_stock_daily(
                self._client,
                market=request.market,
                provider_symbol=request.provider_symbol,
                publication_id=publication_id,
                **self._v2_kwargs(request.request_id, start_date, end_date),
            )
        )


__all__ = ["OpendataProvider", "OpendataProviderError", "OpendataPublishedSnapshotResult"]
