"""One-command quality gate: lint, format check, types, tests.

Usage:  python scripts/check.py        (or: make check)
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable

STEPS: list[tuple[str, list[str]]] = [
    ("ruff check", [PY, "-m", "ruff", "check", "src", "tests", "scripts"]),
    ("ruff format --check", [PY, "-m", "ruff", "format", "--check", "src", "tests", "scripts"]),
    ("mypy --strict (core)", [PY, "-m", "mypy", "--strict", "src/blokkol/core"]),
    (
        "mypy (adapters, bootstrap, apps)",
        [
            PY,
            "-m",
            "mypy",
            "src/blokkol/adapters",
            "src/blokkol/bootstrap.py",
            "src/blokkol/apps",
        ],
    ),
    ("pytest", [PY, "-m", "pytest", "-q"]),
]


def main() -> int:
    failed: list[str] = []
    for name, cmd in STEPS:
        print(f"\n=== {name} ===", flush=True)
        if subprocess.run(cmd, cwd=ROOT).returncode != 0:
            failed.append(name)
    print()
    if failed:
        print("FAILED: " + ", ".join(failed))
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
