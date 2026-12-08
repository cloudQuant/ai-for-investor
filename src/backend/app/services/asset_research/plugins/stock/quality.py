"""Stock-specific raw snapshot quality gate (IT209-13 / ADR-209-04)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from app.schemas.asset_research import RawAssetSnapshot

if TYPE_CHECKING:
    from app.services.asset_research.plugins.asset_quality_checks import (
        AssetQualityPluginProtocol,
        QualityCheckResult,
    )


def check_stock_quality(
    plugin: AssetQualityPluginProtocol,
    snapshot: RawAssetSnapshot,
    fields: Mapping[str, Any],
    quote: Mapping[str, Any],
) -> QualityCheckResult:
    """Validate stock trading halt state, total-return HFQ price availability, and disclosures."""
    checks: dict[str, bool | str | int | float | None] = {}
    reasons: list[str] = []
    stock = plugin._mapping(fields.get("stock"))

    trading_halted = bool(
        stock.get("trading_halted") is True
        or quote.get("trading_halted") is True
        or str(quote.get("status") or "").strip().lower() in {"halted", "suspended", "停牌"}
    )
    suspended_days = plugin._number(stock.get("suspended_days"))
    max_suspended_days = plugin._number(stock.get("max_suspended_days")) or 5.0
    if suspended_days is not None and suspended_days > max_suspended_days:
        trading_halted = True
    checks["stock_trading_active"] = not trading_halted
    if trading_halted:
        reasons.append("STOCK.TRADING_HALTED")

    has_price = (
        plugin._positive_number(quote.get("price"))
        or plugin._positive_number(quote.get("close"))
        or plugin._positive_number(stock.get("total_return_hfq"))
        or plugin._positive_number(stock.get("hfq_close"))
        or any(
            plugin._positive_number(row.get("total_return_hfq"))
            or plugin._positive_number(row.get("hfq_close"))
            or plugin._positive_number(row.get("close"))
            for row in snapshot.history_rows
            if isinstance(row, Mapping)
        )
    )
    checks["stock_price_present"] = has_price
    if not has_price:
        reasons.append("COMMON.PRICE_UNAVAILABLE")

    if plugin._valid_two_sided_quote(quote) and plugin._quote_crossed(quote):
        checks["stock_quote_consistent"] = False
        reasons.append("STOCK.QUOTE_INCONSISTENT")
    else:
        checks["stock_quote_consistent"] = True if plugin._valid_two_sided_quote(quote) else None

    adj_verified = stock.get("adjustment_verified")
    checks["stock_adjustment_verified"] = None if adj_verified is None else bool(adj_verified)
    if adj_verified is False:
        reasons.append("STOCK.ADJUSTMENT_FACTOR_MISSING")

    optional_flags = {
        "benchmark_available": "COMMON.BENCHMARK_MISSING",
        "fundamentals_current": "STOCK.FUNDAMENTALS_STALE",
        "news_coverage_available": "STOCK.NEWS_COVERAGE_LOW",
    }
    for field_name, reason_code in optional_flags.items():
        raw_val = stock.get(field_name)
        checks[f"stock_{field_name}"] = None if raw_val is None else (raw_val is True)
        if raw_val is False:
            reasons.append(reason_code)

    return checks, reasons
