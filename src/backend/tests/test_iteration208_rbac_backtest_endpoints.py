"""Regression tests for REV208-05: RequireRunBacktest RBAC on compute/cancel endpoints."""

from __future__ import annotations

import ast
import importlib.util
import sys
import types
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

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

_inserted_numpy_stub = False
if "app.api.data.queries" not in sys.modules and (
    "pandas" in sys.modules and getattr(sys.modules["pandas"], "__spec__", None) is None
    or ("pandas" not in sys.modules and importlib.util.find_spec("pandas") is None)
):
    if "pandas" not in sys.modules:
        sys.modules["pandas"] = types.ModuleType("pandas")
    if "numpy" not in sys.modules:
        _np_stub = types.ModuleType("numpy")
        _np_stub.bool_ = bool  # type: ignore[attr-defined]
        _np_stub.isscalar = (  # type: ignore[attr-defined]
            lambda obj: isinstance(obj, (int, float, complex, bool, str, bytes))
        )
        _np_stub.ndarray = ()  # type: ignore[attr-defined]
        sys.modules["numpy"] = _np_stub
        _inserted_numpy_stub = True
    if "app.api.data.queries" not in sys.modules:
        _dq_stub = types.ModuleType("app.api.data.queries")
        _dq_stub.evaluate_market_data_capabilities = (  # type: ignore[attr-defined]
            lambda *_a, **_kw: {}
        )
        sys.modules["app.api.data.queries"] = _dq_stub

from app.api import _dependencies as deps_mod  # noqa: E402
from app.api import backtest_enhanced, overfitting, risk_analytics  # noqa: E402

if _inserted_numpy_stub:
    sys.modules.pop("numpy", None)
from app.db.database import get_db  # noqa: E402
from app.models.permission import Role  # noqa: E402
from app.schemas.auth import TokenPayload  # noqa: E402
from app.schemas.backtest import BacktestResult, TaskStatus  # noqa: E402

_API_DIR = Path(__file__).resolve().parents[1] / "app" / "api"


def _param_default_name(path: Path, func_name: str, param_name: str) -> str:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func_name:
            args = node.args.args
            defaults = node.args.defaults
            offset = len(args) - len(defaults)
            for idx, arg in enumerate(args):
                if arg.arg == param_name and idx >= offset:
                    default_node = defaults[idx - offset]
                    return ast.unparse(default_node)
    return ""


def test_endpoints_declare_require_run_backtest_dependency() -> None:
    assert (
        _param_default_name(_API_DIR / "backtest_enhanced.py", "cancel_backtest", "current_user")
        == "RequireRunBacktest"
    )
    assert (
        _param_default_name(_API_DIR / "overfitting.py", "create_overfitting_task", "current_user")
        == "RequireRunBacktest"
    )
    assert (
        _param_default_name(_API_DIR / "risk_analytics.py", "run_stress_test", "current_user")
        == "RequireRunBacktest"
    )


def _build_test_client_for_role(role: Role) -> TestClient:
    app = FastAPI()
    app.include_router(backtest_enhanced.router, prefix="/backtest")
    app.include_router(overfitting.router, prefix="/strategy")
    app.include_router(risk_analytics.router)

    token_user = TokenPayload(sub="user-rbac", username="rbac_tester")
    object.__setattr__(token_user, "roles", [role.value])

    async def _fake_db() -> Any:
        yield SimpleNamespace()

    fake_bt_service = SimpleNamespace(
        cancel_task=AsyncMock(return_value=True),
        get_result=AsyncMock(
            return_value=BacktestResult(
                task_id="bt-1",
                strategy_id="strat-1",
                symbol="000001.SZ",
                start_date=datetime(2020, 3, 1, tzinfo=timezone.utc),
                end_date=datetime(2020, 3, 7, tzinfo=timezone.utc),
                status=TaskStatus.COMPLETED,
                equity_curve=[100.0, 98.0, 95.0, 99.0],
                equity_dates=["2020-03-01", "2020-03-02", "2020-03-03", "2020-03-04"],
                created_at=datetime(2020, 3, 7, tzinfo=timezone.utc),
            )
        ),
    )
    fake_overfitting_service = SimpleNamespace(
        schedule_analysis=AsyncMock(
            return_value={
                "task_id": "of-1",
                "backtest_id": "bt-1",
                "status": "pending",
                "methods": ["monte_carlo"],
            }
        )
    )

    app.dependency_overrides[deps_mod.get_current_user] = lambda: token_user
    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[backtest_enhanced.get_backtest_service] = lambda: fake_bt_service
    app.dependency_overrides[overfitting.get_overfitting_service] = lambda: fake_overfitting_service
    app.dependency_overrides[risk_analytics.get_backtest_service] = lambda: fake_bt_service
    return TestClient(app)


def test_guest_role_is_rejected_with_403_on_all_three_endpoints() -> None:
    client = _build_test_client_for_role(Role.GUEST)

    res_cancel = client.post("/backtest/bt-1/cancel")
    assert res_cancel.status_code == 403
    assert res_cancel.json()["detail"] == "Insufficient permissions"

    res_overfit = client.post(
        "/strategy/overfitting/bt-1",
        json={"methods": ["monte_carlo"]},
    )
    assert res_overfit.status_code == 403
    assert res_overfit.json()["detail"] == "Insufficient permissions"

    res_stress = client.post("/risk-analytics/stress-test/bt-1", json={})
    assert res_stress.status_code == 403
    assert res_stress.json()["detail"] == "Insufficient permissions"


def test_user_role_passes_require_run_backtest_on_all_three_endpoints() -> None:
    client = _build_test_client_for_role(Role.USER)

    res_cancel = client.post("/backtest/bt-1/cancel")
    assert res_cancel.status_code == 200
    assert res_cancel.json()["task_id"] == "bt-1"

    res_overfit = client.post(
        "/strategy/overfitting/bt-1",
        json={"methods": ["monte_carlo"]},
    )
    assert res_overfit.status_code == 200
    assert res_overfit.json()["task_id"] == "of-1"

    res_stress = client.post("/risk-analytics/stress-test/bt-1", json={})
    assert res_stress.status_code == 200
    assert res_stress.json()["backtest_id"] == "bt-1"
