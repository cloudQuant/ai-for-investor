"""Compatibility layer for optional ``bt_api_workspace`` integration.

Delegates to the installed ``bt_api_workspace`` package when available in a
multi-repo workspace environment, and falls back to contract-equivalent pure
Python implementations in standalone checkouts, Docker builds, and CI jobs.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class WorkspaceCapabilities:
    """Fallback capability descriptor matching ``bt_api_workspace.core.models``."""

    workspace_type: str
    supports_live_trading: bool
    supports_auto_trading: bool
    supports_position_manager: bool
    supports_daily_stats: bool
    supports_optimization: bool
    supports_group_link: bool


@dataclass(frozen=True)
class UnitControlLockDecision:
    """Fallback lock check decision matching ``bt_api_workspace.trading.guards``."""

    unit_id: str
    allowed: bool
    code: str | None = None


_FALLBACK_RESEARCH_CAPABILITIES = WorkspaceCapabilities(
    workspace_type="research",
    supports_live_trading=False,
    supports_auto_trading=False,
    supports_position_manager=False,
    supports_daily_stats=False,
    supports_optimization=True,
    supports_group_link=False,
)

_FALLBACK_TRADING_FULL_CAPABILITIES = WorkspaceCapabilities(
    workspace_type="trading",
    supports_live_trading=True,
    supports_auto_trading=True,
    supports_position_manager=True,
    supports_daily_stats=True,
    supports_optimization=True,
    supports_group_link=True,
)


def _fallback_shift_hhmm(hhmm: str, delta_minutes: int) -> str:
    """Shift an ``HH:MM`` clock string by ``delta_minutes`` modulo 24 hours."""
    parts = str(hhmm).strip().split(":")
    if len(parts) < 2:
        raise ValueError(f"Invalid HH:MM time string: {hhmm!r}")
    hours = int(parts[0])
    minutes = int(parts[1])
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValueError(f"Out-of-range HH:MM time string: {hhmm!r}")
    total_minutes = (hours * 60 + minutes + int(delta_minutes)) % (24 * 60)
    shifted_hours, shifted_minutes = divmod(total_minutes, 60)
    return f"{shifted_hours:02d}:{shifted_minutes:02d}"


def _fallback_check_unit_control_lock(
    unit_id: str,
    *,
    lock_running: bool,
    lock_trading: bool,
    require_unlocked_trading: bool = True,
) -> UnitControlLockDecision:
    """Evaluate running/trading control locks for a strategy unit."""
    normalized_id = str(unit_id)
    if lock_running:
        return UnitControlLockDecision(
            unit_id=normalized_id,
            allowed=False,
            code="unit_locked_running",
        )
    if require_unlocked_trading and lock_trading:
        return UnitControlLockDecision(
            unit_id=normalized_id,
            allowed=False,
            code="unit_locked_trading",
        )
    return UnitControlLockDecision(unit_id=normalized_id, allowed=True, code=None)


def _fallback_compute_renamed_text(
    *,
    current: str,
    mode: str,
    unit_name: str,
    strategy_name: str,
    symbol: str,
    symbol_name: str,
    category: str,
    value: str,
    search: str,
    replace: str,
    max_len: int = 256,
) -> str:
    """Compute renamed unit or group text under the requested rename mode."""
    if mode == "custom":
        resolved = str(value or "")
    elif mode == "unit":
        resolved = str(unit_name or "")
    elif mode == "strategy":
        resolved = str(strategy_name or "")
    elif mode == "symbol":
        resolved = str(symbol or "")
    elif mode == "symbol_name":
        resolved = str(symbol_name or "")
    elif mode == "category":
        resolved = str(category or "")
    elif mode == "replace":
        base = str(current or "")
        resolved = base.replace(search, replace) if search else base
    else:
        resolved = str(value or "")

    if max_len > 0 and len(resolved) > max_len:
        return resolved[:max_len]
    return resolved


def _fallback_compute_annualized_return(
    total_return: float | None,
    trading_days: float | None,
    *,
    calc_method: str = "simple",
    annual_days: int = 252,
) -> float | None:
    """Compute simple or compound annualized return with finite-math guards."""
    if (
        total_return is None
        or trading_days is None
        or isinstance(total_return, bool)
        or isinstance(trading_days, bool)
    ):
        return None
    if not (math.isfinite(total_return) and math.isfinite(trading_days)):
        return None
    if trading_days <= 0 or annual_days <= 0:
        return None

    scale = float(annual_days) / float(trading_days)
    if not math.isfinite(scale):
        return None

    if calc_method == "compound":
        growth_base = 1.0 + float(total_return)
        if growth_base <= 0.0:
            return None
        try:
            compounded = (growth_base**scale) - 1.0
        except (OverflowError, ValueError):
            return None
        if not math.isfinite(compounded):
            return None
        return round(compounded, 6)

    simple = float(total_return) * scale
    if not math.isfinite(simple):
        return None
    return round(simple, 6)


RESEARCH_CAPABILITIES: Any = _FALLBACK_RESEARCH_CAPABILITIES
TRADING_FULL_CAPABILITIES: Any = _FALLBACK_TRADING_FULL_CAPABILITIES
shift_hhmm = _fallback_shift_hhmm
check_unit_control_lock = _fallback_check_unit_control_lock
compute_renamed_text = _fallback_compute_renamed_text
compute_annualized_return = _fallback_compute_annualized_return

try:
    from bt_api_workspace.core.models import (
        RESEARCH_CAPABILITIES as _EXT_RESEARCH_CAPABILITIES,
    )
    from bt_api_workspace.core.models import (
        TRADING_FULL_CAPABILITIES as _EXT_TRADING_FULL_CAPABILITIES,
    )
    from bt_api_workspace.core.models import (
        WorkspaceCapabilities as _ExtWorkspaceCapabilities,
    )
    from bt_api_workspace.core.rules import (
        compute_renamed_text as _ext_compute_renamed_text,
    )
    from bt_api_workspace.research.report_rules import (
        compute_annualized_return as _ext_compute_annualized_return,
    )
    from bt_api_workspace.trading.guards import (
        check_unit_control_lock as _ext_check_unit_control_lock,
    )
    from bt_api_workspace.trading.schedule import shift_hhmm as _ext_shift_hhmm
except ModuleNotFoundError:
    pass
else:
    WorkspaceCapabilities = _ExtWorkspaceCapabilities  # type: ignore[misc,assignment]
    RESEARCH_CAPABILITIES = _EXT_RESEARCH_CAPABILITIES
    TRADING_FULL_CAPABILITIES = _EXT_TRADING_FULL_CAPABILITIES
    shift_hhmm = _ext_shift_hhmm
    check_unit_control_lock = _ext_check_unit_control_lock  # type: ignore[assignment]
    compute_renamed_text = _ext_compute_renamed_text
    compute_annualized_return = _ext_compute_annualized_return  # type: ignore[assignment]

__all__ = [
    "RESEARCH_CAPABILITIES",
    "TRADING_FULL_CAPABILITIES",
    "UnitControlLockDecision",
    "WorkspaceCapabilities",
    "check_unit_control_lock",
    "compute_annualized_return",
    "compute_renamed_text",
    "shift_hhmm",
]
