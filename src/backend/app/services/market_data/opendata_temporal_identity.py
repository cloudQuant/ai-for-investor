"""Bounded AFI temporal-identity client delegating wire logic to ``opendata_client``."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import httpx
from opendata_client.afi_identity import (
    API_KEY_RE,
    CONFIG_INVALID,
    IDENTITY_ERROR_CODES,
    MAX_REQUEST_BYTES,
    MAX_RESPONSE_BYTES,
    MAX_SEGMENTS,
    PROTOCOL_INVALID,
    SHA256_RE,
    TemporalIdentityPair,
    TemporalIdentityResolution,
    TemporalIdentitySegment,
    resolve_v1_temporal_identity,
    resolve_v2_temporal_identity,
    valid_identity_identifier,
    validate_identity_limits,
    validate_identity_origin,
    validate_identity_selector,
)

from app.services.market_data.opendata_credentials import OpendataCredentials


class OpendataTemporalIdentityError(RuntimeError):
    """Fixed-code client failure that never contains upstream or credential text."""

    def __init__(self, code: str) -> None:
        self.code = (
            code if isinstance(code, str) and code in IDENTITY_ERROR_CODES else PROTOCOL_INVALID
        )
        super().__init__(self.code)


@dataclass(frozen=True, slots=True)
class OpendataTemporalIdentityPin:
    dataset_id: str
    source_id: str
    authority_id: str
    registry_id: str
    reference_version: str
    snapshot_sha256: str

    def __post_init__(self) -> None:
        ids = (
            self.dataset_id,
            self.source_id,
            self.authority_id,
            self.registry_id,
            self.reference_version,
        )
        if any(not valid_identity_identifier(v) for v in ids) or (
            not isinstance(self.snapshot_sha256, str)
            or SHA256_RE.fullmatch(self.snapshot_sha256) is None
        ):
            raise OpendataTemporalIdentityError(CONFIG_INVALID)


@dataclass(frozen=True, slots=True)
class OpendataTemporalIdentityConfig:
    credentials: OpendataCredentials = field(repr=False)
    pin: OpendataTemporalIdentityPin
    protocol: str = "v2"
    strict_pin: bool = False
    _base_url: str = field(init=False, repr=False)
    _api_key: str = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if (
            type(self.credentials) is not OpendataCredentials
            or type(self.pin) is not OpendataTemporalIdentityPin
            or self.protocol not in {"v1", "v2"}
            or not isinstance(self.strict_pin, bool)
        ):
            raise OpendataTemporalIdentityError(CONFIG_INVALID)
        key = self.credentials.api_key
        if not isinstance(key, str) or API_KEY_RE.fullmatch(key) is None:
            raise OpendataTemporalIdentityError(CONFIG_INVALID)
        origin = validate_identity_origin(
            self.credentials.base_url, error_cls=OpendataTemporalIdentityError
        )
        object.__setattr__(self, "_base_url", origin)
        object.__setattr__(self, "_api_key", key)


@dataclass(frozen=True, slots=True)
class OpendataTemporalIdentityLimits:
    max_request_bytes: int = MAX_REQUEST_BYTES
    max_response_bytes: int = MAX_RESPONSE_BYTES
    max_segments: int = MAX_SEGMENTS
    deadline_seconds: float = 5.0
    request_timeout_seconds: float = 2.0

    def __post_init__(self) -> None:
        validate_identity_limits(
            max_request_bytes=self.max_request_bytes,
            max_response_bytes=self.max_response_bytes,
            max_segments=self.max_segments,
            deadline_seconds=self.deadline_seconds,
            request_timeout_seconds=self.request_timeout_seconds,
            error_cls=OpendataTemporalIdentityError,
        )


class OpendataTemporalIdentityClient:
    """Resolve explicitly requested pairs or instruments through ``opendata_client``."""

    def __init__(
        self,
        config: OpendataTemporalIdentityConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        limits: OpendataTemporalIdentityLimits | None = None,
    ) -> None:
        if (
            type(config) is not OpendataTemporalIdentityConfig
            or (transport is not None and not isinstance(transport, httpx.AsyncBaseTransport))
            or (limits is not None and type(limits) is not OpendataTemporalIdentityLimits)
        ):
            raise OpendataTemporalIdentityError(CONFIG_INVALID)
        self._config, self._transport = config, transport
        self._limits = limits or OpendataTemporalIdentityLimits()

    async def resolve_pair(
        self, *, exchange: str, symbol: str, window_start: date, window_end_exclusive: date
    ) -> TemporalIdentityResolution:
        return await self._dispatch(exchange, symbol, None, window_start, window_end_exclusive)

    async def resolve_instrument(
        self, *, instrument_id: str, window_start: date, window_end_exclusive: date
    ) -> TemporalIdentityResolution:
        return await self._dispatch(None, None, instrument_id, window_start, window_end_exclusive)

    async def _dispatch(
        self,
        exchange: str | None,
        symbol: str | None,
        instrument_id: str | None,
        ws_in: date,
        we_in: date,
    ) -> TemporalIdentityResolution:
        subj, v_ex, v_sym, v_iid, ws, we = validate_identity_selector(
            exchange=exchange,
            symbol=symbol,
            instrument_id=instrument_id,
            window_start=ws_in,
            window_end_exclusive=we_in,
            error_cls=OpendataTemporalIdentityError,
        )
        common = {
            "origin": self._config._base_url,
            "api_key": self._config._api_key,
            "pin": self._config.pin,
            "subject": subj,
            "exchange": v_ex,
            "symbol": v_sym,
            "instrument_id": v_iid,
            "window_start": ws,
            "window_end_exclusive": we,
            "request_timeout_seconds": self._limits.request_timeout_seconds,
            "max_segments": self._limits.max_segments,
            "transport": self._transport,
            "error_cls": OpendataTemporalIdentityError,
        }
        if self._config.protocol == "v1":
            return await resolve_v1_temporal_identity(**common, strict_pin=self._config.strict_pin)
        return await resolve_v2_temporal_identity(
            **common,
            max_request_bytes=self._limits.max_request_bytes,
            max_response_bytes=self._limits.max_response_bytes,
            deadline_seconds=self._limits.deadline_seconds,
        )


__all__ = [
    "OpendataTemporalIdentityClient",
    "OpendataTemporalIdentityConfig",
    "OpendataTemporalIdentityError",
    "OpendataTemporalIdentityLimits",
    "OpendataTemporalIdentityPin",
    "TemporalIdentityPair",
    "TemporalIdentityResolution",
    "TemporalIdentitySegment",
]
