"""Four-switch + minute + temporal identity v1 cutover verification suite (WP6-15 / AC6-25)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.api.data.instrument_reference import build_instrument_reference_catalog
from app.api.data.queries import _source_policies_from_settings
from app.services.market_data.access import (
    MarketDataAccessAuthorizer,
    MarketDataAccessGrant,
    MarketDataPrincipal,
    MarketDataQueryAccess,
    MarketDataSourceAuthorization,
)
from app.services.market_data.dataset_contracts import FAMILY_CONTRACT_VERSION
from app.services.market_data.opendata_contracts import (
    OPENDATA_INDEX_BENCHMARK_FAMILY_ID,
    OPENDATA_INDEX_BENCHMARK_FAMILY_VERSION,
    OPENDATA_INDEX_BENCHMARK_ROUTE_ID,
    OPENDATA_INDEX_BENCHMARK_V1_ENDPOINT,
    OPENDATA_STOCK_DAILY_ENDPOINT,
    OPENDATA_STOCK_MINUTE_ENDPOINT,
)
from app.services.market_data.opendata_credentials import OpendataCredentials
from app.services.market_data.opendata_provider import OpendataProvider, OpendataProviderError
from app.services.market_data.opendata_temporal_identity import (
    OpendataTemporalIdentityClient,
    OpendataTemporalIdentityConfig,
    OpendataTemporalIdentityPin,
)
from app.services.market_data.provider_models import MarketDataProviderRequest
from app.services.market_data.query_cursor import _policy_descriptor_hash
from app.services.risk_analytics.opendata_index_benchmark import (
    OpenDataIndexBenchmarkError,
    OpenDataIndexBenchmarkReader,
)
from app.services.stock_analysis.opendata_financial_archive import (
    OpenDataFinancialArchiveError,
    OpenDataFinancialArchiveReader,
)

CONTRACT_SHA = "a" * 64
CONTENT_SHA = "b" * 64
ATTEST_HEADERS = {
    "Content-Type": "application/json",
    "X-OpenData-Contract-Sha256": CONTRACT_SHA,
    "X-OpenData-Content-Sha256": CONTENT_SHA,
    "X-OpenData-Watermark-Seq": "42",
}


@dataclass(frozen=True)
class _AllSwitchesSettings:
    MARKET_DATA_OPENBB_PROVIDER: str = "yfinance"
    MARKET_DATA_OPENBB_ALLOWED_MARKETS: str = ""
    MARKET_DATA_THS_ENABLED: bool = True
    MARKET_DATA_OPENDATA_ENABLED: bool = True
    MARKET_DATA_OPENDATA_MINUTE_ENABLED: bool = True
    MARKET_DATA_OPENDATA_V1_PROTOCOL_ENABLED: bool = True
    MARKET_DATA_RISK_BENCHMARK_OPENDATA_ENABLED: bool = True
    MARKET_DATA_OPENDATA_INSTRUMENT_CATALOG_ENABLED: bool = True
    MARKET_DATA_OPENDATA_INSTRUMENT_DATASET_ID: str = "cn.equity.instrument_reference"
    MARKET_DATA_OPENDATA_INSTRUMENT_SOURCE_ID: str = "opendata.v1"
    MARKET_DATA_OPENDATA_INSTRUMENT_CONTRACT_SHA256: str = CONTRACT_SHA
    STOCK_ANALYSIS_OPENDATA_FINANCIAL_ARCHIVE_ENABLED: bool = True


class _StubAuthorizer(MarketDataAccessAuthorizer):
    def __init__(self, grant: MarketDataAccessGrant) -> None:
        super().__init__(object())  # type: ignore[arg-type]
        self._grant = grant

    async def revalidate_principal(self, *, principal: MarketDataPrincipal) -> MarketDataPrincipal:
        return principal

    async def authorize_policy(self, **_kwargs: Any) -> MarketDataAccessGrant:
        return self._grant


def test_opendata_service_modules_shrink_at_least_70_percent() -> None:
    """AC6-25: 8 opendata_*.py modules shrink >= 70.0% from 4,387 baseline (<= 1,300 lines)."""
    market_data_dir = Path(__file__).resolve().parents[2] / "app" / "services" / "market_data"
    files = sorted(market_data_dir.glob("opendata_*.py"))
    assert len(files) == 8
    total_lines = sum(len(path.read_text(encoding="utf-8").splitlines()) for path in files)
    baseline_lines = 4387
    reduction_ratio = (baseline_lines - total_lines) / baseline_lines
    assert total_lines <= 1300, f"Expected <= 1300 lines, got {total_lines}"
    assert reduction_ratio >= 0.70, f"Expected >= 70% shrinkage, got {reduction_ratio:.2%}"


@pytest.mark.asyncio
async def test_four_switches_plus_minute_and_temporal_identity_v1_cutover() -> None:
    """AC6-25: All 4 switches + minute + temporal identity run against v1 contracts with attestation."""
    settings = _AllSwitchesSettings()
    policies = _source_policies_from_settings(settings)
    policy = policies.resolve("market-default-v1")
    route_ids = [r.route_id for r in policy.routes]
    assert route_ids == [
        "opendata-stock-daily-v1",
        "opendata-stock-minute-v1",
        OPENDATA_INDEX_BENCHMARK_ROUTE_ID,
    ]
    assert all(r.request_provider == "opendata" for r in policy.routes)
    idx_route = next(r for r in policy.routes if r.route_id == OPENDATA_INDEX_BENCHMARK_ROUTE_ID)
    assert idx_route.provider_endpoint == OPENDATA_INDEX_BENCHMARK_V1_ENDPOINT

    def _v1_handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path == OPENDATA_STOCK_DAILY_ENDPOINT:
            return httpx.Response(
                200,
                headers=ATTEST_HEADERS,
                json={
                    "success": True,
                    "data": {
                        "adjust": req.url.params["adjust"],
                        "page": 1,
                        "page_size": 1000,
                        "count": 1,
                        "columns": [
                            "symbol",
                            "trade_date",
                            "open",
                            "high",
                            "low",
                            "close",
                            "volume",
                            "amount",
                        ],
                        "rows": [
                            {
                                "symbol": "600519",
                                "trade_date": "2026-01-05",
                                "open": 1500.0,
                                "high": 1520.0,
                                "low": 1495.0,
                                "close": 1512.5,
                                "volume": 25000.0,
                                "amount": 37812500.0,
                            }
                        ],
                    },
                },
            )
        if path == OPENDATA_STOCK_MINUTE_ENDPOINT:
            assert req.url.params["period"] == "5m"
            return httpx.Response(
                200,
                headers=ATTEST_HEADERS,
                json={
                    "success": True,
                    "data": {
                        "adjust": req.url.params["adjust"],
                        "page": 1,
                        "page_size": 1000,
                        "count": 1,
                        "columns": [
                            "symbol",
                            "timestamp",
                            "open",
                            "high",
                            "low",
                            "close",
                            "volume",
                            "amount",
                        ],
                        "rows": [
                            {
                                "symbol": "600519",
                                "timestamp": "2026-01-05T01:35:00Z",
                                "open": 1500.0,
                                "high": 1505.0,
                                "low": 1499.0,
                                "close": 1503.0,
                                "volume": 1200.0,
                                "amount": 1803600.0,
                            }
                        ],
                    },
                },
            )
        if path == OPENDATA_INDEX_BENCHMARK_V1_ENDPOINT:
            return httpx.Response(
                200,
                headers=ATTEST_HEADERS,
                json={
                    "success": True,
                    "data": {
                        "page": 1,
                        "page_size": 1000,
                        "count": 2,
                        "columns": [
                            "symbol",
                            "trade_date",
                            "open",
                            "high",
                            "low",
                            "close",
                            "volume",
                        ],
                        "rows": [
                            {
                                "symbol": "000300.SH",
                                "trade_date": "2026-01-05",
                                "open": 3900.0,
                                "high": 3930.0,
                                "low": 3890.0,
                                "close": 3920.5,
                                "volume": 1200000.0,
                            },
                            {
                                "symbol": "000300.SH",
                                "trade_date": "2026-01-06",
                                "open": 3920.5,
                                "high": 3955.0,
                                "low": 3915.0,
                                "close": 3948.0,
                                "volume": 1350000.0,
                            },
                        ],
                    },
                },
            )
        if path == "/api/v1/data/meta/instrument":
            return httpx.Response(
                200,
                headers=ATTEST_HEADERS,
                json={
                    "success": True,
                    "data": {
                        "page": 1,
                        "page_size": 100,
                        "count": 1,
                        "columns": ["symbol", "name", "exchange", "list_date", "status"],
                        "rows": [
                            {
                                "symbol": "600519",
                                "name": "贵州茅台",
                                "exchange": "XSHG",
                                "list_date": "2001-08-27",
                                "status": "active",
                            }
                        ],
                    },
                },
            )
        if path == "/api/v1/data/meta/instruments/resolve":
            return httpx.Response(
                200,
                headers=ATTEST_HEADERS,
                json={
                    "success": True,
                    "data": {
                        "subject": "pair",
                        "exchange": "XSHG",
                        "symbol": "600519",
                        "window": {"start": "2025-01-01", "end_exclusive": "2026-01-10"},
                        "segments": [
                            {
                                "start": "2025-01-01",
                                "end_exclusive": "2026-01-10",
                                "state": "known",
                                "instrument_id": "EQ-CN-600519",
                                "exchange": "XSHG",
                                "symbol": "600519",
                            }
                        ],
                    },
                },
            )
        if path == "/api/v1/data/financial/financial_statement":
            as_of = req.url.params["as_of"]
            all_pit_rows = [
                {
                    "symbol": "600519",
                    "statement_type": req.url.params["statement_type"],
                    "report_period": "2025-09-30",
                    "disclosure_date": "2025-10-26",
                    "revenue": "123123000000.00",
                    "source": "ths_fuyao",
                },
                {
                    "symbol": "600519",
                    "statement_type": req.url.params["statement_type"],
                    "report_period": "2025-12-31",
                    "disclosure_date": "2026-03-30",
                    "revenue": "168000000000.00",
                    "source": "ths_fuyao",
                },
            ]
            pit_rows = [r for r in all_pit_rows if r["disclosure_date"] <= as_of]
            return httpx.Response(
                200,
                headers=ATTEST_HEADERS,
                json={
                    "success": True,
                    "data": {
                        "page": 1,
                        "page_size": 199,
                        "count": len(pit_rows),
                        "columns": [
                            "symbol",
                            "statement_type",
                            "report_period",
                            "disclosure_date",
                            "revenue",
                        ],
                        "rows": pit_rows,
                    },
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(_v1_handler)
    creds = OpendataCredentials(
        "odk_test_v1_cutover_secret_key_1234", base_url="https://opendata.test"
    )

    async with httpx.AsyncClient(transport=transport) as http_client:
        provider = OpendataProvider(
            client=http_client,
            credentials=creds,
            expected_contract_sha256=CONTRACT_SHA,
        )
        # 1a. Switch 1 (Daily Stock Bars v1 + Attestation)
        daily_req = MarketDataProviderRequest(
            query_fingerprint="f" * 64,
            canonical_id="instrument:stock:CN-SSE:600519",
            asset_type="stock",
            provider_symbol="600519",
            market="CN-SSE",
            data_kind="bars",
            frequency="1d",
            start_at=datetime(2026, 1, 5, tzinfo=UTC),
            end_at=datetime(2026, 1, 7, tzinfo=UTC),
            required_fields=frozenset({"close"}),
            provider="opendata",
            adjustment="qfq",
            price_basis="close",
            currency="CNY",
            unit="share",
            source_policy_id="market-default-v1",
            route_id="opendata-stock-daily-v1",
            family_id="stock.realtime",
            family_contract_version=FAMILY_CONTRACT_VERSION,
        )
        daily_res = await provider.fetch(daily_req)
        assert len(daily_res.observations) == 1
        assert daily_res.observations[0].fields["turnover"] == 37812500.0
        assert daily_res.raw_payload["attestation"]["contract_sha256"] == CONTRACT_SHA

        # 1b. Switch 1 + Minute Bars v1 (`opendata-stock-minute-v1`)
        min_req = MarketDataProviderRequest(
            query_fingerprint="e" * 64,
            canonical_id="instrument:stock:CN-SSE:600519",
            asset_type="stock",
            provider_symbol="600519",
            market="CN-SSE",
            data_kind="bars",
            frequency="5m",
            start_at=datetime(2026, 1, 5, 1, 30, tzinfo=UTC),
            end_at=datetime(2026, 1, 5, 2, 0, tzinfo=UTC),
            required_fields=frozenset({"close"}),
            provider="opendata",
            adjustment="qfq",
            price_basis="close",
            currency="CNY",
            unit="share",
            source_policy_id="market-default-v1",
            route_id="opendata-stock-minute-v1",
            family_id="stock.realtime",
            family_contract_version=FAMILY_CONTRACT_VERSION,
            provider_endpoint=OPENDATA_STOCK_MINUTE_ENDPOINT,
        )
        min_res = await provider.fetch(min_req)
        assert len(min_res.observations) == 1
        assert min_res.observations[0].fields["close"] == 1503.0
        assert min_res.raw_payload["attestation"]["watermark_seq"] == 42

        # Attestation mismatch must fail closed
        bad_provider = OpendataProvider(
            client=http_client,
            credentials=creds,
            expected_contract_sha256="f" * 64,
        )
        with pytest.raises(OpendataProviderError) as sha_err:
            await bad_provider.fetch(daily_req)
        assert sha_err.value.code == "OPENDATA_CONTRACT_SHA256_MISMATCH"

        # 2. Switch 2 (Risk Benchmark v1 + Source Grant + Reauthorization)
        v1_idx_route = type(idx_route)(
            route_id=OPENDATA_INDEX_BENCHMARK_ROUTE_ID,
            request_provider="opendata",
            expected_result_provider_ids=frozenset({"opendata"}),
            asset_types=frozenset({"index"}),
            data_kinds=frozenset({"bars"}),
            frequencies=frozenset({"1d"}),
            markets=frozenset({"CN-SSE"}),
            adjustments=frozenset({"not_applicable"}),
            price_bases=frozenset({"close"}),
            currencies=frozenset({None}),
            units=frozenset({"point"}),
            adapter=provider,
            family_id=OPENDATA_INDEX_BENCHMARK_FAMILY_ID,
            family_contract_version=OPENDATA_INDEX_BENCHMARK_FAMILY_VERSION,
            provider_endpoint=OPENDATA_INDEX_BENCHMARK_V1_ENDPOINT,
        )
        v1_policy = type(policy)(
            policy_id="market-default-v1",
            allowed_purposes=frozenset({"display", "backtest"}),
            routes=(v1_idx_route,),
        )
        principal = MarketDataPrincipal(
            principal_id="risk-v1-user",
            principal_scope="principal-v1:risk-v1-user",
            tenant_scope="default",
            roles=("user",),
            permissions=("data:read",),
            entitlement_revision="e" * 64,
        )
        route_auth = MarketDataSourceAuthorization(
            source_registry_id="opendata",
            registry_updated_at="2026-10-26T00:00:00+00:00",
            asset_type="index",
            market="CN-SSE",
            purpose="display",
            license_status="APPROVED",
            allowed_uses=("DISPLAY",),
            jurisdictions=("CN",),
            effective_from="2020-01-01T00:00:00+00:00",
            effective_to=None,
            retention_policy="market-data-v1",
            retention_expires_at=None,
            redistribution_policy="INTERNAL_ONLY",
            principal_scope="principal-v1:risk-v1-user",
            tenant_scope="default",
            entitlement_revision="e" * 64,
            decision="ALLOW",
            descriptor_hash="d" * 64,
        )
        grant = MarketDataAccessGrant(
            principal=principal,
            policy_id="market-default-v1",
            purpose="display",
            policy_descriptor_hash=_policy_descriptor_hash(v1_policy),
            route_authorizations=((OPENDATA_INDEX_BENCHMARK_ROUTE_ID, route_auth),),
        )
        access = MarketDataQueryAccess(
            principal=principal,
            authorizer=_StubAuthorizer(grant),
        )
        idx_reader = OpenDataIndexBenchmarkReader(
            access=access, policy=v1_policy, route=v1_idx_route, grant=grant
        )
        prices = await idx_reader.fetch_prices("hs300", "000300.SH", "2026-01-05", "2026-01-06")
        assert prices == [
            {"date": "2026-01-05", "close": 3920.5},
            {"date": "2026-01-06", "close": 3948.0},
        ]

        # 3. Switch 3 (Instrument Reference Catalog v1)
        cat = build_instrument_reference_catalog(
            settings,
            environment={
                "OPENDATA_API_KEY": creds.api_key,
                "OPENDATA_BASE_URL": creds.base_url,
            },
        )
        assert cat.enabled and cat.client_factory is not None
        cat_client = cat.client_factory()
        object.__setattr__(cat_client, "_transport", transport)
        options = await cat_client.list_options(search="600519", limit=10)
        assert options["total"] == 1  # type: ignore[index]

        # 4. Temporal Identity v1
        ti_client = OpendataTemporalIdentityClient(
            OpendataTemporalIdentityConfig(
                credentials=creds,
                pin=OpendataTemporalIdentityPin(
                    dataset_id="cn.equity.identity",
                    source_id="opendata.v1",
                    authority_id="exchange",
                    registry_id="cn-reg",
                    reference_version="v1",
                    snapshot_sha256=CONTRACT_SHA,
                ),
                protocol="v1",
            ),
            transport=transport,
        )
        ti_res = await ti_client.resolve_pair(
            exchange="XSHG",
            symbol="600519",
            window_start=date(2025, 1, 1),
            window_end_exclusive=date(2026, 1, 10),
        )
        assert len(ti_res.segments) == 1
        assert ti_res.segments[0].instrument_id == "EQ-CN-600519"

        # 5. Switch 4 (Financial Statements v1 PIT with as_of=2026-01-15 -> 0 future-disclosure leak)
        fin_reader = OpenDataFinancialArchiveReader(
            creds,
            client=http_client,
            allowed_hosts={"opendata.test"},
            protocol="v1",
        )
        evidence = await fin_reader.fetch_analysis_evidence(
            instrument_id="600519.SH",
            analysis_date=date(2026, 1, 15),
        )
        assert evidence["protocol"] == "v1"
        assert evidence["contract_sha256"] == CONTRACT_SHA
        assert evidence["future_disclosure_record_count"] == 0
        assert evidence["point_in_time_reconstruction"] == "enforced"
        assert evidence["eligible_for_decision_or_backtest"] is True
        assert all(r["source_disclosure_date"] <= "2026-01-15" for r in evidence["records"])

    # Verify fail-closed if upstream leaks a future disclosure_date > analysis_date
    def _leaking_pit_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers=ATTEST_HEADERS,
            json={
                "success": True,
                "data": {
                    "rows": [
                        {
                            "symbol": "600519",
                            "report_period": "2025-12-31",
                            "disclosure_date": "2026-04-01",
                        }
                    ]
                },
            },
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(_leaking_pit_handler)
    ) as leak_client:
        leak_reader = OpenDataFinancialArchiveReader(
            creds, client=leak_client, allowed_hosts={"opendata.test"}, protocol="v1"
        )
        with pytest.raises(OpenDataFinancialArchiveError) as leak_err:
            await leak_reader.fetch_analysis_evidence(
                instrument_id="600519.SH", analysis_date=date(2026, 1, 15)
            )
        assert leak_err.value.code == "pit_future_disclosure_leak"

    # Verify fail-closed if v1 index response omits attestation headers
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {"page": 1, "page_size": 1000, "count": 0, "rows": []},
                },
            )
        )
    ) as unattested_client:
        unattested_provider = OpendataProvider(client=unattested_client, credentials=creds)
        bad_route = type(v1_idx_route)(
            **{
                **{f: getattr(v1_idx_route, f) for f in v1_idx_route.__dataclass_fields__},
                "adapter": unattested_provider,
            }
        )
        bad_policy = type(v1_policy)(
            policy_id="market-default-v1",
            allowed_purposes=frozenset({"display"}),
            routes=(bad_route,),
        )
        bad_grant = MarketDataAccessGrant(
            principal=principal,
            policy_id="market-default-v1",
            purpose="display",
            policy_descriptor_hash=_policy_descriptor_hash(bad_policy),
            route_authorizations=((OPENDATA_INDEX_BENCHMARK_ROUTE_ID, route_auth),),
        )
        bad_reader = OpenDataIndexBenchmarkReader(
            access=MarketDataQueryAccess(
                principal=principal,
                authorizer=_StubAuthorizer(bad_grant),
            ),
            policy=bad_policy,
            route=bad_route,
            grant=bad_grant,
        )
        with pytest.raises(OpenDataIndexBenchmarkError) as idx_err:
            await bad_reader.fetch_prices("hs300", "000300.SH", "2026-01-05", "2026-01-06")
        assert idx_err.value.code == "opendata_snapshot_contract_mismatch"
