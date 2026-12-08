"""Regression tests for scripts/ci/check_doc_links.py code-span and code-fence handling."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[3]
CHECKER_PATH = REPO_ROOT / "scripts" / "ci" / "check_doc_links.py"


def _load_checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_doc_links_under_test", CHECKER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def test_extract_links_ignores_inline_code_and_fenced_blocks(tmp_path: Path) -> None:
    checker = _load_checker()
    md = (
        'Valid link: [plan](docs/PLAN.md#overview) and regex literal `r"[¥￥$](\\d+(?:\\.\\d+)?)"`.\n'
        "```python\n"
        "FAKE = '[fake](does/not/exist.md)'\n"
        "```\n"
        "~~~markdown\n"
        "[tilde-fake](also/missing.md)\n"
        "~~~\n"
        "Double backticks ``[quoted](ignored.md)`` and [real](./README.md).\n"
    )
    links = checker.extract_links(md, tmp_path / "doc.md")
    assert links == [
        (1, "plan", "docs/PLAN.md"),
        (8, "real", "./README.md"),
    ]


def test_historical_review_decommissioned_target_exemption() -> None:
    checker = _load_checker()
    decommissioned = (
        REPO_ROOT / "src/backend/app/data_fetch/scripts/cryptos/daily/crypto_daily_market.py"
    )
    other_missing = REPO_ROOT / "src/backend/app/services/nonexistent_module.py"
    assert checker.is_historical_decommissioned_target(
        REPO_ROOT / "docs/iterations/iter/FINAL_REVIEW.md", decommissioned
    )
    assert not checker.is_historical_decommissioned_target(
        REPO_ROOT / "docs/iterations/iter/PLAN.md", decommissioned
    )
    assert not checker.is_historical_decommissioned_target(
        REPO_ROOT / "docs/iterations/iter/FINAL_REVIEW.md", other_missing
    )
