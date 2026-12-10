"""Regression tests for REV208-10: script root resolution, shell=False & bare-except removal."""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_script_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_script_project_roots_resolve_to_repository_root() -> None:
    diagnose = _load_script_module(
        "diagnose_project_under_test",
        REPO_ROOT / "scripts" / "diagnostics" / "diagnose_project.py",
    )
    analyze = _load_script_module(
        "analyze_project_under_test",
        REPO_ROOT / "scripts" / "dev" / "analyze_project.py",
    )
    e2e_runner = _load_script_module(
        "e2e_run_tests_under_test",
        REPO_ROOT / "tests" / "e2e" / "run_tests.py",
    )

    assert diagnose.PROJECT_ROOT == REPO_ROOT
    assert diagnose.BACKEND_DIR == REPO_ROOT / "src" / "backend"
    assert diagnose.FRONTEND_DIR == REPO_ROOT / "src" / "frontend"
    assert analyze.PROJECT_ROOT == REPO_ROOT
    assert e2e_runner.PROJECT_ROOT == REPO_ROOT


def test_diagnose_project_executes_without_shell_and_handles_missing_binary() -> None:
    diagnose = _load_script_module(
        "diagnose_project_exec_test",
        REPO_ROOT / "scripts" / "diagnostics" / "diagnose_project.py",
    )
    code, out, _err = diagnose.run_command([sys.executable, "-c", "print('safe-exec')"])
    assert code == 0
    assert out.strip() == "safe-exec"

    missing_code, _missing_out, missing_err = diagnose.run_command(
        ["__definitely_missing_binary_rev208__"]
    )
    assert missing_code == -1
    assert missing_err


def test_target_scripts_contain_no_bare_except_or_shell_true() -> None:
    targets = [
        REPO_ROOT / "scripts" / "diagnostics" / "diagnose_project.py",
        REPO_ROOT / "scripts" / "dev" / "analyze_project.py",
        REPO_ROOT / "tests" / "e2e" / "run_tests.py",
    ]
    for path in targets:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                assert node.type is not None, (
                    f"Bare except found in {path}:{node.lineno}"
                )
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant):
                        assert kw.value.value is not True, (
                            f"shell=True found in {path}:{node.lineno}"
                        )
