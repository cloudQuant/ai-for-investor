"""Regression tests for REV208-17: tracked paper-order task and safe path probing."""

from __future__ import annotations

import ast
import asyncio
import importlib.machinery
import importlib.util
import sys
import types
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

if "loguru" not in sys.modules and importlib.util.find_spec("loguru") is None:

    class _StubLogger:
        def patch(self, _fn: Any) -> _StubLogger:
            return self

        def bind(self, **_kw: Any) -> _StubLogger:
            return self

        def opt(self, **_kw: Any) -> _StubLogger:
            return self

        def level(self, name: str) -> Any:
            return SimpleNamespace(name=name)

        def remove(self, *_a: Any, **_kw: Any) -> None:
            return None

        def add(self, *_a: Any, **_kw: Any) -> int:
            return 1

        def __getattr__(self, _name: str) -> Any:
            return lambda *_a, **_kw: None

    _loguru_stub = types.ModuleType("loguru")
    _loguru_stub.__spec__ = importlib.machinery.ModuleSpec("loguru", loader=None)
    _loguru_stub.logger = _StubLogger()  # type: ignore[attr-defined]
    sys.modules["loguru"] = _loguru_stub

if "opentelemetry" not in sys.modules and importlib.util.find_spec("opentelemetry") is None:
    _otel_mod = types.ModuleType("opentelemetry")
    _otel_mod.__spec__ = importlib.machinery.ModuleSpec("opentelemetry", loader=None)
    _otel_trace = types.ModuleType("opentelemetry.trace")
    _otel_trace.__spec__ = importlib.machinery.ModuleSpec("opentelemetry.trace", loader=None)
    _otel_trace.Status = lambda *_a, **_kw: None  # type: ignore[attr-defined]
    _otel_trace.StatusCode = SimpleNamespace(ERROR="ERROR", OK="OK")  # type: ignore[attr-defined]
    _otel_trace.get_tracer = lambda *_a, **_kw: SimpleNamespace(  # type: ignore[attr-defined]
        start_as_current_span=lambda *_sa, **_skw: nullcontext(SimpleNamespace())
    )
    _otel_trace.get_current_span = lambda: SimpleNamespace(  # type: ignore[attr-defined]
        get_span_context=lambda: SimpleNamespace(is_valid=False, trace_id=0, span_id=0)
    )
    _otel_mod.trace = _otel_trace  # type: ignore[attr-defined]
    sys.modules["opentelemetry"] = _otel_mod
    sys.modules["opentelemetry.trace"] = _otel_trace

from app.services.live_trading import manager as live_manager  # noqa: E402
from app.utils.async_tasks import (  # noqa: E402
    cancel_tracked_tasks,
    get_tracked_tasks,
    spawn_tracked_task,
)


def test_paper_trading_service_uses_spawn_tracked_task_without_bare_create_task() -> None:
    service_path = (
        Path(__file__).resolve().parents[1] / "app" / "services" / "paper_trading_service.py"
    )
    tree = ast.parse(service_path.read_text(encoding="utf-8"))
    bare_create_tasks = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "asyncio"
        and node.func.attr == "create_task"
    ]
    tracked_calls = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "spawn_tracked_task"
    ]
    assert bare_create_tasks == []
    assert len(tracked_calls) == 1


def test_spawn_tracked_task_retains_reference_and_logs_exception() -> None:
    async def _run() -> None:
        await cancel_tracked_tasks()
        mock_logger = MagicMock()

        async def boom() -> None:
            raise RuntimeError("order execution failure")

        task = spawn_tracked_task(boom(), name="paper-order:ord-1", task_logger=mock_logger)
        assert task in get_tracked_tasks()
        with pytest.raises(RuntimeError, match="order execution failure"):
            await task
        assert task not in get_tracked_tasks()
        mock_logger.error.assert_called_once()

    asyncio.run(_run())


def test_live_trading_manager_safe_path_probes_suppress_permission_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def raise_perm(_self: Path) -> bool:
        raise PermissionError(13, "Operation not permitted")

    monkeypatch.setattr(Path, "is_dir", raise_perm)
    monkeypatch.setattr(Path, "is_file", raise_perm)
    monkeypatch.setattr(live_manager, "_BT_API_PY_DIR", None)

    restricted = Path("/restricted/parent/backtrader")
    assert live_manager._safe_is_dir(restricted) is False
    assert live_manager._safe_is_file(restricted / "__init__.py") is False
    assert live_manager.LiveTradingManager._service_strategy_sdk_import_roots() == (None, ())
