"""Regression tests for REV208-01: bt_api_workspace standalone compatibility & deps sync."""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path
from typing import Any

import pytest


def _load_compat_module() -> Any:
    try:
        import app.utils.bt_workspace_compat as mod

        return mod
    except ModuleNotFoundError:
        module_path = (
            Path(__file__).resolve().parents[1] / "app" / "utils" / "bt_workspace_compat.py"
        )
        spec = importlib.util.spec_from_file_location("bt_workspace_compat_under_test", module_path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module


_compat = _load_compat_module()
RESEARCH_CAPABILITIES = _compat.RESEARCH_CAPABILITIES
TRADING_FULL_CAPABILITIES = _compat.TRADING_FULL_CAPABILITIES
_fallback_check_unit_control_lock = _compat._fallback_check_unit_control_lock
_fallback_compute_annualized_return = _compat._fallback_compute_annualized_return
_fallback_compute_renamed_text = _compat._fallback_compute_renamed_text
_fallback_shift_hhmm = _compat._fallback_shift_hhmm
check_unit_control_lock = _compat.check_unit_control_lock
compute_annualized_return = _compat.compute_annualized_return
compute_renamed_text = _compat.compute_renamed_text
shift_hhmm = _compat.shift_hhmm


def test_shift_hhmm_handles_standard_and_midnight_wraparound() -> None:
    assert shift_hhmm("09:00", -15) == "08:45"
    assert shift_hhmm("15:00", 15) == "15:15"
    assert _fallback_shift_hhmm("00:05", -15) == "23:50"
    assert _fallback_shift_hhmm("23:50", 20) == "00:10"
    with pytest.raises(ValueError):
        _fallback_shift_hhmm("invalid", 10)
    with pytest.raises(ValueError):
        _fallback_shift_hhmm("25:00", 10)


def test_check_unit_control_lock_prioritizes_running_then_trading() -> None:
    locked_running = _fallback_check_unit_control_lock(
        "u-1",
        lock_running=True,
        lock_trading=True,
        require_unlocked_trading=True,
    )
    assert not locked_running.allowed
    assert locked_running.code == "unit_locked_running"

    locked_trading = check_unit_control_lock(
        "u-1",
        lock_running=False,
        lock_trading=True,
        require_unlocked_trading=True,
    )
    assert not locked_trading.allowed
    assert locked_trading.code == "unit_locked_trading"

    allowed_when_trading_not_required = _fallback_check_unit_control_lock(
        "u-1",
        lock_running=False,
        lock_trading=True,
        require_unlocked_trading=False,
    )
    assert allowed_when_trading_not_required.allowed
    assert allowed_when_trading_not_required.code is None


def test_compute_renamed_text_modes_and_truncation() -> None:
    assert (
        compute_renamed_text(
            current="Alpha_v1",
            mode="replace",
            unit_name="u1",
            strategy_name="Strat",
            symbol="IF2612",
            symbol_name="CSI300",
            category="futures",
            value="",
            search="v1",
            replace="v2",
            max_len=200,
        )
        == "Alpha_v2"
    )
    assert (
        _fallback_compute_renamed_text(
            current="",
            mode="custom",
            unit_name="",
            strategy_name="",
            symbol="",
            symbol_name="",
            category="",
            value="x" * 250,
            search="",
            replace="",
            max_len=200,
        )
        == "x" * 200
    )


def test_compute_annualized_return_simple_compound_and_invalid_inputs() -> None:
    assert compute_annualized_return(0.10, 126, calc_method="simple", annual_days=252) == 0.2
    assert _fallback_compute_annualized_return(
        0.21, 126, calc_method="compound", annual_days=252
    ) == pytest.approx(0.4641, abs=1e-4)
    assert _fallback_compute_annualized_return(-1.2, 126, calc_method="compound") is None
    assert _fallback_compute_annualized_return(0.1, 0, calc_method="simple") is None
    assert _fallback_compute_annualized_return(math.nan, 100, calc_method="simple") is None
    assert _fallback_compute_annualized_return(True, 100, calc_method="simple") is None


def test_capabilities_descriptors_match_workspace_profiles() -> None:
    assert RESEARCH_CAPABILITIES.workspace_type == "research"
    assert not RESEARCH_CAPABILITIES.supports_live_trading
    assert TRADING_FULL_CAPABILITIES.workspace_type == "trading"
    assert TRADING_FULL_CAPABILITIES.supports_live_trading
