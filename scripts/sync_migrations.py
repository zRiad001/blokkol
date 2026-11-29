"""Copy ``schema/migrations`` into ``src/blokkol/migrations`` before ``flet build``.

``flet build`` packages ``src/`` only, so the master migrations (which live at the repo
root, AGENTS.md section 15.2) must be copied next to the package for the app to find them.
The copy is git-ignored. ``--check`` fails if a copy exists and differs from the master.

Usage:  python scripts/sync_migrations.py [--check]
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MASTER = ROOT / "schema" / "migrations"
COPY = ROOT / "src" / "blokkol" / "migrations"


def differences() -> list[str]:
    if not COPY.exists():
        return []
    master = {p.name: p.read_bytes() for p in MASTER.glob("*.sql")}
    copy = {p.name: p.read_bytes() for p in COPY.glob("*.sql")}
    return sorted(
        name for name in master.keys() | copy.keys() if master.get(name) != copy.get(name)
    )


def main() -> int:
    if "--check" in sys.argv:
        stale = differences()
        if stale:
            print("stale packaged migrations: " + ", ".join(stale))
            return 1
        print("packaged migrations are in sync (or absent)")
        return 0
    if COPY.exists():
        shutil.rmtree(COPY)
    shutil.copytree(MASTER, COPY)
    print(f"copied {len(list(COPY.glob('*.sql')))} migrations to {COPY}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
