"""Dependency-rule tests (AGENTS.md section 3, rules 1, 2, 5 and section 15 item 1).

The checker scans real import statements with ``ast`` (not text), so comments and
strings never cause false positives.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "blokkol"

# Modules that are never allowed inside core/ (UI, IO, platform, DB).
CORE_FORBIDDEN_PREFIXES = (
    "blokkol.adapters",
    "blokkol.apps",
    "blokkol.bootstrap",
    "flet",
    "sqlite3",
    "os",
    "pathlib",
    "shutil",
    "subprocess",
    "socket",
    "tkinter",
)
ADAPTERS_FORBIDDEN_PREFIXES = (
    "blokkol.apps",
    "blokkol.bootstrap",
    "flet",
    "subprocess",
)
APPS_FORBIDDEN_PREFIXES = ("sqlite3", "blokkol.adapters")


def imported_modules(source: str, module_name: str = "") -> set[str]:
    """Return absolute dotted names of everything imported by ``source``."""
    found: set[str] = set()
    package = module_name.rsplit(".", 1)[0] if "." in module_name else module_name
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base_parts = package.split(".") if package else []
                if node.level > 1:
                    base_parts = base_parts[: -(node.level - 1)]
                base = ".".join(base_parts)
                target = f"{base}.{node.module}" if node.module else base
            else:
                target = node.module or ""
            found.add(target)
            # "from blokkol import bootstrap" imports the submodule blokkol.bootstrap
            found.update(f"{target}.{alias.name}" for alias in node.names)
    return found


def violations(root: Path, forbidden: tuple[str, ...], *, skip: tuple[str, ...] = ()) -> list[str]:
    problems: list[str] = []
    for path in sorted(root.rglob("*.py")):
        if any(part in skip for part in path.parts):
            continue
        rel = path.relative_to(SRC.parent).with_suffix("")
        module_name = ".".join(rel.parts)
        for mod in imported_modules(path.read_text(encoding="utf-8"), module_name):
            for bad in forbidden:
                if mod == bad or mod.startswith(bad + "."):
                    problems.append(f"{path.relative_to(SRC.parent)} imports {mod}")
    return problems


def test_core_has_no_forbidden_imports() -> None:
    assert violations(SRC / "core", CORE_FORBIDDEN_PREFIXES) == []


def test_adapters_do_not_depend_on_apps_or_ui() -> None:
    assert violations(SRC / "adapters", ADAPTERS_FORBIDDEN_PREFIXES) == []


def test_apps_do_not_touch_sqlite_or_adapters() -> None:
    assert violations(SRC / "apps", APPS_FORBIDDEN_PREFIXES) == []


def test_apps_contain_no_sql() -> None:
    statement_starts = (
        "SELECT ",
        "INSERT INTO",
        "UPDATE ",
        "DELETE FROM",
        "CREATE TABLE",
        "PRAGMA ",
    )
    offenders: list[str] = []
    for path in (SRC / "apps").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node.value.strip().upper().startswith(statement_starts)
            ):
                offenders.append(f"{path.relative_to(SRC.parent)}: {node.value[:40]!r}")
    assert offenders == []


# --- the checker itself must detect violations -----------------------------


def test_checker_detects_plain_and_from_imports() -> None:
    mods = imported_modules("import sqlite3\nfrom blokkol.adapters import x\nfrom os import path\n")
    assert {"sqlite3", "blokkol.adapters", "os"} <= mods


def test_checker_detects_relative_imports_escaping_core() -> None:
    mods = imported_modules("from ...adapters import repo\n", "blokkol.core.services.transactions")
    assert "blokkol.adapters" in mods


def test_checker_detects_submodule_import_via_from() -> None:
    mods = imported_modules("from blokkol import bootstrap\n", "blokkol.core.x")
    assert "blokkol.bootstrap" in mods
