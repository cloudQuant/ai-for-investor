"""Read one pinned OpenData stock-daily publication via ``opendata_client`` validators."""

from __future__ import annotations

import re
from collections.abc import Mapping

from opendata_client._afi_stock_wire import (
    STOCK_PAYLOAD_FIELDS,
    validate_stock_daily_publication_request,
    validate_stock_daily_snapshot_result,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.market_data.opendata_contracts import OPENDATA_PROVIDER_CONTRACT_REGISTRY
from app.services.market_data.opendata_provider import (
    OpendataProvider,
    OpendataProviderError,
    OpendataPublishedSnapshotResult,
)
from app.services.market_data.provider_contracts import ProviderContract
from app.services.market_data.provider_models import MarketDataProviderRequest
from app.services.stock_analysis.opendata_snapshot_authorization import StockAnalysisSnapshotScope
from app.services.stock_analysis.stock_daily_snapshot_authorization_adapter import (
    DATASET_ID as _AUTH_DATASET_ID,
)
from app.services.stock_analysis.stock_daily_snapshot_authorization_adapter import (
    SOURCE_ID as _AUTH_SOURCE_ID,
)
from app.services.stock_analysis.stock_daily_snapshot_authorization_adapter import (
    StockDailySnapshotAuthorizationAdapter,
    StockDailySnapshotAuthorizationError,
)

_HEX_64 = re.compile(r"[0-9a-f]{64}")
_PROVIDER_ERRORS = {
    "OPENDATA_CREDENTIAL_MISSING": "opendata_credentials_missing",
    "OPENDATA_UNAUTHORIZED": "opendata_credentials_rejected",
    "OPENDATA_FORBIDDEN": "opendata_dataset_grant_denied",
    "OPENDATA_SNAPSHOT_EXPIRED": "opendata_snapshot_expired",
    "OPENDATA_RESPONSE_TOO_LARGE": "opendata_snapshot_limit_exceeded",
    "OPENDATA_STOCK_DAILY_SNAPSHOT_INCOMPLETE": "opendata_snapshot_incomplete",
    "OPENDATA_STOCK_DAILY_SNAPSHOT_LIMIT_EXCEEDED": "opendata_snapshot_limit_exceeded",
    "OPENDATA_STOCK_DAILY_SNAPSHOT_CURSOR_INVALID": "opendata_snapshot_cursor_invalid",
    "OPENDATA_STOCK_DAILY_SNAPSHOT_PAGE_INVALID": "opendata_snapshot_page_invalid",
}


class OpendataStockDailySnapshotError(RuntimeError):
    """Safe stable failure code for a fixed stock-daily publication read."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _validate_request(request: MarketDataProviderRequest, publication_id: str) -> ProviderContract:
    return validate_stock_daily_publication_request(
        request,
        publication_id,
        request_cls=MarketDataProviderRequest,
        select_contract_fn=OPENDATA_PROVIDER_CONTRACT_REGISTRY.select_for_request,
        error_cls=OpendataStockDailySnapshotError,
    )


class OpendataStockDailySnapshotReader:
    """Read and validate one exact symbol/window/publication tuple."""

    def __init__(
        self,
        provider: OpendataProvider,
        *,
        authorization_adapter: StockDailySnapshotAuthorizationAdapter | None = None,
    ) -> None:
        self._provider = provider
        self._authorization_adapter = authorization_adapter

    async def read(
        self, request: MarketDataProviderRequest, *, publication_id: str
    ) -> OpendataPublishedSnapshotResult:
        contract = _validate_request(request, publication_id)
        return await self._read_validated(request, publication_id=publication_id, contract=contract)

    async def read_authorized(
        self,
        request: MarketDataProviderRequest,
        *,
        publication_id: str,
        content_sha256: str,
        user_id: str,
        session: AsyncSession,
    ) -> OpendataPublishedSnapshotResult:
        contract = _validate_request(request, publication_id)
        if self._authorization_adapter is None:
            raise OpendataStockDailySnapshotError("stock_daily_authorization_unavailable")
        if not isinstance(content_sha256, str) or _HEX_64.fullmatch(content_sha256) is None:
            raise OpendataStockDailySnapshotError("invalid_content_sha256")
        market = {"CN-SSE": "SH", "CN-SZSE": "SZ"}[request.market]
        scope = StockAnalysisSnapshotScope(
            user_id=user_id,
            dataset_id=_AUTH_DATASET_ID,
            source_id=_AUTH_SOURCE_ID,
            instrument_id=f"{request.provider_symbol}.{market}",
            market=market,
            publication_id=publication_id,
            capture_id=content_sha256,
        )
        try:
            receipt = await self._authorization_adapter.authorize(
                session=session, user_id=user_id, scope=scope
            )
        except StockDailySnapshotAuthorizationError as exc:
            raise OpendataStockDailySnapshotError(exc.code) from exc
        result = await self._read_validated(
            request, publication_id=publication_id, contract=contract
        )
        if result.snapshot["content_sha256"] != content_sha256:
            raise OpendataStockDailySnapshotError("opendata_snapshot_content_changed")
        try:
            await self._authorization_adapter.revalidate(
                session=session, user_id=user_id, scope=scope, receipt=receipt
            )
        except StockDailySnapshotAuthorizationError as exc:
            raise OpendataStockDailySnapshotError(exc.code) from exc
        return result

    async def _read_validated(
        self,
        request: MarketDataProviderRequest,
        *,
        publication_id: str,
        contract: ProviderContract,
    ) -> OpendataPublishedSnapshotResult:
        fetch_snapshot = getattr(self._provider, "fetch_published_stock_daily_snapshot", None)
        if not callable(fetch_snapshot):
            raise OpendataStockDailySnapshotError("opendata_route_contract_invalid")
        try:
            result = await fetch_snapshot(request, publication_id=publication_id)
        except OpendataProviderError as exc:
            raise OpendataStockDailySnapshotError(
                _PROVIDER_ERRORS.get(exc.code, "opendata_fetch_failed")
            ) from exc
        except Exception as exc:
            raise OpendataStockDailySnapshotError("opendata_fetch_failed") from exc
        if (
            not isinstance(result, OpendataPublishedSnapshotResult)
            or not isinstance(result.snapshot, Mapping)
            or not isinstance(result.coverage, Mapping)
            or type(result.records) is not tuple
        ):
            raise OpendataStockDailySnapshotError("opendata_snapshot_receipt_invalid")
        validate_stock_daily_snapshot_result(
            snapshot=result.snapshot,
            coverage=result.coverage,
            records=result.records,
            page_count=result.page_count,
            market=request.market,
            provider_symbol=request.provider_symbol,
            start=request.start_at.date(),
            end=request.end_at.date(),
            required_fields=request.required_fields,
            publication_id=publication_id,
            normalized_field_names={
                contract.normalized_field_name(f) for f in STOCK_PAYLOAD_FIELDS
            },
            error_cls=OpendataStockDailySnapshotError,
        )
        return result


__all__ = ["OpendataStockDailySnapshotError", "OpendataStockDailySnapshotReader"]
