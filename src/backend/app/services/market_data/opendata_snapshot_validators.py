"""Thin AFI adapter delegating snapshot wire validation to ``opendata_client``."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from opendata_client._afi_snapshot_wire import (
    PUBLISHED_SNAPSHOT_MAX_PAGES,
    PUBLISHED_SNAPSHOT_MAX_ROWS,
    PUBLISHED_SNAPSHOT_MAX_TOTAL_BYTES,
    PUBLISHED_SNAPSHOT_PAGE_SIZE,
    PUBLISHED_STOCK_DAILY_DATASET_ID,
    validate_index_coverage_payload,
    validate_index_snapshot_metadata,
    validate_index_snapshot_page,
    validate_next_snapshot_cursor,
    validate_stock_daily_snapshot_page,
)
from opendata_client._afi_snapshot_wire import (
    validate_index_snapshot_request as _sdk_validate_index_request,
)
from opendata_client._afi_snapshot_wire import (
    validate_stock_daily_snapshot_request as _sdk_validate_stock_request,
)

from app.services.market_data.opendata_contracts import (
    OPENDATA_INDEX_BENCHMARK_DATASETS,
    OPENDATA_INDEX_BENCHMARK_FAMILY_ID,
    OPENDATA_INDEX_BENCHMARK_FAMILY_VERSION,
    OPENDATA_INDEX_BENCHMARK_PROVIDER_ENDPOINT,
    OPENDATA_INDEX_BENCHMARK_ROUTE_ID,
)
from app.services.market_data.provider_contracts import ProviderContract
from app.services.market_data.providers import MarketDataProviderRequest


def validate_index_snapshot_request(
    request: MarketDataProviderRequest, dataset_id: str, *, error_cls: type[Exception]
) -> tuple[str, str]:
    if not isinstance(request, MarketDataProviderRequest):
        raise error_cls("OPENDATA_INDEX_SNAPSHOT_REQUEST_INVALID")
    return _sdk_validate_index_request(
        request,
        dataset_id,
        datasets=OPENDATA_INDEX_BENCHMARK_DATASETS,
        route_id=OPENDATA_INDEX_BENCHMARK_ROUTE_ID,
        family_id=OPENDATA_INDEX_BENCHMARK_FAMILY_ID,
        family_version=OPENDATA_INDEX_BENCHMARK_FAMILY_VERSION,
        provider_endpoint=OPENDATA_INDEX_BENCHMARK_PROVIDER_ENDPOINT,
        error_cls=error_cls,
    )


def validate_stock_daily_snapshot_request(
    request: MarketDataProviderRequest,
    publication_id: str,
    *,
    reviewed_contract_fn: Callable[[MarketDataProviderRequest], ProviderContract],
    error_cls: Callable[..., Exception],
) -> tuple[str, str]:
    if not isinstance(request, MarketDataProviderRequest):
        raise error_cls("OPENDATA_STOCK_DAILY_SNAPSHOT_REQUEST_INVALID")
    return _sdk_validate_stock_request(
        request, publication_id, reviewed_contract_fn=reviewed_contract_fn, error_cls=error_cls
    )


__all__ = [
    "PUBLISHED_SNAPSHOT_MAX_PAGES",
    "PUBLISHED_SNAPSHOT_MAX_ROWS",
    "PUBLISHED_SNAPSHOT_MAX_TOTAL_BYTES",
    "PUBLISHED_SNAPSHOT_PAGE_SIZE",
    "PUBLISHED_STOCK_DAILY_DATASET_ID",
    "Mapping",
    "Any",
    "validate_index_coverage_payload",
    "validate_index_snapshot_metadata",
    "validate_index_snapshot_page",
    "validate_index_snapshot_request",
    "validate_next_snapshot_cursor",
    "validate_stock_daily_snapshot_page",
    "validate_stock_daily_snapshot_request",
]
