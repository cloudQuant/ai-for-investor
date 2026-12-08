"""OpenData static provider contracts (daily + minute bars + v1/v2 benchmark routes)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from types import MappingProxyType
from typing import Any

from opendata_client._afi_snapshot_wire import (
    has_complete_business_history_coverage as has_complete_business_history_coverage,
)

from app.services.market_data.dataset_contracts import FAMILY_CONTRACT_VERSION
from app.services.market_data.provider_contracts import (
    AKSHARE_HALF_OPEN_WINDOW_SEMANTICS,
    AKSHARE_ROW_NORMALIZER_ID,
    AKSHARE_UTC_DATE_NORMALIZER_ID,
    OPENDATA_HISTORICAL_KLINE_REQUEST_TRANSFORM_ID,
    OPENDATA_PROVIDER_CONTRACT_VERSION,
    OPENDATA_STATIC_ENDPOINT_RESOLVER_ID,
    THS_CLOSED_WINDOW_SEMANTICS,
    THS_MILLIS_TIMESTAMP_NORMALIZER_ID,
    ProviderContract,
    ProviderContractError,
    ProviderContractRegistry,
    ProviderResponseFieldProfile,
)
from app.services.market_data.providers import MarketDataProviderRequest

OPENDATA_STOCK_DAILY_ENDPOINT = "/api/v1/data/equity/stock_daily"
OPENDATA_STOCK_MINUTE_ENDPOINT = "/api/v1/data/minute/equity/stock_minute"
OPENDATA_INDEX_BENCHMARK_V1_ENDPOINT = "/api/v1/data/index/index_daily"
OPENDATA_INDEX_BENCHMARK_FAMILY_ID = "risk.index_benchmark"
OPENDATA_INDEX_BENCHMARK_FAMILY_VERSION = "risk-index-benchmark-published-v2"
OPENDATA_INDEX_BENCHMARK_ROUTE_ID = "opendata-index-benchmark-published-v2"
OPENDATA_INDEX_BENCHMARK_PROVIDER_ENDPOINT = (
    "GET /api/v2/datasets/{dataset_id}/coverage; "
    "POST /api/v2/snapshots; GET /api/v2/datasets/{dataset_id}/records"
)
OPENDATA_INDEX_BENCHMARK_DATASETS: Mapping[str, tuple[str, str]] = MappingProxyType(
    {
        "hs300": ("000300.SH", "cn.csi300.index.daily"),
        "csi500": ("000905.SH", "cn.csi500.index.daily"),
        "csi800": ("000906.SH", "cn.csi800.index.daily"),
    }
)
OPENDATA_INDEX_BENCHMARK_DATASET_IDS = frozenset(
    ds for _, ds in OPENDATA_INDEX_BENCHMARK_DATASETS.values()
)
OPENDATA_SUPPORTED_FREQUENCIES = frozenset({"1d"})
OPENDATA_MINUTE_FREQUENCIES = frozenset({"1m", "5m", "15m", "30m", "60m"})
OPENDATA_ALL_BAR_FREQUENCIES = OPENDATA_SUPPORTED_FREQUENCIES | OPENDATA_MINUTE_FREQUENCIES
OPENDATA_MAX_PAGE_SIZE = 1000
OPENDATA_MAX_ROWS = 50_000

_ADJUSTMENT_MAP: Mapping[str, str] = MappingProxyType(
    {"unadjusted": "none", "qfq": "qfq", "hfq": "hfq"}
)
OPENDATA_RESPONSE_FIELD_ALIASES: Mapping[str, str] = MappingProxyType(
    {
        "open": "open",
        "high": "high",
        "low": "low",
        "close": "close",
        "volume": "volume",
        "amount": "turnover",
        "turnover": "turnover",
        "change_pct": "change_pct",
        "change": "change",
        "turnover_rate": "turnover_rate",
        "previous_close": "previous_close",
    }
)
_STOCK_FIELD_PROFILE = ProviderResponseFieldProfile(
    profile_id="stock-bars-opendata-v1",
    required_fields=("close",),
    optional_fields=("open", "high", "low", "volume", "turnover", "change_pct", "turnover_rate"),
    mapped_fields=frozenset(OPENDATA_RESPONSE_FIELD_ALIASES.values()),
)


def opendata_adjustment(request: MarketDataProviderRequest) -> str:
    if request.adjustment is None or request.adjustment not in _ADJUSTMENT_MAP:
        raise ProviderContractError("PROVIDER_CONTRACT_ADJUSTMENT_UNSUPPORTED")
    return _ADJUSTMENT_MAP[request.adjustment]


def _bar_contract(
    contract_id: str,
    route_id: str,
    frequencies: frozenset[str],
    ts_col: str,
    endpoint: str,
    ts_norm: str,
    win_sem: str,
) -> ProviderContract:
    return ProviderContract(
        contract_id=contract_id,
        contract_version=OPENDATA_PROVIDER_CONTRACT_VERSION,
        provider="opendata",
        route_id=route_id,
        family_id="stock.realtime",
        family_contract_version=FAMILY_CONTRACT_VERSION,
        asset_type="stock",
        data_kind="bars",
        frequencies=frequencies,
        markets=frozenset({"CN-SSE", "CN-SZSE"}),
        supported_adjustments=frozenset({"unadjusted", "qfq", "hfq"}),
        supported_price_bases=frozenset({"close"}),
        supported_currencies=frozenset({"CNY"}),
        supported_units=frozenset({"share"}),
        field_profile=_STOCK_FIELD_PROFILE,
        response_field_aliases=OPENDATA_RESPONSE_FIELD_ALIASES,
        timestamp_columns=(ts_col,),
        symbol_columns=("symbol",),
        identity_proof="response_symbol",
        source_policy_required=True,
        client_filters_window=True,
        request_transform_id=OPENDATA_HISTORICAL_KLINE_REQUEST_TRANSFORM_ID,
        endpoint_resolver_id=OPENDATA_STATIC_ENDPOINT_RESOLVER_ID,
        endpoints=frozenset({endpoint}),
        normalizer_id=AKSHARE_ROW_NORMALIZER_ID,
        timestamp_normalizer_id=ts_norm,
        window_semantics=win_sem,
    )


OPENDATA_PROVIDER_CONTRACTS: tuple[ProviderContract, ...] = (
    _bar_contract(
        "opendata.stock.daily.contract-v1",
        "opendata-stock-daily-v1",
        OPENDATA_SUPPORTED_FREQUENCIES,
        "trade_date",
        OPENDATA_STOCK_DAILY_ENDPOINT,
        AKSHARE_UTC_DATE_NORMALIZER_ID,
        THS_CLOSED_WINDOW_SEMANTICS,
    ),
)
OPENDATA_PROVIDER_CONTRACT_REGISTRY = ProviderContractRegistry(OPENDATA_PROVIDER_CONTRACTS)
OPENDATA_MINUTE_PROVIDER_CONTRACT = _bar_contract(
    "opendata.stock.minute.contract-v1",
    "opendata-stock-minute-v1",
    OPENDATA_MINUTE_FREQUENCIES,
    "timestamp",
    OPENDATA_STOCK_MINUTE_ENDPOINT,
    THS_MILLIS_TIMESTAMP_NORMALIZER_ID,
    AKSHARE_HALF_OPEN_WINDOW_SEMANTICS,
)
OPENDATA_MINUTE_CONTRACT_REGISTRY = ProviderContractRegistry((OPENDATA_MINUTE_PROVIDER_CONTRACT,))


def prepare_opendata_historical_request(
    contract: ProviderContract, request: MarketDataProviderRequest
) -> Mapping[str, Any]:
    if request.frequency not in OPENDATA_ALL_BAR_FREQUENCIES:
        raise ProviderContractError("PROVIDER_CONTRACT_FREQUENCY_UNSUPPORTED")
    if request.start_at >= request.end_at:
        raise ProviderContractError("PROVIDER_CONTRACT_WINDOW_INVALID")
    if contract.contract_id == "opendata.stock.daily.contract-v1":
        if request.frequency not in OPENDATA_SUPPORTED_FREQUENCIES:
            raise ProviderContractError("PROVIDER_CONTRACT_FREQUENCY_UNSUPPORTED")
        return {
            "symbols": request.provider_symbol,
            "start": request.start_at.date().isoformat(),
            "end": (request.end_at - timedelta(days=1)).date().isoformat(),
            "adjust": opendata_adjustment(request),
            "layer": "dwd",
            "source": "auto",
            "page_size": OPENDATA_MAX_PAGE_SIZE,
        }
    if contract.contract_id == "opendata.stock.minute.contract-v1":
        if request.frequency not in OPENDATA_MINUTE_FREQUENCIES:
            raise ProviderContractError("PROVIDER_CONTRACT_FREQUENCY_UNSUPPORTED")
        return {
            "symbols": request.provider_symbol,
            "period": request.frequency,
            "start": request.start_at.isoformat(),
            "end": request.end_at.isoformat(),
            "adjust": opendata_adjustment(request),
            "page_size": OPENDATA_MAX_PAGE_SIZE,
        }
    raise ProviderContractError("PROVIDER_CONTRACT_UNREGISTERED")
