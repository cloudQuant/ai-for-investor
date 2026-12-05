#!/usr/bin/env python3
"""项目诊断脚本 - 分析代码质量和可改进之处"""

from __future__ import annotations

import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

# 项目根目录 (scripts/diagnostics/diagnose_project.py -> repo root)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "src" / "backend"
FRONTEND_DIR = PROJECT_ROOT / "src" / "frontend"


def run_command(
    cmd_args: Sequence[str],
    cwd: Path | None = None,
    timeout: int = 60,
) -> tuple[int, str, str]:
    """以无 shell 参数列表安全运行外部命令并返回结果。"""
    try:
        result = subprocess.run(
            list(cmd_args),
            shell=False,
            capture_output=True,
            text=True,
            cwd=cwd or PROJECT_ROOT,
            timeout=timeout,
        )
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "Command timed out"
    except (FileNotFoundError, OSError) as exc:
        return -1, "", str(exc)


def check_ruff() -> list[str]:
    """检查 Ruff lint 状态"""
    print("\n" + "=" * 60)
    print("1. RUFF LINT 检查")
    print("=" * 60)

    ret, stdout, _stderr = run_command(
        ["ruff", "check", "app/", "--output-format=concise"],
        cwd=BACKEND_DIR,
    )

    if ret == 0:
        print("Ruff 检查通过，无错误")
        return []

    errors = [line for line in stdout.strip().splitlines() if line.strip()]
    error_counts: dict[str, int] = defaultdict(int)

    for line in errors[:50]:
        if ":" in line:
            parts = line.split(":")
            if len(parts) >= 4:
                error_code = parts[-1].strip().split()[0] if parts[-1].strip() else "unknown"
                error_counts[error_code] += 1

    print(f"发现 {len(errors)} 个 Ruff 错误")
    for code, count in sorted(error_counts.items(), key=lambda x: -x[1]):
        print(f"  - {code}: {count} 处")

    return errors[:20]


def check_typescript() -> list[str]:
    """检查 TypeScript 状态"""
    print("\n" + "=" * 60)
    print("2. TYPESCRIPT 类型检查")
    print("=" * 60)

    ret, stdout, stderr = run_command(
        ["npx", "vue-tsc", "--noEmit"],
        cwd=FRONTEND_DIR,
        timeout=120,
    )
    combined = "\n".join(f"{stdout}\n{stderr}".splitlines()[:50])

    if ret == 0 or "error TS" not in combined:
        print("TypeScript 检查通过")
        return []

    errors = [line for line in combined.splitlines() if "error TS" in line]
    print(f"发现 {len(errors)} 个 TypeScript 错误")
    for err in errors[:10]:
        print(f"  - {err[:100]}")

    return errors[:10]


def check_tests() -> None:
    """检查测试覆盖率"""
    print("\n" + "=" * 60)
    print("3. 测试覆盖率分析")
    print("=" * 60)

    run_command(
        [sys.executable, "-m", "pytest", "tests/", "-q", "--tb=no", "--co"],
        cwd=BACKEND_DIR,
        timeout=30,
    )

    coverage_file = BACKEND_DIR / ".coverage"
    if coverage_file.exists():
        _ret, stdout, _stderr = run_command(
            [sys.executable, "-m", "coverage", "report", "--skip-covered"],
            cwd=BACKEND_DIR,
            timeout=30,
        )
        if stdout:
            print("低覆盖率模块:")
            for line in stdout.splitlines()[2:32]:
                if line.strip() and "%" in line:
                    parts = line.split()
                    if len(parts) >= 4:
                        coverage = parts[-1]
                        try:
                            cov_val = int(coverage.replace("%", ""))
                            if cov_val < 50:
                                print(f"  - {parts[0]}: {coverage}")
                        except ValueError:
                            pass
    else:
        print("未找到覆盖率数据，运行快速测试统计...")
        _ret, stdout, stderr = run_command(
            [sys.executable, "-m", "pytest", "tests/", "-q", "--tb=no"],
            cwd=BACKEND_DIR,
            timeout=120,
        )
        tail_lines = f"{stdout}\n{stderr}".strip().splitlines()[-5:]
        print("\n".join(tail_lines))


