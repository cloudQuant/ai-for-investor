"""Tests for standalone AkShare callable resolution after ``app/data_fetch`` removal."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.models.akshare_mgmt import DataScript, ScriptFrequency
from app.services.akshare import script as script_module
from app.services.akshare.script import AkshareScriptService
from app.services.akshare.standalone_fallback import (
    is_decommissioned_default_script_root,
    resolve_callable_from_akshare_package,
)


def _legacy_script(
    *,
    script_id: str = "option_current_em",
    module_path: str = "app.data_fetch.scripts.funds.daily.option_current_em",
    function_name: str = "fetch_data",
    source: str = "akshare",
    is_custom: bool = False,
) -> DataScript:
    return DataScript(
        script_id=script_id,
        script_name="Option Current Em",
        category="funds",
        sub_category="daily",
        frequency=ScriptFrequency.DAILY,
        source=source,
        target_table="OPTION_CURRENT_EM",
        module_path=module_path,
        function_name=function_name,
        is_active=True,
        is_custom=is_custom,
    )


def test_is_decommissioned_default_script_root() -> None:
    assert is_decommissioned_default_script_root("app/data_fetch/scripts") is True
    assert is_decommissioned_default_script_root("app/data_fetch/scripts/") is True
    assert is_decommissioned_default_script_root("/custom/missing/scripts") is False


def test_resolve_callable_from_akshare_package_handles_legacy_data_fetch_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_option_current_em() -> list[dict[str, int]]:
        return [{"ok": 1}]

    fake_akshare = SimpleNamespace(option_current_em=fake_option_current_em)
    monkeypatch.setattr(
        "app.services.akshare.standalone_fallback.importlib.import_module",
        lambda name: (
            fake_akshare if name == "akshare" else (_ for _ in ()).throw(ModuleNotFoundError(name))
        ),
    )

    resolved = resolve_callable_from_akshare_package(_legacy_script())
    assert resolved is fake_option_current_em
    assert resolve_callable_from_akshare_package(_legacy_script(is_custom=True)) is None


@pytest.mark.asyncio
async def test_script_service_resolves_legacy_script_when_interfaces_table_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_option_current_em() -> list[dict[str, int]]:
        return [{"ok": 1}]

    fake_akshare = SimpleNamespace(option_current_em=fake_option_current_em)
    monkeypatch.setattr(
        "app.services.akshare.standalone_fallback.importlib.import_module",
        lambda name: (
            fake_akshare if name == "akshare" else (_ for _ in ()).throw(ModuleNotFoundError(name))
        ),
    )

    fake_result = SimpleNamespace(scalar_one_or_none=lambda: None)
    fake_db = SimpleNamespace(execute=AsyncMock(return_value=fake_result))
    service = AkshareScriptService(fake_db)  # type: ignore[arg-type]

    resolved = await service._resolve_callable(_legacy_script())
    assert resolved is fake_option_current_em


@pytest.mark.asyncio
async def test_scan_and_register_scripts_skips_missing_decommissioned_default_root(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fake_db = SimpleNamespace(commit=AsyncMock())
    service = AkshareScriptService(fake_db)  # type: ignore[arg-type]

    missing_default = tmp_path / "decommissioned_data_fetch"
    bootstrapped = AsyncMock()
    monkeypatch.setattr(service, "_script_root", lambda: missing_default)
    monkeypatch.setattr(
        script_module,
        "settings",
        SimpleNamespace(AKSHARE_SCRIPT_ROOT="app/data_fetch/scripts"),
    )
    monkeypatch.setattr(
        script_module,
        "ensure_interfaces_bootstrapped_if_empty",
        bootstrapped,
    )
    monkeypatch.setattr(
        service,
        "_sync_scripts_from_interfaces",
        AsyncMock(return_value={"registered": 3, "updated": 1, "errors": []}),
    )

    summary = await service.scan_and_register_scripts()
    assert summary == {"registered": 3, "updated": 1, "errors": []}
    bootstrapped.assert_awaited_once_with(fake_db)


@pytest.mark.asyncio
async def test_scan_and_register_scripts_reports_missing_custom_root(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fake_db = SimpleNamespace(commit=AsyncMock())
    service = AkshareScriptService(fake_db)  # type: ignore[arg-type]

    missing_custom = tmp_path / "custom_scripts"
    monkeypatch.setattr(service, "_script_root", lambda: missing_custom)
    monkeypatch.setattr(
        script_module,
        "settings",
        SimpleNamespace(AKSHARE_SCRIPT_ROOT=str(missing_custom)),
    )
    monkeypatch.setattr(
        service,
        "_sync_scripts_from_interfaces",
        AsyncMock(return_value={"registered": 0, "updated": 0, "errors": []}),
    )

    summary = await service.scan_and_register_scripts()
    assert summary["errors"] == [f"Script root not found: {missing_custom}"]


@pytest.mark.asyncio
async def test_workspace_resolve_unit_log_dir_handles_unreadable_foreign_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services.workspace_service import WorkspaceService

    fake_task = SimpleNamespace(
        log_dir="/home/foreign_host/backtrader_web/logs/task_1",
        strategy_id="",
    )
    fake_bt_service = SimpleNamespace(
        task_manager=SimpleNamespace(get_task=AsyncMock(return_value=fake_task))
    )

    def _raise_perm(_self: Path) -> bool:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(Path, "is_dir", _raise_perm)
    resolved = await WorkspaceService._resolve_unit_log_dir(
        fake_bt_service,  # type: ignore[arg-type]
        "task_1",
        "user_1",
    )
    assert resolved is None
