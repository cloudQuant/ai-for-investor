"""Bounded AFI instrument-reference client (v1 REST + Wave 4 v2 snapshot via SDK)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

import httpx
import opendata_client._afi_reference_rules as _rules
from opendata_client._afi_reference_v2 import fetch_v2_instrument_options
from opendata_client.afi_reference import (
    ReferenceCatalogConfig,
    ReferenceCatalogLimits,
    build_reference_options,
    fetch_v1_instrument_options,
    validate_reference_limits,
    validate_reference_origin,
    validate_reference_query,
    validate_reference_registry,
)
from pydantic import JsonValue


class InstrumentReferenceError(RuntimeError):
    """Fixed-code error for safe adapter failures; upstream data is never attached."""

    def __init__(self, code: str) -> None:
        self.code = (
            code
            if isinstance(code, str) and code in _rules.REFERENCE_ERROR_CODES
            else _rules.PROTOCOL_INVALID
        )
        super().__init__(self.code)


def _monotonic_time() -> float:
    return asyncio.get_running_loop().time()


def _validate_registry(rows: list[dict[str, Any]], *, dataset_id: str, deadline: float) -> None:
    validate_reference_registry(
        rows,
        dataset_id=dataset_id,
        deadline=deadline,
        monotonic_fn=_monotonic_time,
        date_cls=date,
        error_cls=InstrumentReferenceError,
    )


def _build_options(
    rows: list[dict[str, Any]],
    pinned: Mapping[str, Any],
    *,
    search: str,
    limit: int,
    effective_on: date | None,
    deadline: float,
) -> dict[str, JsonValue]:
    return build_reference_options(
        rows,
        pinned,
        search=search,
        limit=limit,
        effective_on=effective_on,
        deadline=deadline,
        monotonic_fn=_monotonic_time,
        error_cls=InstrumentReferenceError,
    )


@dataclass(frozen=True, slots=True)
class InstrumentReferenceConfig:
    base_url: str
    api_key: str = field(repr=False)
    dataset_id: str
    source_id: str
    contract_sha256: str
    protocol: str = "v2"

    def __post_init__(self) -> None:
        validate_reference_origin(self.base_url, error_cls=InstrumentReferenceError)
        if (
            not _rules.valid_identifier(self.dataset_id)
            or not _rules.valid_identifier(self.source_id)
            or not _rules.valid_text(self.api_key, maximum=1024)
            or self.api_key != self.api_key.strip()
            or self.protocol not in {"v1", "v2"}
            or (self.protocol == "v2" and _rules.SHA256_RE.fullmatch(self.contract_sha256) is None)
            or (
                self.protocol == "v1"
                and self.contract_sha256 not in {"", "auto"}
                and _rules.SHA256_RE.fullmatch(self.contract_sha256) is None
            )
        ):
            raise InstrumentReferenceError(_rules.CONFIG_INVALID)


@dataclass(frozen=True, slots=True)
class InstrumentReferenceLimits:
    page_size: int = 100
    max_pages: int = 200
    max_rows: int = 20_000
    max_response_bytes: int = 2_097_152
    max_total_bytes: int = 16_777_216
    deadline_seconds: float = 5.0
    request_timeout_seconds: float = 2.0
    ui_limit_max: int = 80

    def __post_init__(self) -> None:
        validate_reference_limits(self._to_sdk(), error_cls=InstrumentReferenceError)

    def _to_sdk(self) -> ReferenceCatalogLimits:
        return ReferenceCatalogLimits(
            self.page_size,
            self.max_pages,
            self.max_rows,
            self.max_response_bytes,
            self.max_total_bytes,
            self.deadline_seconds,
            self.request_timeout_seconds,
            self.ui_limit_max,
        )


class InstrumentReferenceClient:
    """Read and validate OpenData instrument catalog options via ``opendata_client``."""

    def __init__(
        self,
        config: InstrumentReferenceConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], datetime] | None = None,
        limits: InstrumentReferenceLimits | None = None,
    ) -> None:
        if (
            not isinstance(config, InstrumentReferenceConfig)
            or (transport is not None and not isinstance(transport, httpx.AsyncBaseTransport))
            or (clock is not None and not callable(clock))
            or (limits is not None and not isinstance(limits, InstrumentReferenceLimits))
        ):
            raise InstrumentReferenceError(_rules.CONFIG_INVALID)
        self._config, self._transport = config, transport
        self._clock = clock or (lambda: datetime.now(UTC))
        self._limits = limits or InstrumentReferenceLimits()

    async def list_options(
        self, *, search: str = "", limit: int = 80, effective_on: date | None = None
    ) -> dict[str, JsonValue]:
        validate_reference_query(
            search,
            limit,
            effective_on,
            ui_limit_max=self._limits.ui_limit_max,
            error_cls=InstrumentReferenceError,
        )
        cfg = ReferenceCatalogConfig(
            self._config.base_url,
            self._config.api_key,
            self._config.dataset_id,
            self._config.source_id,
            self._config.contract_sha256,
            self._config.protocol,
        )
        sdk_limits = self._limits._to_sdk()
        coro = (
            fetch_v1_instrument_options(
                cfg,
                search=search,
                limit=limit,
                effective_on=effective_on,
                limits=sdk_limits,
                transport=self._transport,
                error_cls=InstrumentReferenceError,
            )
            if self._config.protocol == "v1"
            else fetch_v2_instrument_options(
                cfg,
                search=search,
                limit=limit,
                effective_on=effective_on,
                limits=sdk_limits,
                transport=self._transport,
                clock=self._clock,
                monotonic_fn=_monotonic_time,
                build_options_fn=_build_options,
                validate_registry_fn=_validate_registry,
                error_cls=InstrumentReferenceError,
            )
        )
        try:
            return await asyncio.wait_for(coro, timeout=self._limits.deadline_seconds)
        except (InstrumentReferenceError, asyncio.CancelledError):
            raise
        except TimeoutError:
            raise InstrumentReferenceError(_rules.LIMIT_EXCEEDED) from None
        except Exception:
            raise InstrumentReferenceError(_rules.UNAVAILABLE) from None