def find_todos() -> list[dict[str, Any]]:
    """查找代码中的 TODO/FIXME 注释"""
    print("\n" + "=" * 60)
    print("4. TODO/FIXME 注释分析")
    print("=" * 60)

    todos: list[dict[str, Any]] = []
    patterns = [
        (r"#\s*TODO[:\s]*(.+)", "TODO"),
        (r"#\s*FIXME[:\s]*(.+)", "FIXME"),
        (r"//\s*TODO[:\s]*(.+)", "TODO"),
        (r"//\s*FIXME[:\s]*(.+)", "FIXME"),
    ]

    for ext in ["*.py", "*.ts", "*.vue"]:
        search_root = BACKEND_DIR if ext.endswith(".py") else FRONTEND_DIR
        if not search_root.is_dir():
            continue
        for file_path in search_root.rglob(ext):
            if "node_modules" in str(file_path) or "__pycache__" in str(file_path):
                continue
            try:
                content = file_path.read_text(encoding="utf-8")
                for line_num, line in enumerate(content.splitlines(), 1):
                    for pattern, tag in patterns:
                        match = re.search(pattern, line, re.IGNORECASE)
                        if match:
                            todos.append(
                                {
                                    "file": str(file_path.relative_to(PROJECT_ROOT)),
                                    "line": line_num,
                                    "tag": tag,
                                    "text": match.group(1).strip()[:50],
                                }
                            )
            except (OSError, UnicodeDecodeError):
                pass

    if todos:
        print(f"发现 {len(todos)} 处 TODO/FIXME:")
        for todo in todos[:20]:
            print(f"  - [{todo['tag']}] {todo['file']}:{todo['line']} - {todo['text']}")
    else:
        print("无遗留 TODO/FIXME")

    return todos


def check_security() -> list[str]:
    """检查安全问题"""
    print("\n" + "=" * 60)
    print("5. 安全扫描 (Bandit)")
    print("=" * 60)

    ret, stdout, stderr = run_command(
        ["bandit", "-r", "app/", "-q"],
        cwd=BACKEND_DIR,
        timeout=60,
    )
    combined = "\n".join(f"{stdout}\n{stderr}".splitlines()[:30])

    if ret == 0 or "No issues identified" in combined:
        print("无安全问题")
        return []

    issues = [line for line in combined.splitlines() if "Issue:" in line or "Test ID:" in line]
    if issues:
        print(f"发现 {len(issues)} 个安全告警:")
        for issue in issues[:10]:
            print(f"  - {issue[:100]}")
    else:
        print(combined[:500] if combined else "无输出")

    return issues


def check_dependencies() -> None:
    """检查依赖更新"""
    print("\n" + "=" * 60)
    print("6. 依赖分析")
    print("=" * 60)

    pyproject = BACKEND_DIR / "pyproject.toml"
    if pyproject.exists():
        _ret, stdout, _stderr = run_command(
            [sys.executable, "-m", "pip", "list", "--outdated"],
            cwd=BACKEND_DIR,
            timeout=30,
        )
        if stdout and "Package" in stdout:
            lines = stdout.strip().splitlines()[2:22]
            if lines:
                print("Python 依赖更新:")
                for line in lines[:10]:
                    print(f"  - {line}")
            else:
                print("Python 依赖均为最新")

    package_json = FRONTEND_DIR / "package.json"
    if package_json.exists():
        _ret, stdout, _stderr = run_command(
            ["npm", "outdated"],
            cwd=FRONTEND_DIR,
            timeout=60,
        )
        if stdout.strip():
            print("Node 依赖更新:")
            for line in stdout.strip().splitlines()[:10]:
                print(f"  - {line}")
        else:
            print("Node 依赖均为最新")


def check_code_patterns() -> list[str]:
    """检查代码模式问题"""
    print("\n" + "=" * 60)
    print("7. 代码模式分析")
    print("=" * 60)

    issues: list[str] = []

    except_count = 0
    for file_path in BACKEND_DIR.rglob("*.py"):
        if "__pycache__" in str(file_path):
            continue
        try:
            content = file_path.read_text(encoding="utf-8")
            count = len(re.findall(r"except\s+Exception\s*:", content))
            if count > 0:
                except_count += count
                if count >= 3:
                    rel = file_path.relative_to(PROJECT_ROOT)
                    issues.append(f"高频 except Exception: {rel} ({count}处)")
        except (OSError, UnicodeDecodeError):
            pass

    print(f"宽泛异常捕获 (except Exception): {except_count} 处")

    any_count = 0
    for file_path in BACKEND_DIR.rglob("*.py"):
        if "__pycache__" in str(file_path):
            continue
        try:
            content = file_path.read_text(encoding="utf-8")
            count = len(re.findall(r":\s*Any\b", content))
            if count > 0:
                any_count += count
                if count >= 3:
                    rel = file_path.relative_to(PROJECT_ROOT)
                    issues.append(f"高频 Any 类型: {rel} ({count}处)")
        except (OSError, UnicodeDecodeError):
            pass

    print(f"Any 类型使用: {any_count} 处")

    console_count = 0
    for file_path in FRONTEND_DIR.rglob("*.ts"):
        if "node_modules" in str(file_path) or ".test." in str(file_path):
            continue
        try:
            content = file_path.read_text(encoding="utf-8")
            count = len(re.findall(r"console\.(log|error|warn)\s*\(", content))
            if count > 0:
                console_count += count
                if count >= 2:
                    rel = file_path.relative_to(PROJECT_ROOT)
                    issues.append(f"console 输出: {rel} ({count}处)")
        except (OSError, UnicodeDecodeError):
            pass

    print(f"前端 console 输出: {console_count} 处")
    return issues


