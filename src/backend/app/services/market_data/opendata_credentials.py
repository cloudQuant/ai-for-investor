"""OpenData API-key credential resolution (``X-API-Key``) without leaking secrets."""

from __future__ import annotations

import os
from collections.abc import Mapping

OPENDATA_API_KEY_ENV = "OPENDATA_API_KEY"
OPENDATA_BASE_URL_ENV = "OPENDATA_BASE_URL"
DEFAULT_OPENDATA_BASE_URL = "http://127.0.0.1:8000"
_CREDENTIAL_MASK = "<redacted>"


class OpendataCredentialsError(RuntimeError):
    """Redacted credential parsing failure."""

    def __init__(self, code: str, *, detail: str | None = None) -> None:
        self.code = code
        self.detail = detail
        super().__init__(code)


class OpendataCredentials:
    """Holder for OpenData API key and service base URL."""

    def __init__(self, api_key: str, *, base_url: str = DEFAULT_OPENDATA_BASE_URL) -> None:
        if not isinstance(api_key, str) or not api_key.strip():
            raise OpendataCredentialsError("OPENDATA_CREDENTIAL_INVALID")
        if not isinstance(base_url, str) or not base_url.strip():
            raise OpendataCredentialsError("OPENDATA_BASE_URL_INVALID")
        cleaned_url = base_url.strip()
        if not cleaned_url.lower().startswith(("http://", "https://")):
            raise OpendataCredentialsError("OPENDATA_BASE_URL_INVALID")
        self._api_key = api_key.strip()
        self.base_url = cleaned_url.rstrip("/")

    @property
    def api_key(self) -> str:
        return self._api_key

    def __repr__(self) -> str:
        return f"OpendataCredentials(api_key={_CREDENTIAL_MASK})"

    def __str__(self) -> str:
        return f"OpendataCredentials(api_key={_CREDENTIAL_MASK})"

    @classmethod
    def from_environment(
        cls, *, environment: Mapping[str, str] | None = None
    ) -> OpendataCredentials | None:
        source = os.environ if environment is None else environment
        raw_key = source.get(OPENDATA_API_KEY_ENV, "").strip()
        if not raw_key:
            return None
        base_url = source.get(OPENDATA_BASE_URL_ENV, DEFAULT_OPENDATA_BASE_URL).strip()
        return cls(raw_key, base_url=base_url or DEFAULT_OPENDATA_BASE_URL)


__all__ = [
    "DEFAULT_OPENDATA_BASE_URL",
    "OPENDATA_API_KEY_ENV",
    "OPENDATA_BASE_URL_ENV",
    "OpendataCredentials",
    "OpendataCredentialsError",
]
