"""Explicit, immutable option-cost inputs used by exact-contract outcomes (IT209-14)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

_RATE_FIELDS = (
    "commission_rate",
    "exchange_fee_rate",
    "entry_slippage_rate",
    "exit_slippage_rate",
    "funding_cost_rate",
    "exercise_settlement_cost_rate",
    "other_cost_rate",
)

_PER_CONTRACT_FEE_MAP: tuple[tuple[str, str], ...] = (
    ("per_contract_commission", "commission_rate"),
    ("per_contract_exchange_fee", "exchange_fee_rate"),
    ("per_contract_exercise_fee", "exercise_settlement_cost_rate"),
    ("per_contract_fee", "other_cost_rate"),
)


@dataclass(frozen=True, slots=True)
class OptionCostSnapshot:
    """All cost rates already normalized to one long-contract premium return.

    Each field is mandatory even when its value is zero.  That distinction
    prevents an incomplete source payload from being mistaken for a zero-cost
    market and keeps future replays tied to the original cost model version.
    """

    cost_model_version: str
    commission_rate: float
    exchange_fee_rate: float
    entry_slippage_rate: float
    exit_slippage_rate: float
    funding_cost_rate: float
    exercise_settlement_cost_rate: float
    other_cost_rate: float

    @property
    def total_cost_rate(self) -> float:
        return sum(getattr(self, field_name) for field_name in _RATE_FIELDS)

    def to_payload(self) -> dict[str, float | str]:
        return {
            "cost_model_version": self.cost_model_version,
            **{field_name: getattr(self, field_name) for field_name in _RATE_FIELDS},
            "total_cost_rate": self.total_cost_rate,
        }


def normalize_per_contract_fee_to_rate(
    *,
    per_contract_fee: float,
    entry_ask: float,
    contract_multiplier: float,
) -> float | None:
    """Convert a fixed per-contract fee (e.g. CNY/contract) into a premium ratio cost."""
    if (
        not math.isfinite(per_contract_fee)
        or not math.isfinite(entry_ask)
        or not math.isfinite(contract_multiplier)
        or per_contract_fee < 0.0
        or entry_ask <= 0.0
        or contract_multiplier <= 0.0
    ):
        return None
    notional_premium = entry_ask * contract_multiplier
    if notional_premium <= 0.0:
        return None
    return float(per_contract_fee / notional_premium)


def parse_option_cost_snapshot(
    value: object,
    *,
    entry_ask: float | None = None,
    contract_multiplier: float | None = None,
) -> tuple[OptionCostSnapshot | None, str | None]:
    """Require every declared cost rather than quietly filling in zeros.

    Also supports normalizing explicit fixed ``per_contract_*`` fees into
    ratio units when ``entry_ask`` and ``contract_multiplier`` (or payload
    ``reference_premium`` and ``contract_multiplier``) are supplied.
    """
    if not isinstance(value, Mapping):
        return None, "OPTION.COST_SNAPSHOT_MISSING"
    version = value.get("cost_model_version")
    if not isinstance(version, str) or not version.strip():
        return None, "OPTION.COST_SNAPSHOT_INCOMPLETE"

    eff_ask = (
        entry_ask
        if entry_ask is not None
        else _positive(value.get("reference_premium") or value.get("entry_ask"))
    )
    eff_mult = (
        contract_multiplier
        if contract_multiplier is not None
        else _positive(value.get("contract_multiplier") or value.get("multiplier"))
    )

    per_contract_additions: dict[str, float] = {}
    for fee_key, target_rate_field in _PER_CONTRACT_FEE_MAP:
        if fee_key not in value or value[fee_key] is None:
            continue
        raw_fee = _rate(value[fee_key])
        if raw_fee is None:
            return None, "OPTION.COST_SNAPSHOT_INVALID"
        if raw_fee == 0.0:
            per_contract_additions[target_rate_field] = (
                per_contract_additions.get(target_rate_field, 0.0) + 0.0
            )
            continue
        if eff_ask is None or eff_mult is None:
            return None, "OPTION.COST_SNAPSHOT_PER_CONTRACT_DENOMINATOR_MISSING"
        converted = normalize_per_contract_fee_to_rate(
            per_contract_fee=raw_fee,
            entry_ask=eff_ask,
            contract_multiplier=eff_mult,
        )
        if converted is None:
            return None, "OPTION.COST_SNAPSHOT_INVALID"
        per_contract_additions[target_rate_field] = (
            per_contract_additions.get(target_rate_field, 0.0) + converted
        )

    rates: dict[str, float] = {}
    for field_name in _RATE_FIELDS:
        if field_name in value:
            rate = _rate(value[field_name])
            if rate is None:
                return None, "OPTION.COST_SNAPSHOT_INVALID"
            rates[field_name] = rate + per_contract_additions.get(field_name, 0.0)
        elif field_name in per_contract_additions:
            rates[field_name] = per_contract_additions[field_name]
        else:
            return None, "OPTION.COST_SNAPSHOT_INCOMPLETE"
    return (
        OptionCostSnapshot(cost_model_version=version.strip(), **rates),
        None,
    )


def _rate(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed) or parsed < 0:
        return None
    return parsed


def _positive(value: object) -> float | None:
    parsed = _rate(value)
    return parsed if parsed is not None and parsed > 0.0 else None
