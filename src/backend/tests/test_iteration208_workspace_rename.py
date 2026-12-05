"""Regression tests for REV208-04: workspace rename target field, 200-char cap, and AI guard."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

if importlib.util.find_spec("loguru") is None and "loguru" not in sys.modules:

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

if importlib.util.find_spec("opentelemetry") is None and "opentelemetry" not in sys.modules:
    from contextlib import nullcontext

    _otel_mod = types.ModuleType("opentelemetry")
    _otel_trace = types.ModuleType("opentelemetry.trace")
    _otel_trace.Status = lambda *_a, **_kw: None  # type: ignore[attr-defined]
    _otel_trace.StatusCode = SimpleNamespace(ERROR="ERROR", OK="OK")  # type: ignore[attr-defined]
    _otel_trace.get_tracer = lambda *_a, **_kw: SimpleNamespace(  # type: ignore[attr-defined]
        start_as_current_span=lambda *_sa, **_skw: nullcontext(
            SimpleNamespace(
                add_event=lambda *_ea, **_ekw: None,
                set_attribute=lambda *_aa, **_akw: None,
                set_status=lambda *_sta, **_stkw: None,
                record_exception=lambda *_ra, **_rkw: None,
            )
        )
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
from app.schemas.workspace import GroupRenameRequest, UnitRenameRequest  # noqa: E402
from app.services.ai_research_provenance import AI_RESEARCH_PAPER_RUNTIME_ANCHOR_FIELD  # noqa: E402
from app.services.workspace import units as units_module  # noqa: E402
from app.services.workspace._helpers import compute_rename  # noqa: E402
from app.services.workspace.units import AIStrategyResearchUnitMutationError  # noqa: E402
from app.services.workspace_service import WorkspaceService  # noqa: E402


def _make_unit(
    *,
    unit_id: str = "u-1",
    workspace_id: str = "ws-1",
    group_name: str = "GroupAlpha",
    strategy_name: str = "Momentum_v1",
    symbol: str = "IF2612",
    symbol_name: str = "沪深300股指",
    category: str = "futures",
    trading_mode: str = "paper",
    unit_settings: dict[str, Any] | None = None,
    strategy_id: str | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=unit_id,
        workspace_id=workspace_id,
        group_name=group_name,
        strategy_name=strategy_name,
        symbol=symbol,
        symbol_name=symbol_name,
        category=category,
        trading_mode=trading_mode,
        unit_settings=unit_settings or {},
        strategy_id=strategy_id,
    )


class _DummySessionCtx:
    def __init__(self, units: list[Any]) -> None:
        self._units = units
        self.committed = False

    async def __aenter__(self) -> _DummySessionCtx:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    async def execute(self, _query: Any) -> Any:
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: self._units))

    async def commit(self) -> None:
        self.committed = True


def test_compute_rename_replace_uses_requested_target_field_and_caps_at_200() -> None:
    unit = _make_unit(group_name="CoreGroup_v1", strategy_name="TrendFollow_v1")

    renamed_strategy = WorkspaceService._compute_rename(
        unit,  # type: ignore[arg-type]
        "replace",
        "",
        "v1",
        "v2",
        target_field="strategy_name",
    )
    assert renamed_strategy == "TrendFollow_v2"

    renamed_group = WorkspaceService._compute_rename(
        unit,  # type: ignore[arg-type]
        "replace",
        "",
        "v1",
        "v2",
        target_field="group_name",
    )
    assert renamed_group == "CoreGroup_v2"

    long_custom = compute_rename(
        unit,  # type: ignore[arg-type]
        "custom",
        "A" * 260,
        "",
        "",
        target_field="strategy_name",
    )
    assert len(long_custom) == 200

    unknown_mode = compute_rename(
        unit,  # type: ignore[arg-type]
        "unsupported",
        "B" * 260,
        "",
        "",
        target_field="group_name",
    )
    assert len(unknown_mode) == 200

    with pytest.raises(ValueError, match="Unsupported rename target_field"):
        compute_rename(
            unit,  # type: ignore[arg-type]
            "custom",
            "ok",
            "",
            "",
            target_field="symbol",
        )


def test_rename_unit_mutates_strategy_name_and_blocks_server_owned_ai_units(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = SimpleNamespace(id="ws-1", workspace_type="research", settings={})
    normal_unit = _make_unit(group_name="DifferentGroup", strategy_name="Alpha_v1")
    session = _DummySessionCtx([normal_unit])

    monkeypatch.setattr(units_module, "async_session_maker", lambda: session)
    monkeypatch.setattr(
        WorkspaceService,
        "_load_workspace",
        AsyncMock(return_value=ws),
    )
    monkeypatch.setattr(
        WorkspaceService,
        "_get_unit",
        AsyncMock(return_value=normal_unit),
    )

    ok = asyncio.run(
        units_module.rename_unit(
            "ws-1",
            "user-1",
            UnitRenameRequest(
                unit_id="u-1",
                mode="replace",
                value="",
                search="v1",
                replace="v2",
            ),
        )
    )
    assert ok is True
    assert session.committed is True
    assert normal_unit.strategy_name == "Alpha_v2"
    assert normal_unit.group_name == "DifferentGroup"

    paper_ai_unit = _make_unit(
        trading_mode="paper",
        unit_settings={AI_RESEARCH_PAPER_RUNTIME_ANCHOR_FIELD: {"run_id": "run-1"}},
    )
    monkeypatch.setattr(WorkspaceService, "_get_unit", AsyncMock(return_value=paper_ai_unit))
    with pytest.raises(AIStrategyResearchUnitMutationError):
        asyncio.run(
            units_module.rename_unit(
                "ws-1",
                "user-1",
                UnitRenameRequest(unit_id="u-1", mode="custom", value="Hacked"),
            )
        )


def test_rename_group_blocks_server_owned_live_handoff_unit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = SimpleNamespace(id="ws-1", workspace_type="trading", settings={})
    live_ai_unit = _make_unit(
        trading_mode="live",
        unit_settings={"ai_research_live_handoff": {"run_id": "run-live-1"}},
    )
    session = _DummySessionCtx([live_ai_unit])
    monkeypatch.setattr(units_module, "async_session_maker", lambda: session)
    monkeypatch.setattr(WorkspaceService, "_load_workspace", AsyncMock(return_value=ws))

    with pytest.raises(AIStrategyResearchUnitMutationError):
        asyncio.run(
            units_module.rename_group(
                "ws-1",
                "user-1",
                GroupRenameRequest(unit_ids=["u-1"], mode="custom", value="TamperedGroup"),
            )
        )
    assert session.committed is False


def test_workspace_api_maps_rename_ai_mutation_error_to_422() -> None:
    fake_service = SimpleNamespace(
        rename_group=AsyncMock(side_effect=AIStrategyResearchUnitMutationError()),
        rename_unit=AsyncMock(side_effect=AIStrategyResearchUnitMutationError()),
    )
    user = TokenPayload(sub="user-1", username="tester")

    with pytest.raises(HTTPException) as group_exc:
        asyncio.run(
            workspace_api.rename_group(
                workspace_id="ws-1",
                data=GroupRenameRequest(unit_ids=["u-1"], mode="custom", value="New"),
                current_user=user,
                service=fake_service,  # type: ignore[arg-type]
            )
        )
    assert group_exc.value.status_code == 422
    assert group_exc.value.detail == {"code": "AI_RESEARCH_UNIT_SERVER_OWNED_STATE_FORBIDDEN"}

    with pytest.raises(HTTPException) as unit_exc:
        asyncio.run(
            workspace_api.rename_unit(
                workspace_id="ws-1",
                data=UnitRenameRequest(unit_id="u-1", mode="custom", value="New"),
                current_user=user,
                service=fake_service,  # type: ignore[arg-type]
            )
        )
    assert unit_exc.value.status_code == 422
    assert unit_exc.value.detail == {"code": "AI_RESEARCH_UNIT_SERVER_OWNED_STATE_FORBIDDEN"}
