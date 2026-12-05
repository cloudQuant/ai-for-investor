"""Contract tests for REV208-11: least-privilege GITHUB_TOKEN permissions in ci.yml & e2e.yml."""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"


def _load_workflow(name: str) -> dict[str, object]:
    raw = (WORKFLOWS_DIR / name).read_text(encoding="utf-8")
    parsed = yaml.load(raw, Loader=yaml.BaseLoader)
    assert isinstance(parsed, dict)
    return parsed


def _collect_write_permissions(node: object, path: str = "") -> list[str]:
    issues: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            key_str = str(key)
            next_path = f"{path}.{key_str}" if path else key_str
            if key_str == "permissions":
                if isinstance(value, dict):
                    for scope, level in value.items():
                        if str(level).strip().lower() in {"write", "write-all"}:
                            issues.append(f"{next_path}.{scope}={level}")
                elif str(value).strip().lower() == "write-all":
                    issues.append(f"{next_path}={value}")
            issues.extend(_collect_write_permissions(value, next_path))
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            issues.extend(_collect_write_permissions(item, f"{path}[{idx}]"))
    return issues


def test_ci_and_e2e_workflows_declare_least_privilege_read_only_permissions() -> None:
    ci = _load_workflow("ci.yml")
    e2e = _load_workflow("e2e.yml")

    assert ci.get("permissions") == {"contents": "read"}
    assert e2e.get("permissions") == {"contents": "read"}
    assert _collect_write_permissions(ci) == []
    assert _collect_write_permissions(e2e) == []

    ci_jobs = ci.get("jobs")
    assert isinstance(ci_jobs, dict)
    for job_name in ("frontend-build", "ci-summary"):
        job = ci_jobs.get(job_name)
        assert isinstance(job, dict)
        assert job.get("permissions") == {
            "contents": "read",
            "actions": "read",
        }
