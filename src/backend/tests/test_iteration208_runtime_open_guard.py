"""Regression tests for REV208-06: harden open_unit_runtime_dir & open_path_in_file_manager."""

from __future__ import annotations

import asyncio
import importlib.util
import subprocess
import sys
import types
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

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

        def log(self, *_a: Any, **_kw: Any) -> None:
            return None

        def debug(self, *_a: Any, **_kw: Any) -> None:
            return None

        def info(self, *_a: Any, **_kw: Any) -> None:
            return None

        def warning(self, *_a: Any, **_kw: Any) -> None:
            return None

        def error(self, *_a: Any, **_kw: Any) -> None:
            return None

        def critical(self, *_a: Any, **_kw: Any) -> None:
            return None

        def exception(self, *_a: Any, **_kw: Any) -> None:
            return None

    _loguru_stub = types.ModuleType("loguru")
    _loguru_stub.logger = _StubLogger()  # type: ignore[attr-defined]
    sys.modules["loguru"] = _loguru_stub

if "opentelemetry" not in sys.modules and importlib.util.find_spec("opentelemetry") is None:
    _otel_mod = types.ModuleType("opentelemetry")
    _otel_trace = types.ModuleType("opentelemetry.trace")
    _otel_trace.Status = lambda *_a, **_kw: None  # type: ignore[attr-defined]
    _otel_trace.StatusCode = SimpleNamespace(ERROR="ERROR", OK="OK")  # type: ignore[attr-defined]
    _otel_trace.get_tracer = lambda *_a, **_kw: SimpleNamespace(  # type: ignore[attr-defined]
        start_as_current_span=lambda *_sa, **_skw: nullcontext(SimpleNamespace())
    )
    _otel_trace.get_current_span = lambda: SimpleNamespace(  # type: ignore[attr-defined]
        get_span_context=lambda: SimpleNamespace(is_valid=False, trace_id=0, trace_flags=0)
    )
    _otel_mod.trace = _otel_trace  # type: ignore[attr-defined]
    sys.modules["opentelemetry"] = _otel_mod
    sys.modules["opentelemetry.trace"] = _otel_trace

try:
    (Path(__file__).resolve().parents[4] / "backtrader").is_dir()
except PermissionError:
    if "app.services.live_trading_manager" not in sys.modules:
        _ltm_stub = types.ModuleType("app.services.live_trading_manager")
        _ltm_stub.get_live_trading_manager = lambda: None  # type: ignore[attr-defined]
        _ltm_stub.get_existing_live_trading_manager = lambda: None  # type: ignore[attr-defined]
        sys.modules["app.services.live_trading_manager"] = _ltm_stub

from app.api import workspace_api  # noqa: E402
from app.schemas.auth import TokenPayload  # noqa: E402
from app.services.workspace import _helpers as helpers_mod  # noqa: E402
from app.services.workspace._helpers import (  # noqa: E402
    UnitRuntimeOpenDisabledError,
    UnitRuntimeOpenFailedError,
    open_path_in_file_manager,
)


def test_open_path_in_file_manager_disabled_in_production(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    called = False

    def _forbid_popen(*_a: Any, **_kw: Any) -> Any:
        nonlocal called
        called = True
        return SimpleNamespace()

    monkeypatch.setattr(subprocess, "Popen", _forbid_popen)
    with pytest.raises(UnitRuntimeOpenDisabledError, match="disabled in production"):
        open_path_in_file_manager(tmp_path)
    assert called is False


def test_open_path_in_file_manager_isolates_stdio_and_handles_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setattr(helpers_mod, "_is_file_manager_disabled", lambda: False)
    monkeypatch.setattr(helpers_mod.platform, "system", lambda: "Linux")

    captured: dict[str, Any] = {}

    def _fake_popen(cmd: list[str], **kwargs: Any) -> Any:
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return SimpleNamespace(pid=12345)

    monkeypatch.setattr(subprocess, "Popen", _fake_popen)
    open_path_in_file_manager(tmp_path)

    assert captured["cmd"] == ["xdg-open", str(tmp_path.resolve())]
    assert captured["kwargs"] == {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "start_new_session": True,
    }

    with pytest.raises(UnitRuntimeOpenFailedError, match="Runtime directory not found"):
        open_path_in_file_manager(tmp_path / "does_not_exist")

    def _failing_popen(*_a: Any, **_kw: Any) -> Any:
        raise FileNotFoundError("xdg-open not installed")

    monkeypatch.setattr(subprocess, "Popen", _failing_popen)
    with pytest.raises(UnitRuntimeOpenFailedError, match="xdg-open not installed"):
        open_path_in_file_manager(tmp_path)


def test_workspace_api_maps_open_runtime_errors_to_403_and_503() -> None:
    user = TokenPayload(sub="user-1", username="tester")

    disabled_service = SimpleNamespace(
        open_unit_runtime_dir=AsyncMock(
            side_effect=UnitRuntimeOpenDisabledError(
                "Opening local file manager is disabled in production"
            )
        )
    )
    with pytest.raises(HTTPException) as exc_403:
        asyncio.run(
            workspace_api.open_unit_runtime_dir(
                workspace_id="ws-1",
                unit_id="u-1",
                current_user=user,
                service=disabled_service,  # type: ignore[arg-type]
            )
        )
    assert exc_403.value.status_code == 403

    failed_service = SimpleNamespace(
        open_unit_runtime_dir=AsyncMock(
            side_effect=UnitRuntimeOpenFailedError("Failed to open runtime directory")
        )
    )
    with pytest.raises(HTTPException) as exc_503:
        asyncio.run(
            workspace_api.open_unit_runtime_dir(
                workspace_id="ws-1",
                unit_id="u-1",
                current_user=user,
                service=failed_service,  # type: ignore[arg-type]
            )
        )
    assert exc_503.value.status_code == 503
