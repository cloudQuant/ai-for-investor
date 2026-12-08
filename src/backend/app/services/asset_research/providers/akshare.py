"""Approved AkShare-backed providers for Iteration 192 pilot assets.

These adapters collect only explicit, source-mapped fields.  They never infer
an identity or fabricate a quote, curve, cashflow or calendar.  AkShare is an
open-source aggregation wrapper; the provider still declares the concrete
upstream hosts and freezes ``RESEARCH_ONLY`` source provenance in every raw snapshot.
Production must enable this provider only after the matching ``asset_data_source_registry`` rows and manifests are imported.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.services.asset_research.providers.akshare_parts.bond import (
    AkShareBondProvider as AkShareBondProvider,
)
from app.services.asset_research.providers.akshare_parts.bond import (
    _parse_coupon_rates as _parse_coupon_rates,
)
from app.services.asset_research.providers.akshare_parts.bond import (
    _parse_payment_dates as _parse_payment_dates,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _BOND_ALLOWED_HOSTS as _BOND_ALLOWED_HOSTS,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _CRYPTO_ALLOWED_HOSTS as _CRYPTO_ALLOWED_HOSTS,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _FUND_ALLOWED_HOSTS as _FUND_ALLOWED_HOSTS,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _FUTURES_ALLOWED_HOSTS as _FUTURES_ALLOWED_HOSTS,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _FX_ALLOWED_HOSTS as _FX_ALLOWED_HOSTS,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _MIDNIGHT as _MIDNIGHT,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _OPTION_ALLOWED_HOSTS as _OPTION_ALLOWED_HOSTS,
)
from app.services.asset_research.providers.akshare_parts.common import (
    BOND_SOURCE_ID as BOND_SOURCE_ID,
)
from app.services.asset_research.providers.akshare_parts.common import (
    CRYPTO_SOURCE_ID as CRYPTO_SOURCE_ID,
)
from app.services.asset_research.providers.akshare_parts.common import (
    FUND_SOURCE_ID as FUND_SOURCE_ID,
)
from app.services.asset_research.providers.akshare_parts.common import (
    FUTURES_SOURCE_ID as FUTURES_SOURCE_ID,
)
from app.services.asset_research.providers.akshare_parts.common import (
    FX_SOURCE_ID as FX_SOURCE_ID,
)
from app.services.asset_research.providers.akshare_parts.common import (
    OPTION_SOURCE_ID as OPTION_SOURCE_ID,
)
from app.services.asset_research.providers.akshare_parts.common import (
    CurveResult as CurveResult,
)
from app.services.asset_research.providers.akshare_parts.common import (
    QuoteResult as QuoteResult,
)
from app.services.asset_research.providers.akshare_parts.common import (
    Row as Row,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _as_utc as _as_utc,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _build_observations as _build_observations,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _build_snapshot as _build_snapshot,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _calendar_sessions as _calendar_sessions,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _history_rows as _history_rows,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _json_safe as _json_safe,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _number as _number,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _parse_date as _parse_date,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _parse_datetime as _parse_datetime,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _row_value as _row_value,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _scalar_fields as _scalar_fields,
)
from app.services.asset_research.providers.akshare_parts.common import (
    _text as _text,
)
from app.services.asset_research.providers.akshare_parts.fund_fx import (
    AkShareFundProvider as AkShareFundProvider,
)
from app.services.asset_research.providers.akshare_parts.fund_fx import (
    AkShareFxProvider as AkShareFxProvider,
)
from app.services.asset_research.providers.akshare_parts.futures import (
    AkShareFuturesProvider as AkShareFuturesProvider,
)
from app.services.asset_research.providers.akshare_parts.option_crypto import (
    AkShareCompositeProvider as AkShareCompositeProvider,
)
from app.services.asset_research.providers.akshare_parts.option_crypto import (
    AkShareCryptoProvider as AkShareCryptoProvider,
)
from app.services.asset_research.providers.akshare_parts.option_crypto import (
    AkShareOptionProvider as AkShareOptionProvider,
)
from app.services.asset_research.providers.akshare_parts.pit_vintage import (
    ObservedFact as ObservedFact,
)
from app.services.asset_research.providers.akshare_parts.pit_vintage import (
    build_observed_fact as build_observed_fact,
)
from app.services.asset_research.providers.akshare_parts.pit_vintage import (
    daily_bar_available_at as daily_bar_available_at,
)
from app.services.asset_research.providers.akshare_parts.pit_vintage import (
    select_pit_vintage_facts as select_pit_vintage_facts,
)


def _akshare_module() -> Any:
    import akshare as ak

    return ak


def _now_utc() -> datetime:
    return datetime.now(UTC)
