"""Safety and end-to-end maturity scoring contracts for the six-asset acceptance runner."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from app.db.database import Base
from sqlalchemy.ext.asyncio import create_async_engine

SCRIPT_PATH = (
    Path(__file__).resolve().parents[3]
    / "scripts"
    / "ci"
    / "run_asset_research_six_asset_fixture.py"
)


def _load_script() -> Any:
    spec = importlib.util.spec_from_file_location("six_asset_fixture_script", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "database_url",
    [
        "mysql+aiomysql://fixture:fixture@127.0.0.1/codex_iter191_six_asset_acceptance",
        "mysql+aiomysql://fixture:fixture@127.0.0.1/codex_iter191_six_asset_20260803",
    ],
)
def test_six_asset_fixture_runner_accepts_only_its_disposable_mysql_namespace(
    database_url: str,
) -> None:
    script = _load_script()

    assert script.validate_disposable_mysql_url(database_url).startswith("codex_iter191_six_asset_")


@pytest.mark.parametrize(
    "database_url",
    [
        "mysql+aiomysql://fixture:fixture@127.0.0.1/ai_for_investor",
        "mysql+aiomysql://fixture:fixture@127.0.0.1/codex_iter191_capacity_acceptance",
        "postgresql+asyncpg://fixture:fixture@127.0.0.1/codex_iter191_six_asset_acceptance",
    ],
)
def test_six_asset_fixture_runner_rejects_shared_or_non_mysql_targets(database_url: str) -> None:
    script = _load_script()

    with pytest.raises(ValueError):
        script.validate_disposable_mysql_url(database_url)


@pytest.mark.asyncio
async def test_six_asset_fixture_advances_maturity_and_scores_all_six_assets_with_costs(
    tmp_path: Path,
) -> None:
    import app.models.asset_research  # noqa: F401
    import app.models.user  # noqa: F401

    db_file = tmp_path / "six_asset_maturity.sqlite3"
    db_url = f"sqlite+aiosqlite:///{db_file}"
    engine = create_async_engine(db_url)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    finally:
        await engine.dispose()

    script = _load_script()
    result = await script._run_profile(db_url, require_alembic_table=False)

    assert result["passed"] is True, result["violations"]
    assert result["violations"] == []
    assert result["records"]["tasks"] == 6
    assert result["records"]["predictions"] == 6
    assert result["records"]["snapshots"] == 12
    assert result["task_runner"]["scored_outcomes_count"] >= 6

    from decimal import Decimal

    for asset_item in result["assets"]:
        assert asset_item["task_status"] == "SUCCEEDED"
        assert asset_item["published_execution_disabled"] is True
        primary = asset_item["primary_scored_outcome"]
        assert primary["status"] == "SCORED"
        gross = Decimal(primary["gross_return"])
        cost = Decimal(primary["total_cost"])
        net = Decimal(primary["net_return"])
        assert cost > Decimal("0")
        assert abs((gross - cost) - net) <= Decimal("1e-9")
        assert isinstance(primary["success_label"], bool)