def check_documentation() -> list[str]:
    """检查文档完整性"""
    print("\n" + "=" * 60)
    print("8. 文档完整性检查")
    print("=" * 60)

    issues: list[str] = []
    api_docs = list((PROJECT_ROOT / "docs").glob("API*.md"))
    print(f"API 文档: {len(api_docs)} 个")

    for doc_name in ("README.md", "CHANGELOG.md", "CONTRIBUTING.md"):
        if (PROJECT_ROOT / doc_name).exists():
            print(f"{doc_name} 存在")
        else:
            issues.append(f"缺少 {doc_name}")
            print(f"缺少 {doc_name}")

    return issues


def check_architecture() -> list[str]:
    """检查架构问题"""
    print("\n" + "=" * 60)
    print("9. 架构健康度检查")
    print("=" * 60)

    issues: list[str] = []
    large_files: list[tuple[Path, int]] = []
    for ext in ["*.py", "*.ts", "*.vue"]:
        search_root = BACKEND_DIR if ext.endswith(".py") else FRONTEND_DIR
        if not search_root.is_dir():
            continue
        for file_path in search_root.rglob(ext):
            if "node_modules" in str(file_path) or "__pycache__" in str(file_path):
                continue
            try:
                lines = len(file_path.read_text(encoding="utf-8").splitlines())
                if lines > 500:
                    large_files.append((file_path.relative_to(PROJECT_ROOT), lines))
            except (OSError, UnicodeDecodeError):
                pass

    if large_files:
        print("大文件 (>500行):")
        for path, lines in sorted(large_files, key=lambda x: -x[1])[:10]:
            print(f"  - {path}: {lines} 行")
            issues.append(f"大文件需拆分: {path}")
    else:
        print("无超大文件")

    print("\n检查模块导入...")
    _ret, stdout, stderr = run_command(
        [sys.executable, "-c", "from app.main import app; print('导入成功')"],
        cwd=BACKEND_DIR,
        timeout=30,
    )
    combined = f"{stdout}\n{stderr}".strip()
    if "成功" in combined:
        print("无循环导入问题")
    else:
        print(f"导入问题: {combined[:200]}")
        issues.append("模块导入问题")

    return issues


def generate_summary() -> list[dict[str, str]]:
    """生成改进建议摘要"""
    print("\n" + "=" * 60)
    print("改进建议摘要")
    print("=" * 60)

    suggestions: list[dict[str, str]] = []

    ruff_errors = check_ruff()
    if ruff_errors:
        suggestions.append(
            {
                "priority": "P1",
                "category": "代码规范",
                "issue": f"Ruff lint 错误 ({len(ruff_errors)}处)",
                "action": "运行 ruff check --fix 自动修复",
            }
        )

    ts_errors = check_typescript()
    if ts_errors:
        suggestions.append(
            {
                "priority": "P1",
                "category": "类型安全",
                "issue": f"TypeScript 错误 ({len(ts_errors)}处)",
                "action": "修复类型定义错误",
            }
        )

    check_tests()

    todos = find_todos()
    if todos:
        suggestions.append(
            {
                "priority": "P2",
                "category": "代码清理",
                "issue": f"TODO/FIXME 注释 ({len(todos)}处)",
                "action": "处理或删除遗留注释",
            }
        )

    security = check_security()
    if security:
        suggestions.append(
            {
                "priority": "P1",
                "category": "安全",
                "issue": f"安全告警 ({len(security)}处)",
                "action": "评估并修复安全问题",
            }
        )

    check_dependencies()

    patterns = check_code_patterns()
    if patterns:
        suggestions.append(
            {
                "priority": "P2",
                "category": "代码质量",
                "issue": "代码模式问题",
                "action": "优化异常处理和类型定义",
            }
        )

    docs = check_documentation()
    if docs:
        suggestions.append(
            {
                "priority": "P3",
                "category": "文档",
                "issue": "文档不完整",
                "action": "补充缺失文档",
            }
        )

    arch = check_architecture()
    if arch:
        suggestions.append(
            {
                "priority": "P2",
                "category": "架构",
                "issue": "架构健康度问题",
                "action": "拆分大文件，优化模块结构",
            }
        )

    print("\n" + "=" * 60)
    print("改进优化建议汇总")
    print("=" * 60)

    if suggestions:
        for i, item in enumerate(suggestions, 1):
            print(f"\n{i}. [{item['priority']}] {item['category']}")
            print(f"   问题: {item['issue']}")
            print(f"   行动: {item['action']}")
    else:
        print("\n项目状态良好，无重大改进需求")

    return suggestions


if __name__ == "__main__":
    print("=" * 60)
    print("ai-for-investor 项目诊断报告")
    print(f"时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    generate_summary()

    print("\n" + "=" * 60)
    print("诊断完成")
    print("=" * 60)
