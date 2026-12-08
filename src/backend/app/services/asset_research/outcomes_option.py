"""Option contract and directional/IV outcome scoring mixin extracted from outcomes.py (IT209-09)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.schemas.asset_research import InstrumentIdentity
from app.services.asset_research.plugins.option.costs import parse_option_cost_snapshot
from app.services.asset_research.plugins.option.pricing import (
    build_option_pricing_input,
    solve_implied_volatility,
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _decimal(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _field_containers(fields: dict[str, Any]) -> list[dict[str, Any]]:
    containers: list[dict[str, Any]] = [fields]
    for key in (
        "snapshot",
        "market",
        "valuation",
        "bond",
        "fund",
        "futures",
        "option",
        "fx",
        "crypto",
    ):
        value = fields.get(key)
        if isinstance(value, dict):
            containers.append(value)
    return containers


def _nested_value(fields: dict[str, Any], *names: str) -> Decimal | None:
    containers = _field_containers(fields)
    for name in names:
        for container in containers:
            parsed = _decimal(container.get(name))
            if parsed is not None:
                return parsed
    return None


def _nested_boolean(fields: dict[str, Any], name: str) -> bool | None:
    for container in _field_containers(fields):
        value = container.get(name)
        if isinstance(value, bool):
            return value
    return None


def _nested_text(fields: dict[str, Any], name: str) -> str | None:
    for container in _field_containers(fields):
        value = container.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _same_exact_option_contract(
    entry_identity: InstrumentIdentity,
    observed_identity: InstrumentIdentity,
) -> bool:
    if (
        entry_identity.asset_type != "option"
        or observed_identity.asset_type != "option"
        or entry_identity.identity_level != "CONTRACT"
        or observed_identity.identity_level != "CONTRACT"
        or entry_identity.canonical_id != observed_identity.canonical_id
        or entry_identity.metadata_version != observed_identity.metadata_version
    ):
        return False
    return entry_identity.matches_frozen_identity(observed_identity)


@dataclass(frozen=True, slots=True)
class _Score:
    status: str
    reason_codes: list[str]
    maturity_reason: str | None = None
    entry_price: Decimal | None = None
    entry_price_basis: str | None = None
    exit_price: Decimal | None = None
    exit_price_basis: str | None = None
    gross_return: Decimal | None = None
    net_return: Decimal | None = None
    total_cost: Decimal | None = None
    success_label: bool | None = None
    metrics: dict[str, Any] | None = None


class _OptionOutcomeScoringMixin:
    """Option directional, IV, and exact-contract net-profit outcome evaluation."""

    @classmethod
    def _score_option_head(
        cls,
        *,
        outcome_kind: str,
        probabilities: dict[str, float],
        entry_fields: dict[str, Any],
        observed_fields: dict[str, Any],
        entry_identity: InstrumentIdentity | None = None,
        entry_cutoff_at: datetime | None = None,
        observed_identity: InstrumentIdentity | None = None,
        observed_cutoff_at: datetime | None = None,
        cost_snapshot: object = None,
    ) -> _Score | None:
        """Score option directional/IV heads from their own observable, not option P&L."""
        if outcome_kind == "option.underlying_direction":
            entry = _nested_value(
                entry_fields, "underlying_price", "underlying_mark", "underlying_close"
            )
            exit_price = _nested_value(
                observed_fields, "underlying_price", "underlying_mark", "underlying_close"
            )
            if entry is None or exit_price is None:
                return _Score(
                    status="UNSCORABLE", reason_codes=["OPTION.OUTCOME_UNDERLYING_PRICE_MISSING"]
                )
            if entry <= 0 or exit_price <= 0:
                return _Score(
                    status="UNSCORABLE", reason_codes=["OPTION.OUTCOME_UNDERLYING_PRICE_INVALID"]
                )
            change = exit_price / entry - Decimal("1")
            observed_label = (
                "BULLISH"
                if change > Decimal("0.005")
                else "BEARISH"
                if change < Decimal("-0.005")
                else "NEUTRAL"
            )
            return cls._categorical_score(
                probabilities=probabilities,
                observed_label=observed_label,
                head_code=outcome_kind,
                entry_value=entry,
                entry_basis="underlying_price",
                exit_value=exit_price,
                exit_basis="underlying_price",
                metric_name="underlying_return",
                metric_value=change,
            )
        if outcome_kind in {"option.iv_direction", "option.implied_volatility"}:
            if (
                entry_identity is None
                or observed_identity is None
                or entry_cutoff_at is None
                or observed_cutoff_at is None
            ):
                return _Score(
                    status="UNSCORABLE",
                    reason_codes=["OPTION.OUTCOME_IV_PRICING_INPUTS_MISSING"],
                )
            if not _same_exact_option_contract(entry_identity, observed_identity):
                return _Score(
                    status="UNSCORABLE", reason_codes=["COMMON.OUTCOME_IDENTITY_MISMATCH"]
                )
            last_trade_at = getattr(entry_identity.details, "last_trade_at", None)
            if not isinstance(last_trade_at, datetime):
                return _Score(
                    status="UNSCORABLE",
                    reason_codes=["OPTION.OUTCOME_CONTRACT_LAST_TRADE_MISSING"],
                )
            if _as_utc(entry_cutoff_at) >= _as_utc(last_trade_at) or _as_utc(
                observed_cutoff_at
            ) >= _as_utc(last_trade_at):
                return _Score(
                    status="UNSCORABLE",
                    reason_codes=["OPTION.OUTCOME_IV_CONTRACT_NOT_TRADABLE"],
                )

            entry_quote, entry_quote_reason = cls._option_two_sided_quote(entry_fields)
            observed_quote, observed_quote_reason = cls._option_two_sided_quote(observed_fields)
            if entry_quote is None or observed_quote is None:
                return _Score(
                    status="UNSCORABLE",
                    reason_codes=[
                        entry_quote_reason
                        or observed_quote_reason
                        or "OPTION.OUTCOME_IV_BID_ASK_MISSING"
                    ],
                )
            entry_input, entry_input_reason = build_option_pricing_input(
                identity=entry_identity,
                cutoff_at=entry_cutoff_at,
                raw_fields=entry_fields,
            )
            observed_input, observed_input_reason = build_option_pricing_input(
                identity=observed_identity,
                cutoff_at=observed_cutoff_at,
                raw_fields=observed_fields,
            )
            if entry_input is None or observed_input is None:
                return _Score(
                    status="UNSCORABLE",
                    reason_codes=[
                        entry_input_reason
                        or observed_input_reason
                        or "OPTION.OUTCOME_IV_PRICING_INPUTS_MISSING"
                    ],
                )

            entry_solver = solve_implied_volatility(
                replace(entry_input, volatility=None), observed_price=float(entry_quote[1])
            )
            observed_solver = solve_implied_volatility(
                replace(observed_input, volatility=None), observed_price=float(observed_quote[0])
            )
            if (
                entry_solver.implied_volatility is None
                or observed_solver.implied_volatility is None
            ):
                return _Score(
                    status="UNSCORABLE",
                    reason_codes=["OPTION.OUTCOME_IV_SOLVER_FAILED"],
                    metrics={
                        "entry_solver_reason": entry_solver.reason_code,
                        "exit_solver_reason": observed_solver.reason_code,
                        "entry_pricing_model": entry_input.model,
                        "exit_pricing_model": observed_input.model,
                    },
                )
            entry = Decimal(str(entry_solver.implied_volatility))
            exit_value = Decimal(str(observed_solver.implied_volatility))
            change = exit_value - entry
            observed_label = (
                "VOL_UP"
                if change > Decimal("0.005")
                else "VOL_DOWN"
                if change < Decimal("-0.005")
                else "NEUTRAL"
            )
            return cls._categorical_score(
                probabilities=probabilities,
                observed_label=observed_label,
                head_code=outcome_kind,
                entry_value=entry,
                entry_basis="iv_ask_solver",
                exit_value=exit_value,
                exit_basis="iv_bid_solver",
                metric_name="iv_change",
                metric_value=change,
            )
        if outcome_kind == "option.exact_contract_net_profit":
            return cls._score_option_contract_profit(
                probabilities=probabilities,
                entry_fields=entry_fields,
                observed_fields=observed_fields,
                entry_identity=entry_identity,
                observed_identity=observed_identity,
                entry_cutoff_at=entry_cutoff_at,
                observed_cutoff_at=observed_cutoff_at,
                cost_snapshot=cost_snapshot,
            )
        return None

    @classmethod
    def _score_option_contract_profit(
        cls,
        *,
        probabilities: dict[str, float],
        entry_fields: dict[str, Any],
        observed_fields: dict[str, Any],
        entry_identity: InstrumentIdentity | None,
        observed_identity: InstrumentIdentity | None,
        entry_cutoff_at: datetime | None,
        observed_cutoff_at: datetime | None,
        cost_snapshot: object,
    ) -> _Score:
        """Score one long exact contract; never roll or turn it into a short."""
        if (
            entry_identity is None
            or observed_identity is None
            or entry_cutoff_at is None
            or observed_cutoff_at is None
        ):
            return _Score(
                status="UNSCORABLE",
                reason_codes=["OPTION.OUTCOME_CONTRACT_INPUTS_MISSING"],
            )
        if not _same_exact_option_contract(entry_identity, observed_identity):
            return _Score(status="UNSCORABLE", reason_codes=["COMMON.OUTCOME_IDENTITY_MISMATCH"])
        contract_multiplier = _decimal(getattr(entry_identity.details, "contract_multiplier", None))
        if contract_multiplier is None or contract_multiplier <= 0:
            return _Score(
                status="UNSCORABLE",
                reason_codes=["OPTION.OUTCOME_CONTRACT_MULTIPLIER_INVALID"],
            )
        entry_ask = _nested_value(entry_fields, "ask")
        if entry_ask is None:
            return _Score(status="UNSCORABLE", reason_codes=["OPTION.OUTCOME_ENTRY_ASK_MISSING"])
        if entry_ask <= 0:
            return _Score(status="UNSCORABLE", reason_codes=["OPTION.OUTCOME_ENTRY_ASK_INVALID"])

        expiry_at = getattr(entry_identity.details, "expiry_at", None)
        last_trade_at = getattr(entry_identity.details, "last_trade_at", None)
        if not isinstance(expiry_at, datetime):
            return _Score(
                status="UNSCORABLE", reason_codes=["OPTION.OUTCOME_CONTRACT_EXPIRY_MISSING"]
            )
        if not isinstance(last_trade_at, datetime):
            return _Score(
                status="UNSCORABLE",
                reason_codes=["OPTION.OUTCOME_CONTRACT_LAST_TRADE_MISSING"],
            )
        contract_end_at = min(_as_utc(last_trade_at), _as_utc(expiry_at))
        if _as_utc(entry_cutoff_at) >= contract_end_at:
            return _Score(
                status="UNSCORABLE",
                reason_codes=["OPTION.OUTCOME_CONTRACT_NOT_TRADABLE"],
            )
        is_expiry = _as_utc(observed_cutoff_at) >= contract_end_at
        exit_price: Decimal | None
        exit_basis: str
        if is_expiry:
            settlement = _nested_value(observed_fields, "official_settlement")
            settlement_final = _nested_boolean(observed_fields, "official_settlement_final")
            settlement_rule_version = _nested_text(observed_fields, "settlement_rule_version")
            if (
                settlement is None
                or settlement_final is not True
                or settlement_rule_version is None
            ):
                return _Score(
                    status="UNSCORABLE", reason_codes=["OPTION.OUTCOME_SETTLEMENT_MISSING"]
                )
            if settlement < 0:
                return _Score(
                    status="UNSCORABLE", reason_codes=["OPTION.OUTCOME_SETTLEMENT_INVALID"]
                )
            exit_price = settlement
            exit_basis = "official_settlement"
        else:
            exit_price = _nested_value(observed_fields, "bid")
            if exit_price is None:
                return _Score(status="UNSCORABLE", reason_codes=["OPTION.OUTCOME_EXIT_BID_MISSING"])
            if exit_price <= 0:
                return _Score(status="UNSCORABLE", reason_codes=["OPTION.OUTCOME_EXIT_BID_INVALID"])
            exit_basis = "bid"

        option_costs, cost_reason = parse_option_cost_snapshot(cost_snapshot)
        if option_costs is None:
            return _Score(
                status="UNSCORABLE",
                reason_codes=[cost_reason or "OPTION.COST_SNAPSHOT_MISSING"],
            )
        if exit_price is None:
            return _Score(status="UNSCORABLE", reason_codes=["OPTION.OUTCOME_EXIT_PRICE_MISSING"])
        gross_return = exit_price / entry_ask - Decimal("1")
        applied_cost_fields = [
            key
            for key in option_costs.to_payload()
            if key.endswith("_rate")
            and key != "total_cost_rate"
            and (is_expiry or key != "exercise_settlement_cost_rate")
        ]
        total_cost = sum(
            (Decimal(str(option_costs.to_payload()[key])) for key in applied_cost_fields),
            Decimal("0"),
        )
        net_return = gross_return - total_cost
        gross_pnl = (exit_price - entry_ask) * contract_multiplier
        total_cost_amount = total_cost * entry_ask * contract_multiplier
        net_pnl = gross_pnl - total_cost_amount
        observed_label = "PROFIT" if net_return > 0 else "LOSS"
        predicted = (
            max(probabilities, key=lambda label: probabilities[label]) if probabilities else None
        )
        return _Score(
            status="SCORED",
            reason_codes=[],
            maturity_reason="EXPIRY" if is_expiry else None,
            entry_price=entry_ask,
            entry_price_basis="ask",
            exit_price=exit_price,
            exit_price_basis=exit_basis,
            gross_return=gross_return,
            net_return=net_return,
            total_cost=total_cost,
            success_label=predicted == observed_label,
            metrics={
                "observed_label": observed_label,
                "head_code": "option.exact_contract_net_profit",
                "probabilities": probabilities,
                "is_primary_head": True,
                "cost_model_version": option_costs.cost_model_version,
                "applied_cost_fields": applied_cost_fields,
                "settlement_rule_version": settlement_rule_version if is_expiry else None,
                "last_trade_at": _as_utc(last_trade_at).isoformat(),
                "contract_end_at": contract_end_at.isoformat(),
                "contract_multiplier": float(contract_multiplier),
                "gross_pnl": float(gross_pnl),
                "total_cost_amount": float(total_cost_amount),
                "net_pnl": float(net_pnl),
                "settlement_type": str(getattr(entry_identity.details, "settlement_type", "")),
                "deliverable": str(getattr(entry_identity.details, "deliverable", "")),
                "automatic_exercise_rule": str(
                    getattr(entry_identity.details, "automatic_exercise_rule", "")
                ),
            },
        )

    @staticmethod
    def _option_two_sided_quote(
        fields: dict[str, Any],
    ) -> tuple[tuple[Decimal, Decimal] | None, str | None]:
        """Return a usable bid/ask pair without manufacturing a midpoint."""
        bid = _nested_value(fields, "bid")
        ask = _nested_value(fields, "ask")
        if bid is None or ask is None:
            return None, "OPTION.OUTCOME_IV_BID_ASK_MISSING"
        if bid <= 0 or ask <= 0 or bid > ask:
            return None, "OPTION.OUTCOME_IV_BID_ASK_INVALID"
        return (bid, ask), None

    @staticmethod
    def _categorical_score(
        *,
        probabilities: dict[str, float],
        observed_label: str,
        head_code: str,
        entry_value: Decimal,
        entry_basis: str,
        exit_value: Decimal,
        exit_basis: str,
        metric_name: str,
        metric_value: Decimal,
    ) -> _Score:
        predicted = (
            max(probabilities, key=lambda label: probabilities[label]) if probabilities else None
        )
        return _Score(
            status="SCORED",
            reason_codes=[],
            entry_price=entry_value,
            entry_price_basis=entry_basis,
            exit_price=exit_value,
            exit_price_basis=exit_basis,
            success_label=predicted == observed_label,
            metrics={
                "observed_label": observed_label,
                "head_code": head_code,
                "probabilities": probabilities,
                metric_name: float(metric_value),
                "is_primary_head": False,
            },
        )
