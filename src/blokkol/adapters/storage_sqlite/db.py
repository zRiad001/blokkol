"""SQLite connection, PRAGMAs and the tiny migration runner.

Migrations are plain ``NNNN_name.sql`` files applied in order. The applied
version is stored in ``PRAGMA user_version``; each file runs inside its own
transaction together with the version bump, so a failed migration leaves the
database untouched. Applied migrations are never edited (add a new one).
"""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

_MIGRATION_NAME = re.compile(r"^(\d{4})_[A-Za-z0-9_]+\.sql$")


class MigrationError(RuntimeError):
    """The migrations on disk and the database disagree."""


def find_migrations_dir() -> Path:
    """Locate migrations: inside the installed package, else the source checkout."""
    here = Path(__file__).resolve()
    packaged = here.parents[2] / "migrations"  # blokkol/migrations (wheel layout)
    if packaged.is_dir():
        return packaged
    checkout = here.parents[4] / "schema" / "migrations"  # repo/schema/migrations
    if checkout.is_dir():
        return checkout
    raise MigrationError("could not find the migrations directory")


def _casefold(value: str | None) -> str | None:
    return None if value is None else value.casefold()


def connect(path: str | os.PathLike[str]) -> sqlite3.Connection:
    """Open a connection with foreign keys on and WAL journaling (file databases).

    The connection is in autocommit mode (``isolation_level=None``); the unit of
    work issues explicit BEGIN/COMMIT so transaction boundaries are visible.
    """
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # SQLite's NOCASE/LIKE only fold ASCII; names like "Əsas"/"əsas" need real Unicode folding.
    conn.create_function("casefold", 1, _casefold, deterministic=True)
    conn.execute("PRAGMA busy_timeout = 5000")
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def list_migrations(directory: Path | None = None) -> list[tuple[int, Path]]:
    """Return ``(version, path)`` pairs sorted by version; versions must be contiguous."""
    directory = directory or find_migrations_dir()
    found: list[tuple[int, Path]] = []
    for path in directory.iterdir():
        match = _MIGRATION_NAME.match(path.name)
        if match:
            found.append((int(match.group(1)), path))
    found.sort()
    for expected, (version, path) in enumerate(found, start=1):
        if version != expected:
            raise MigrationError(f"migration numbering gap before {path.name}")
    return found


def current_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def migrate(conn: sqlite3.Connection, directory: Path | None = None) -> list[int]:
    """Apply every pending migration. Returns the versions applied (empty = no-op)."""
    migrations = list_migrations(directory)
    latest = migrations[-1][0] if migrations else 0
    current = current_version(conn)
    if current > latest:
        raise MigrationError(
            f"database is at schema version {current} but this app only knows up to {latest}; "
            "upgrade the app"
        )
    applied: list[int] = []
    for version, path in migrations:
        if version <= current:
            continue
        script = path.read_text(encoding="utf-8")
        try:
            conn.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {version};\nCOMMIT;")
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise MigrationError(f"migration {path.name} failed: {exc}") from exc
        applied.append(version)
    return applied


class Database:
    """One SQLite file (or ``:memory:``), migrated and ready for units of work."""

    def __init__(self, path: str | os.PathLike[str], migrations_dir: Path | None = None) -> None:
        self.path = str(path)
        self.connection = connect(path)
        self._depth = 0  # nesting depth of units of work; managed by the unit of work
        migrate(self.connection, migrations_dir)

    def close(self) -> None:
        self.connection.close()
