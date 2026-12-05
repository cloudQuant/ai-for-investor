"""Regression tests for REV208-14: workspace update draft-unit sync & null trading_config guard."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
from contextlib import nullcontext
from datetime import datetime, timezone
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

        def __getattr__(self, _name: str) -> Any:
            return lambda *_a, **_kw: None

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
        get_span_context=lambda: SimpleNamespace(is_valid=False, trace_id=0, span_id=0)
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
from app.schemas.workspace import WorkspaceUpdate  # noqa: E402
from app.services import workspace_unit_runtime  # noqa: E402
from app.services.workspace import lifecycle  # noqa: E402
from app.services.workspace_service import WorkspaceService  # noqa: E402


class _FakeSessionCtx:
    def __init__(self) -> None:
        self.committed = False
        self.refreshed = False

    async def __aenter__(self) -> _FakeSessionCtx:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    async def commit(self) -> None:
        self.committed = True

    async def refresh(self, _obj: Any, attribute_names: list[str] | None = None) -> None:
        del attribute_names
        self.refreshed = True


def test_update_workspace_skips_draft_units_and_survives_runtime_sync_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime.now(timezone.utc)
    draft_unit = SimpleNamespace(id="u-draft", strategy_id=None, run_status="idle")
    broken_unit = SimpleNamespace(id="u-broken", strategy_id="strat-broken", run_status="idle")
    ok_unit = SimpleNamespace(id="u-ok", strategy_id="strat-ok", run_status="completed")
    ws = SimpleNamespace(
        id="ws-1",
        user_id="user-1",
        name="My Workspace",
        description="desc",
        workspace_type="research",
        settings={"parallel_config": {"n_workers": 4}},
        trading_config={"auto_trading": {"enabled": True}},
        strategy_units=[draft_unit, broken_unit, ok_unit],
        created_at=now,
        updated_at=now,
    )
    session = _FakeSessionCtx()
    monkeypatch.setattr(lifecycle, "async_session_maker", lambda: session)
    monkeypatch.setattr(WorkspaceService, "_load_workspace", AsyncMock(return_value=ws))

    synced_ids: list[str] = []

    def _fake_sync(unit: Any, _settings: dict[str, Any], _ws_type: str) -> Path:
        if not unit.strategy_id:
            raise ValueError("Strategy unit is missing strategy_id")
        if unit.id == "u-broken":
            raise RuntimeError("corrupted template yaml")
        synced_ids.append(unit.id)
        return Path("/tmp")

    monkeypatch.setattr(workspace_unit_runtime, "sync_workspace_unit_runtime", _fake_sync)

    payload = WorkspaceUpdate.model_validate(
        {
            "settings": {"data_source": {"csv": {"directory_path": "/data/quotes"}}},
            "trading_config": None,
        }
    )
    resp = asyncio.run(lifecycle.update_workspace("ws-1", "user-1", payload))

    assert resp is not None
    assert session.committed is True
    assert synced_ids == ["u-ok"]
    assert ws.settings["parallel_config"] == {"n_workers": 4}
    assert ws.settings["data_source"]["csv"]["directory_path"] == "/data/quotes"
    assert ws.trading_config == {"auto_trading": {"enabled": True}}


def test_workspace_api_rejects_explicit_null_trading_config_with_422() -> None:
    user = TokenPayload(sub="user-1", username="tester")
    fake_service = SimpleNamespace(
        list_units=AsyncMock(return_value=[]),
        update_workspace=AsyncMock(),
    )
    data = WorkspaceUpdate.model_validate({"trading_config": None})

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            workspace_api.update_workspace(
                workspace_id="ws-1",
                data=data,
                current_user=user,
                service=fake_service,  # type: ignore[arg-type]
            )
        )
    assert exc.value.status_code == 422
    assert exc.value.detail == {"code": "WORKSPACE_TRADING_CONFIG_NULL_FORBIDDEN"}
    assert fake_service.update_workspace.await_count == 0
