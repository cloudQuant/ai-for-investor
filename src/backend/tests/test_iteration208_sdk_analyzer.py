"""Regression tests for REV208-08: SDK BacktestAnalyzer edge-case guards."""

from __future__ import annotations

import importlib.util
import json
import math
import sys
import types
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any


def _load_sdk_analyzer() -> Any:
    if "backtrader" not in sys.modules and importlib.util.find_spec("backtrader") is None:
        bt_stub = types.ModuleType("backtrader")

        class _Observer:
            pass

        class _Cerebro:
            pass

        bt_stub.Observer = _Observer  # type: ignore[attr-defined]
        bt_stub.Cerebro = _Cerebro  # type: ignore[attr-defined]
        bt_stub.TimeFrame = SimpleNamespace(Days="days")  # type: ignore[attr-defined]
        bt_stub.analyzers = SimpleNamespace(  # type: ignore[attr-defined]
            SharpeRatio="SharpeRatio",
            DrawDown="DrawDown",
            Returns="Returns",
            TradeAnalyzer="TradeAnalyzer",
            TimeReturn="TimeReturn",
        )
        bt_stub.num2date = lambda num: datetime.fromordinal(int(num))  # type: ignore[attr-defined]
        sys.modules["backtrader"] = bt_stub

    src_root = Path(__file__).resolve().parents[2]
    if str(src_root) not in sys.path:
        sys.path.insert(0, str(src_root))
    import ai_for_investor.analyzer as mod

    return mod


_analyzer_mod = _load_sdk_analyzer()
BacktestAnalyzer = _analyzer_mod.BacktestAnalyzer
BacktestResult = _analyzer_mod.BacktestResult


def _make_fake_cerebro(final_value: float) -> Any:
    return SimpleNamespace(
        addanalyzer=lambda *_a, **_kw: None,
        addobserver=lambda *_a, **_kw: None,
        broker=SimpleNamespace(getvalue=lambda: final_value),
        run=lambda: [],
    )


def _make_fake_strat(
    *,
    data: Any,
    sharpe: Any = 1.25,
    drawdown: Any = 5.5,
    time_return: dict[Any, Any] | Exception | None = None,
) -> Any:
    class DemoStrategy:
        pass

    strat = DemoStrategy()
    strat.data = data  # type: ignore[attr-defined]

    def _tr_analysis() -> dict[Any, Any]:
        if isinstance(time_return, Exception):
            raise time_return
        return time_return or {}

    strat.analyzers = SimpleNamespace(  # type: ignore[attr-defined]
        sharpe=SimpleNamespace(get_analysis=lambda: {"sharperatio": sharpe}),
        drawdown=SimpleNamespace(get_analysis=lambda: {"max": {"drawdown": drawdown}}),
        trades=SimpleNamespace(
            get_analysis=lambda: {
                "total": {"total": 4},
                "won": {"total": 3},
                "lost": {"total": 1},
            }
        ),
        time_return=SimpleNamespace(get_analysis=_tr_analysis),
    )
    return strat


def test_symbol_extraction_preserves_direct_name_without_dataname_attr() -> None:
    data_without_dataname = SimpleNamespace(
        _name="000001.SZ",
        datetime=SimpleNamespace(
            array=[date(2025, 1, 1).toordinal(), date(2025, 7, 2).toordinal()]
        ),
    )
    cerebro = _make_fake_cerebro(110000.0)
    analyzer = BacktestAnalyzer(cerebro)
    analyzer.results = [_make_fake_strat(data=data_without_dataname)]

    res = analyzer._parse_results(100000.0)
    assert res.symbol == "000001.SZ"
    assert res.strategy_name == "DemoStrategy"
    assert res.total_return == 10.0
    assert res.win_rate == 75.0


def test_parse_results_guards_zero_cash_empty_bars_and_negative_final_value() -> None:
    empty_data = SimpleNamespace(_name="IF2612", datetime=SimpleNamespace(array=[]))

    # 1. Zero initial cash + empty datetime array -> no ZeroDivisionError or IndexError
    cerebro_zero = _make_fake_cerebro(0.0)
    analyzer_zero = BacktestAnalyzer(cerebro_zero)
    analyzer_zero.results = [
        _make_fake_strat(data=empty_data, time_return=RuntimeError("no returns"))
    ]
    res_zero = analyzer_zero._parse_results(0.0)
    assert res_zero.total_return == 0.0
    assert res_zero.annual_return == 0.0
    assert res_zero.start_date == ""
    assert res_zero.end_date == ""
    assert res_zero.equity_dates == []

    # 2. Negative final_value (< 0) over fractional year -> clamps annual_return to -100.0
    valid_data = SimpleNamespace(
        _name="RB2610",
        datetime=SimpleNamespace(
            array=[date(2025, 1, 1).toordinal(), date(2025, 6, 30).toordinal()]
        ),
    )
    cerebro_neg = _make_fake_cerebro(-25000.0)
    analyzer_neg = BacktestAnalyzer(cerebro_neg)
    analyzer_neg.results = [_make_fake_strat(data=valid_data)]
    res_neg = analyzer_neg._parse_results(100000.0)
    assert res_neg.total_return == -125.0
    assert res_neg.annual_return == -100.0


def test_non_finite_metrics_and_to_json_never_emit_nan_or_infinity() -> None:
    valid_data = SimpleNamespace(
        _name="AU2612",
        datetime=SimpleNamespace(array=[date(2025, 1, 1).toordinal()]),
    )
    cerebro = _make_fake_cerebro(100000.0)
    analyzer = BacktestAnalyzer(cerebro)
    analyzer.results = [
        _make_fake_strat(
            data=valid_data,
            sharpe=float("nan"),
            drawdown=float("inf"),
            time_return={date(2025, 1, 1): float("nan")},
        )
    ]
    res = analyzer._parse_results(100000.0)
    assert res.sharpe_ratio == 0.0
    assert res.max_drawdown == 0.0

    # Even if NaN is manually injected into BacktestResult, to_json stays RFC 8259 valid
    res.total_return = math.nan
    encoded = res.to_json()
    parsed = json.loads(encoded)
    assert parsed["total_return"] == 0.0
