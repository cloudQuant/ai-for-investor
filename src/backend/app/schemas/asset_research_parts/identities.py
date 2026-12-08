"""Instrument identity and horizon specification contracts for asset research."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.asset_research_parts.common import AssetType, IdentityLevel, StrictModel


class StockIdentityDetails(StrictModel):
    kind: Literal["STOCK"] = "STOCK"
    exchange_symbol: str


class BondIdentityDetails(StrictModel):
    kind: Literal["BOND"] = "BOND"
    bond_identity_kind: Literal["ISSUE", "LISTING"]
    isin: str | None = None
    issuer_id: str
    maturity_date: date | None = None
    is_perpetual: bool | None = None
    settlement_calendar_id: str | None = None


class FundIdentityDetails(StrictModel):
    kind: Literal["FUND"] = "FUND"
    fund_identity_kind: Literal["SHARE_CLASS", "LISTING"]
    fund_id: str
    share_class_id: str
    nav_calendar_id: str | None = None
    official_benchmark_id: str | None = None
    dealing_frequency: str | None = None
    dealing_channel: str | None = None
    subscription_cutoff: time | None = None
    redemption_cutoff: time | None = None


class FuturesIdentityDetails(StrictModel):
    kind: Literal["FUTURES"] = "FUTURES"
    product_code: str
    contract_month: str | None = None
    underlying_id: str | None = None
    expiry_at: datetime | None = None
    contract_multiplier: Decimal | None = None
    trading_calendar_id: str
    mapped_contract_id: str | None = None


class OptionIdentityDetails(StrictModel):
    """Immutable terms needed to distinguish and safely value one option contract."""

    kind: Literal["OPTION"] = "OPTION"
    option_contract_id: str = Field(min_length=1, max_length=255)
    exchange: str = Field(min_length=1, max_length=128)
    underlying_instrument_id: str = Field(min_length=1, max_length=512)
    underlying_contract_id: str = Field(min_length=1, max_length=512)
    expiry_at: datetime
    last_trade_at: datetime
    strike: Decimal
    option_right: Literal["CALL", "PUT"]
    exercise_style: Literal["EUROPEAN", "AMERICAN", "OTHER"]
    contract_multiplier: Decimal = Field(gt=0)
    settlement_type: str = Field(min_length=1, max_length=128)
    deliverable: str = Field(min_length=1, max_length=512)
    quote_unit: str = Field(min_length=1, max_length=128)
    tick_size: Decimal = Field(gt=0)
    trading_calendar_id: str = Field(min_length=1, max_length=128)
    automatic_exercise_rule: str = Field(min_length=1, max_length=255)
    position_limit_rule: str = Field(min_length=1, max_length=255)
    margin_rule_version: str = Field(min_length=1, max_length=128)

    @field_validator("expiry_at", "last_trade_at")
    @classmethod
    def normalize_contract_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("option contract timestamp must include a timezone")
        return value.astimezone(UTC)

    @property
    def underlying_id(self) -> str:
        """Compatibility accessor for readers that only need the product reference."""
        return self.underlying_instrument_id


class FxIdentityDetails(StrictModel):
    kind: Literal["FX"] = "FX"
    base_currency: str
    quote_currency: str
    settlement_type: Literal["SPOT", "FORWARD", "NDF"]
    value_date: date | None = None
    expiry_at: datetime | None = None
    contract_multiplier: Decimal | None = None
    settlement_currency: str | None = None
    calendar_id: str
    price_convention: str

    @field_validator("expiry_at")
    @classmethod
    def normalize_contract_timestamp(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("fx contract timestamp must include a timezone")
        return value.astimezone(UTC)


class CryptoAssetIdentityDetails(StrictModel):
    kind: Literal["CRYPTO_ASSET"] = "CRYPTO_ASSET"
    caip_asset_id: str
    chain_id: str
    contract_address_or_native_asset: str


class CryptoProductIdentityDetails(StrictModel):
    kind: Literal["CRYPTO_PRODUCT"] = "CRYPTO_PRODUCT"
    base_asset_id: str
    quote_asset_id: str
    settlement_asset_id: str | None = None
    market_type: Literal["SPOT", "PERPETUAL", "DELIVERY_FUTURE"]
    linear_or_inverse: Literal["LINEAR", "INVERSE", "NOT_APPLICABLE"]
    expiry_at: datetime | None = None


IdentityDetails = Annotated[
    StockIdentityDetails
    | BondIdentityDetails
    | FundIdentityDetails
    | FuturesIdentityDetails
    | OptionIdentityDetails
    | FxIdentityDetails
    | CryptoAssetIdentityDetails
    | CryptoProductIdentityDetails,
    Field(discriminator="kind"),
]


class InstrumentIdentity(StrictModel):
    """Versioned identity that a plugin must resolve before a task may start."""

    asset_type: AssetType
    identity_level: IdentityLevel
    canonical_id: str = Field(min_length=3, max_length=512)
    display_symbol: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    venue: str | None = Field(default=None, max_length=128)
    currency: str | None = Field(default=None, max_length=32)
    timezone: str = Field(default="UTC", max_length=64)
    identifier_type: str = Field(min_length=1, max_length=64)
    identifier_value: str = Field(min_length=1, max_length=255)
    product_type: str | None = Field(default=None, max_length=64)
    metadata_version: str = Field(default="v1", min_length=1, max_length=64)
    details: IdentityDetails

    @field_validator("canonical_id", "display_symbol", "identifier_value")
    @classmethod
    def normalize_identifier_text(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("identity value must not be blank")
        return normalized

    @model_validator(mode="after")
    def validate_asset_specific_identity(self) -> InstrumentIdentity:
        """Keep the public type, identity level and frozen details coherent.

        Master-data rows are the authorization boundary for analysable assets.
        A generic union parser alone would accept a ``bond`` row containing
        fund fields, or a futures ``CONTRACT`` that has no expiry/multiplier.
        Reject those rows before they reach catalog search, schedules or a raw
        snapshot.  This validation deliberately checks identity facts only;
        data availability remains the later quality-gate responsibility.
        """
        details = self.details
        if self.asset_type == "stock":
            if not isinstance(details, StockIdentityDetails):
                raise ValueError("details do not match asset type")
            return self

        if self.asset_type == "bond":
            if not isinstance(details, BondIdentityDetails):
                raise ValueError("details do not match asset type")
            required_level = "ASSET" if details.bond_identity_kind == "ISSUE" else "PRODUCT"
            if self.identity_level != required_level:
                raise ValueError(f"bond {details.bond_identity_kind} requires {required_level}")
            if details.bond_identity_kind == "LISTING" and not self.venue:
                raise ValueError("bond LISTING requires venue")
            return self

        if self.asset_type == "fund":
            if not isinstance(details, FundIdentityDetails):
                raise ValueError("details do not match asset type")
            if self.identity_level != "PRODUCT":
                raise ValueError("fund research requires PRODUCT identity level")
            if details.fund_identity_kind == "LISTING" and not self.venue:
                raise ValueError("fund LISTING requires venue")
            if details.fund_identity_kind == "SHARE_CLASS":
                if self.venue is not None:
                    raise ValueError("fund SHARE_CLASS must not bind venue")
                if (
                    not details.dealing_channel
                    or not details.dealing_frequency
                    or details.subscription_cutoff is None
                    or details.redemption_cutoff is None
                    or not details.nav_calendar_id
                ):
                    raise ValueError(
                        "fund SHARE_CLASS requires dealing channel, cutoffs and nav calendar"
                    )
            return self

        if self.asset_type == "futures":
            if not isinstance(details, FuturesIdentityDetails):
                raise ValueError("details do not match asset type")
            if self.identity_level == "CONTRACT":
                expiry_at = details.expiry_at
                if (
                    not details.contract_month
                    or expiry_at is None
                    or expiry_at.tzinfo is None
                    or details.contract_multiplier is None
                    or details.contract_multiplier <= 0
                ):
                    raise ValueError("futures CONTRACT requires expiry_at and contract_multiplier")
                if not self.venue:
                    raise ValueError("futures CONTRACT requires venue")
            elif self.identity_level not in {"PRODUCT", "SERIES"}:
                raise ValueError("futures requires PRODUCT, CONTRACT or SERIES identity level")
            return self

        if self.asset_type == "option":
            if self.identity_level != "CONTRACT" or not isinstance(details, OptionIdentityDetails):
                raise ValueError("option research requires an exact option CONTRACT identity")
            if self.identifier_value.upper() != details.option_contract_id.upper():
                raise ValueError("option contract id must match the instrument identifier")
            if self.venue and self.venue.upper() != details.exchange.upper():
                raise ValueError("option exchange must match the instrument venue")
            return self

        if self.asset_type == "fx":
            if not isinstance(details, FxIdentityDetails):
                raise ValueError("details do not match asset type")
            if self.currency and self.currency.upper() != details.quote_currency.upper():
                raise ValueError("fx currency must match quote_currency")
            if self.identity_level == "ASSET":
                if self.venue is not None:
                    raise ValueError("fx ASSET must not bind venue")
                if details.settlement_type != "SPOT":
                    raise ValueError("fx ASSET requires SPOT reference identity")
                return self
            if self.identity_level == "PRODUCT":
                if not self.venue:
                    raise ValueError("fx PRODUCT requires venue")
                if details.settlement_type != "SPOT":
                    raise ValueError("fx PRODUCT requires SPOT settlement type")
                if not details.settlement_currency:
                    raise ValueError("fx PRODUCT requires settlement_currency")
                return self
            if self.identity_level != "CONTRACT":
                raise ValueError("fx requires ASSET, PRODUCT or CONTRACT identity level")
            if not self.venue:
                raise ValueError("fx CONTRACT requires venue")
            if details.settlement_type not in {"FORWARD", "NDF"}:
                raise ValueError("fx CONTRACT requires FORWARD or NDF settlement type")
            if not details.settlement_currency:
                raise ValueError("fx CONTRACT requires settlement_currency")
            if details.value_date is None and details.expiry_at is None:
                raise ValueError("fx CONTRACT requires value_date or expiry_at")
            if details.contract_multiplier is None or details.contract_multiplier <= 0:
                raise ValueError("fx CONTRACT requires contract_multiplier")
            return self

        if isinstance(details, CryptoAssetIdentityDetails):
            if self.identity_level != "ASSET":
                raise ValueError("crypto asset requires ASSET identity level")
            if self.venue is not None:
                raise ValueError("crypto asset must not bind a venue")
            return self
        if not isinstance(details, CryptoProductIdentityDetails):
            raise ValueError("details do not match asset type")
        if not self.venue:
            raise ValueError("crypto product requires venue")
        if details.market_type == "DELIVERY_FUTURE":
            if self.identity_level != "CONTRACT":
                raise ValueError("crypto DELIVERY_FUTURE requires CONTRACT identity level")
            if details.expiry_at is None or details.expiry_at.tzinfo is None:
                raise ValueError("crypto DELIVERY_FUTURE requires expiry_at")
            return self
        if self.identity_level != "PRODUCT":
            raise ValueError("crypto SPOT/PERPETUAL requires PRODUCT identity level")
        if details.expiry_at is not None:
            raise ValueError("crypto SPOT/PERPETUAL must not define expiry_at")
        return self

    def matches_frozen_identity(self, other: InstrumentIdentity) -> bool:
        """Return whether another snapshot carries precisely this frozen identity version."""
        return self.model_dump(mode="json") == other.model_dump(mode="json")


class HorizonSpec(StrictModel):
    count: int = Field(default=20, ge=1, le=3660)
    unit: Literal[
        "TRADING_SESSION",
        "TRADING_DAY",
        "BOND_SESSION",
        "FUND_VALUATION_DAY",
        "FX_SESSION",
        "CALENDAR_HOUR",
        "CALENDAR_DAY",
    ] = "TRADING_DAY"
    calendar_id: str = Field(default="UTC", min_length=1, max_length=128)
    entry_rule: str = Field(default="next_eligible_close", min_length=1, max_length=255)
    maturity_rule: str = Field(default="horizon_complete", min_length=1, max_length=255)
