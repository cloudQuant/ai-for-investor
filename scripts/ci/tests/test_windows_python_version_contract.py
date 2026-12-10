"""Contract tests for REV208-09: Windows launcher Python 3.11+ version floor alignment."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def _extract_requires_python_minor() -> int:
    pyproject = tomllib.loads(
        (REPO_ROOT / "src" / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    )
    req = str(pyproject["project"]["requires-python"])
    match = re.search(r">=\s*3\.(\d+)", req)
    assert match is not None, f"Unexpected requires-python: {req!r}"
    return int(match.group(1))


def test_windows_app_ps1_matches_backend_requires_python_floor() -> None:
    min_minor = _extract_requires_python_minor()
    app_ps1 = (REPO_ROOT / "scripts" / "windows" / "app.ps1").read_text(
        encoding="utf-8"
    )

    assert f"$minor -lt {min_minor}" in app_ps1
    assert f"Python 3.{min_minor}+" in app_ps1
    assert "'3.10'" not in app_ps1
    assert "Python 3.10+" not in app_ps1


def test_windows_readme_matches_backend_requires_python_floor() -> None:
    min_minor = _extract_requires_python_minor()
    readme = (REPO_ROOT / "scripts" / "windows" / "README.md").read_text(
        encoding="utf-8"
    )

    assert f"Python 3.{min_minor} or newer" in readme
    assert "Python 3.10" not in readme
    assert "3.12, 3.11, 3.10" not in readme
