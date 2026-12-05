"""
Backtest result analyzer for parsing backtrader backtest results.

This module provides classes and functions to analyze and parse
backtrader backtest results, including metrics calculation and
equity curve generation.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

import backtrader as bt


def _finite_float(value: Any, default: float = 0.0) -> float:
    """Coerce value to a finite float, falling back to ``default`` on NaN/Inf/invalid."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, complex):
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed if math.isfinite(parsed) else default


def _sanitize_json_payload(value: Any) -> Any:
    """Recursively sanitize non-finite floats before JSON serialization."""
    if isinstance(value, float):
        return value if math.isfinite(value) else 0.0
    if isinstance(value, dict):
        return {str(k): _sanitize_json_payload(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_json_payload(item) for item in value]
    return value


@dataclass
class TradeRecord:
    """Represents a single trade record."""

    datetime: str
    direction: str  # buy/sell
    price: float
    size: int
    value: float
    pnl: float = 0.0
    pnl_percent: float = 0.0


@dataclass
class BacktestResult:
    """Represents complete backtest results."""

    # Basic information
    strategy_name: str = ""
    symbol: str = ""
    start_date: str = ""
    end_date: str = ""
    initial_cash: float = 100000.0
    final_value: float = 100000.0

    # Return metrics
    total_return: float = 0.0
    annual_return: float = 0.0

    # Risk metrics
    sharpe_ratio: float = 0.0
    max_drawdown: float = 0.0

    # Trading statistics
    total_trades: int = 0
    profitable_trades: int = 0
    losing_trades: int = 0
    win_rate: float = 0.0

    # Curve data
    equity_curve: list[float] = field(default_factory=list)
    equity_dates: list[str] = field(default_factory=list)
    drawdown_curve: list[float] = field(default_factory=list)

    # Trade records
    trades: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary with non-finite floats sanitized."""
        raw = asdict(self)
        sanitized = _sanitize_json_payload(raw)
        return sanitized if isinstance(sanitized, dict) else raw

    def to_json(self) -> str:
        """Convert to strict RFC 8259 JSON string without NaN/Infinity tokens."""
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2, allow_nan=False)


class EquityObserver(bt.Observer):
    """Observer for tracking equity curve value."""

    lines = ("value",)
    plotinfo = {"plot": True, "subplot": True}

    def next(self) -> None:
        """Update equity value on each step."""
        self.lines.value[0] = self._owner.broker.getvalue()


class BacktestAnalyzer:
    """Analyzer for running and parsing backtrader backtests."""

    def __init__(self, cerebro: bt.Cerebro) -> None:
        self.cerebro = cerebro
        self.results: Any = None
        self._setup_analyzers()

    def _setup_analyzers(self) -> None:
        """Add built-in analyzers to the cerebro instance."""
        self.cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name="sharpe", riskfreerate=0.02)
        self.cerebro.addanalyzer(bt.analyzers.DrawDown, _name="drawdown")
        self.cerebro.addanalyzer(bt.analyzers.Returns, _name="returns")
        self.cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="trades")
        self.cerebro.addanalyzer(
            bt.analyzers.TimeReturn,
            _name="time_return",
            timeframe=bt.TimeFrame.Days,
        )
        self.cerebro.addobserver(EquityObserver)

    def run(self) -> BacktestResult:
        """Run backtest and return parsed results."""
        initial_cash = _finite_float(self.cerebro.broker.getvalue(), 0.0)
        self.results = self.cerebro.run()
        return self._parse_results(initial_cash)

    @staticmethod
    def _extract_date_bounds(data: Any) -> tuple[str, str]:
        """Safely extract YYYY-MM-DD start and end dates from a backtrader data feed."""
        dt_line = getattr(data, "datetime", None)
        dt_array = getattr(dt_line, "array", None)
        if dt_array is None or len(dt_array) == 0:
            return "", ""
        try:
            start_date = bt.num2date(dt_array[0]).strftime("%Y-%m-%d")
            end_date = bt.num2date(dt_array[-1]).strftime("%Y-%m-%d")
            return start_date, end_date
        except Exception:
            return "", ""

    @staticmethod
    def _extract_symbol(data: Any) -> str:
        """Resolve symbol from ``data._name`` first, then ``data._dataname.name``."""
        direct_name = str(getattr(data, "_name", "") or "").strip()
        if direct_name:
            return direct_name
        dataname_obj = getattr(data, "_dataname", None)
        fallback_name = (
            str(getattr(dataname_obj, "name", "") or "").strip()
            if dataname_obj is not None
            else ""
        )
        return fallback_name or "Unknown"

    def _parse_results(self, initial_cash: float) -> BacktestResult:
        """Parse backtest results into structured format."""
        safe_initial_cash = _finite_float(initial_cash, 0.0)
        final_value = _finite_float(self.cerebro.broker.getvalue(), 0.0)
        if not self.results:
            return BacktestResult(
                initial_cash=round(safe_initial_cash, 2),
                final_value=round(final_value, 2),
            )

        strat = self.results[0]
        data = getattr(strat, "data", None)
        start_date, end_date = self._extract_date_bounds(data)

        if safe_initial_cash > 0:
            total_return = ((final_value - safe_initial_cash) / safe_initial_cash) * 100.0
        else:
            total_return = 0.0

        total_days = 0
        if start_date and end_date:
            try:
                start_dt = datetime.strptime(start_date, "%Y-%m-%d")
                end_dt = datetime.strptime(end_date, "%Y-%m-%d")
                total_days = max((end_dt - start_dt).days, 0)
            except ValueError:
                total_days = 0

        years = total_days / 365.0 if total_days > 0 else 1.0
        if safe_initial_cash <= 0 or years <= 0:
            annual_return = 0.0
        elif final_value <= 0:
            annual_return = -100.0
        else:
            annual_return = _finite_float(
                (((final_value / safe_initial_cash) ** (1.0 / years)) - 1.0) * 100.0,
                0.0,
            )

        sharpe_ratio = 0.0
        try:
            sharpe_analysis = strat.analyzers.sharpe.get_analysis()
            sharpe_ratio = _finite_float(sharpe_analysis.get("sharperatio"), 0.0)
        except Exception:
            sharpe_ratio = 0.0

        max_drawdown = 0.0
        try:
            drawdown_analysis = strat.analyzers.drawdown.get_analysis()
            max_drawdown = _finite_float(
                drawdown_analysis.get("max", {}).get("drawdown", 0.0),
                0.0,
            )
        except Exception:
            max_drawdown = 0.0

        total_trades = 0
        profitable_trades = 0
        losing_trades = 0
        try:
            trade_analysis = strat.analyzers.trades.get_analysis()
            total_trades = int(trade_analysis.get("total", {}).get("total", 0) or 0)
            profitable_trades = int(trade_analysis.get("won", {}).get("total", 0) or 0)
            losing_trades = int(trade_analysis.get("lost", {}).get("total", 0) or 0)
        except Exception:
            pass

        win_rate = (profitable_trades / total_trades * 100.0) if total_trades > 0 else 0.0
        equity_curve, equity_dates, drawdown_curve = self._get_equity_curve(
            strat, safe_initial_cash
        )
        strategy_name = strat.__class__.__name__
        symbol = self._extract_symbol(data)

        return BacktestResult(
            strategy_name=strategy_name,
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
            initial_cash=round(safe_initial_cash, 2),
            final_value=round(final_value, 2),
            total_return=round(_finite_float(total_return, 0.0), 2),
            annual_return=round(_finite_float(annual_return, 0.0), 2),
            sharpe_ratio=round(sharpe_ratio, 2),
            max_drawdown=round(max_drawdown, 2),
            total_trades=total_trades,
            profitable_trades=profitable_trades,
            losing_trades=losing_trades,
            win_rate=round(_finite_float(win_rate, 0.0), 1),
            equity_curve=equity_curve,
            equity_dates=equity_dates,
            drawdown_curve=drawdown_curve,
            trades=[],
        )

    def _get_equity_curve(
        self,
        strat: Any,
        initial_cash: float,
    ) -> tuple[list[float], list[str], list[float]]:
        """Extract equity curve data from strategy results."""
        equity_curve: list[float] = []
        equity_dates: list[str] = []
        drawdown_curve: list[float] = []

        try:
            time_return = strat.analyzers.time_return.get_analysis()
            current_value = _finite_float(initial_cash, 0.0)
            peak = current_value

            for dt, ret in sorted(time_return.items()):
                safe_ret = _finite_float(ret, 0.0)
                current_value = _finite_float(current_value * (1.0 + safe_ret), current_value)
                equity_curve.append(round(current_value, 2))

                if hasattr(dt, "strftime"):
                    equity_dates.append(dt.strftime("%Y-%m-%d"))
                else:
                    equity_dates.append(str(dt))

                if current_value > peak:
                    peak = current_value
                dd = ((peak - current_value) / peak) * 100.0 if peak > 0 else 0.0
                drawdown_curve.append(round(_finite_float(dd, 0.0), 2))
        except Exception:
            data = getattr(strat, "data", None)
            start_date, end_date = self._extract_date_bounds(data)
            final_val = round(_finite_float(self.cerebro.broker.getvalue(), 0.0), 2)
            equity_curve = [round(_finite_float(initial_cash, 0.0), 2), final_val]
            equity_dates = [start_date, end_date] if (start_date or end_date) else []
            drawdown_curve = [0.0, 0.0]

        return equity_curve, equity_dates, drawdown_curve
