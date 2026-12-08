"""Standalone AkShare callable resolution after ``app/data_fetch`` decommission (WP6-17).

When ``ai-for-investor`` runs standalone without ``opendata`` and without the
decommissioned ``app/data_fetch/scripts`` tree, existing ``ak_data_scripts`` and
``ak_scheduled_tasks`` rows may still reference ``app.data_fetch.scripts.*`` with
legacy wrapper entrypoints (``fetch_data`` / ``run`` / ``main``) while
``ak_data_interfaces`` has not been manually bootstrapped yet. This module keeps
script resolution and script scanning working directly against the installed
``akshare`` package.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.akshare_mgmt import DataInterface, DataScript
from app.services.akshare.interface_loader import AkshareInterfaceLoader

_DECOMMISSIONED_DEFAULT_SCRIPT_ROOT = "app/data_fetch/scripts"
_LEGACY_WRAPPER_ENTRYPOINTS = frozenset({"main", "fetch_data", "run"})


def is_decommissioned_default_script_root(configured_root: str) -> bool:
    """Return True when ``configured_root`` still points at the removed default tree."""
    normalized = Path(str(configured_root or "").strip()).as_posix().strip("/")
    return normalized == _DECOMMISSIONED_DEFAULT_SCRIPT_ROOT


async def ensure_interfaces_bootstrapped_if_empty(db: AsyncSession) -> None:
    """Bootstrap ``DataInterface`` metadata on demand if none exist during standalone scan."""
    active_count = int(
        (
            await db.execute(
                select(func.count(DataInterface.id)).where(DataInterface.is_active.is_(True))
            )
        ).scalar()
        or 0
    )
    if active_count == 0:
        await AkshareInterfaceLoader(db).bootstrap(refresh=False)


async def resolve_callable_from_interface(
    db: AsyncSession,
    script: DataScript,
) -> Any | None:
    """Resolve an ``akshare`` callable from ``ak_data_interfaces`` safely."""
    filters = [DataInterface.name == script.script_id]
    func_name = str(script.function_name or "").strip()
    if func_name and func_name not in _LEGACY_WRAPPER_ENTRYPOINTS:
        filters.append(DataInterface.function_name == func_name)
    result = await db.execute(
        select(DataInterface).where(or_(*filters)).order_by(DataInterface.id.asc()).limit(1)
    )
    interface = result.scalar_one_or_none()
    if interface is None:
        return None

    module_name = str(interface.module_path or "akshare")
    function_name = str(interface.function_name or interface.name)
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None
    candidate = getattr(module, function_name, None)
    return candidate if callable(candidate) else None


def resolve_callable_from_akshare_package(script: DataScript) -> Any | None:
    """Fallback directly to ``import akshare`` for built-in or legacy ``data_fetch`` rows."""
    if script.is_custom:
        return None
    module_path = str(script.module_path or "").strip()
    is_akshare_backed = (
        script.source == "akshare"
        or module_path == "akshare"
        or module_path.startswith("app.data_fetch.scripts.")
    )
    if not is_akshare_backed:
        return None

    try:
        akshare_module = importlib.import_module("akshare")
    except ModuleNotFoundError:
        return None

    candidates: list[str] = []
    func_name = str(script.function_name or "").strip()
    if func_name and func_name not in _LEGACY_WRAPPER_ENTRYPOINTS:
        candidates.append(func_name)
    if script.script_id and script.script_id not in candidates:
        candidates.append(script.script_id)

    for attr_name in candidates:
        candidate = getattr(akshare_module, attr_name, None)
        if callable(candidate):
            return candidate
    return None
