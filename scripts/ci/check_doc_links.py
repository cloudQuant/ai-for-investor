#!/usr/bin/env python3
"""
Validate local relative links in all repo *.md files.

Checks that linked files exist to reduce documentation drift. Iteration 193
Task L (D-8): expanded scope from ``docs/**`` only to the whole repo root so
root-level entry docs (README, CONTRIBUTING, AGENTS, CHANGELOG, ...) are no
longer exempt--the Diátaxis migration had left 16+ dead links there because
the gate never scanned them.

Run from project root: python scripts/ci/check_doc_links.py
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = PROJECT_ROOT / "docs"

# Directories never scanned: vendored / generated / worktree / archive trees
# whose links are either not ours to fix or intentionally frozen.
EXCLUDED_PARTS = {
    "node_modules",
    ".git",
    ".venv",
    "venv",
    ".worktrees",
    "archived",
    "dist",
    "build",
    "evidence",
    "__pycache__",
    ".kiro",
    "clientportal.gw",  # vendored IB gateway product docs (Task F: tracked separately)
    "var",  # local evidence/report artifacts, not repository documentation
}


def _strip_inline_code(line: str) -> str:
    """Remove inline backtick code spans so regex literals like `[¥](...)` are not parsed as links."""
    return re.sub(r"(`+)([^`]*?)\1", "", line)


def extract_links(content: str, base_path: Path) -> list[tuple[int, str, str]]:
    """Extract [text](path) and [text](path#anchor) markdown links outside code blocks/spans.

    Returns list of (line_no, link_text, path_without_anchor).
    """
    # Match [text](path) or [text](path#anchor)
    pattern = re.compile(r"\[([^\]]*)\]\(([^)#]+)(?:#([^)]*))?\)")
    fence_pattern = re.compile(r"^\s*(`{3,}|~{3,})")
    in_fence: str | None = None
    results = []
    for i, line in enumerate(content.splitlines(), 1):
        fence_match = fence_pattern.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if in_fence is None:
                in_fence = marker[0] * len(marker)
                continue
            if marker[0] == in_fence[0] and len(marker) >= len(in_fence):
                in_fence = None
                continue
        if in_fence is not None:
            continue
        scan_line = _strip_inline_code(line)
        for m in pattern.finditer(scan_line):
            path_part = m.group(2).strip()
            # Markdown permits angle-bracket destinations, including absolute
            # local evidence paths such as </home/...>. Strip them before
            # resolving so they are treated as absolute, not as repo-relative.
            if path_part.startswith("<") and path_part.endswith(">"):
                path_part = path_part[1:-1].strip()
            if path_part.startswith(("http://", "https://", "mailto:")):
                continue
            if path_part.startswith("#"):
                continue
            results.append((i, m.group(1), path_part))
    return results


def resolve_path(link_path: str, base_file: Path) -> Path:
    """Resolve relative link path to absolute path."""
    base_dir = base_file.parent
    resolved = (base_dir / link_path).resolve()
    return resolved


def iter_markdown_files() -> list[Path]:
    """Yield every *.md file under the repo root, pruning excluded trees."""
    files: list[Path] = []
    for root, dirnames, filenames in os.walk(PROJECT_ROOT):
        dirnames[:] = sorted(
            d for d in dirnames if d not in EXCLUDED_PARTS and not d.startswith(".venv")
        )
        root_path = Path(root)
        for name in filenames:
            if name.endswith(".md"):
                files.append(root_path / name)
    return sorted(files)


# Historical point-in-time review manuscripts (FINAL_REVIEW.md / 评审-*.md) are
# frozen against their reviewed baseline commit and must not be rewritten when
# later commits physically decommission legacy trees (e.g. OpenData WP6-17
# c647f51cb removing src/backend/app/data_fetch/** and crypto_full_history_recovery.py).
HISTORICAL_REVIEW_DOC_RE = re.compile(r"^(?:FINAL_REVIEW|评审-[^/]+)\.md$")
WP6_17_DECOMMISSIONED_PREFIXES = (
    "src/backend/app/data_fetch/",
    "src/backend/scripts/crypto_full_history_recovery.py",
)


def is_historical_decommissioned_target(md_file: Path, resolved: Path) -> bool:
    """Allow frozen review manuscripts to cite paths later decommissioned in WP6-17."""
    if not HISTORICAL_REVIEW_DOC_RE.match(md_file.name):
        return False
    try:
        rel_target = resolved.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return False
    return rel_target.startswith(WP6_17_DECOMMISSIONED_PREFIXES)


def main() -> int:
    """Validate all local links in repo *.md files."""
    if not PROJECT_ROOT.is_dir():
        print("Project root not found:", PROJECT_ROOT)
        return 1

    errors = []
    for md_file in iter_markdown_files():
        content = md_file.read_text(encoding="utf-8")
        links = extract_links(content, md_file)
        for line_no, text, path in links:
            if path.startswith(("http", "mailto")):
                continue
            resolved = resolve_path(path, md_file)
            # 仅校验项目内链接
            try:
                if not resolved.resolve().is_relative_to(PROJECT_ROOT.resolve()):
                    continue
            except ValueError:
                continue
            if not resolved.exists():
                if is_historical_decommissioned_target(md_file, resolved):
                    continue
                rel = md_file.relative_to(PROJECT_ROOT)
                errors.append((str(rel), line_no, path, str(resolved)))

    if not errors:
        print("OK: All local doc links resolve correctly.")
        return 0

    print(f"Broken or missing doc links ({len(errors)}):\n")
    for rel_file, line_no, link_path, resolved in sorted(errors):
        print(f"  {rel_file}:{line_no}")
        print(f"    Link: {link_path}")
        print(f"    Resolved: {resolved}")
        print()
    return 1


if __name__ == "__main__":
    sys.exit(main())
