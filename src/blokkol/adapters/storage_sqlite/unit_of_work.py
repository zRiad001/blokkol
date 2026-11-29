"""Transaction boundary for the SQLite adapter.

Re-entrant: the outermost ``with`` issues BEGIN IMMEDIATE/COMMIT, nested ones use
SAVEPOINTs, so an inner failure that the caller handles rolls back only the
inner writes. ``sqlite3.IntegrityError`` is translated into the domain's
``ConstraintViolation`` on the way out.
"""

from __future__ import annotations

import sqlite3
from types import TracebackType

from blokkol.adapters.storage_sqlite.db import Database
from blokkol.adapters.storage_sqlite.repositories import SqliteRepositories
from blokkol.core.domain.errors import ConstraintViolation


class SqliteUnitOfWork:
    def __init__(self, database: Database) -> None:
        self._db = database
        self._repos = SqliteRepositories(database.connection)

    def __enter__(self) -> SqliteRepositories:
        conn = self._db.connection
        if self._db._depth == 0:
            # IMMEDIATE takes the write lock up front, so concurrent writers queue behind
            # busy_timeout instead of failing with "database is locked" when a read-then-write
            # transaction tries to upgrade. In WAL mode readers are not blocked.
            conn.execute("BEGIN IMMEDIATE")
        else:
            conn.execute(f"SAVEPOINT sp{self._db._depth}")
        self._db._depth += 1
        return self._repos

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        conn = self._db.connection
        self._db._depth -= 1
        depth = self._db._depth
        failed = exc_type is not None
        if depth > 0:
            name = f"sp{depth}"
            if failed:
                conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
        elif failed:
            conn.execute("ROLLBACK")
        else:
            try:
                conn.execute("COMMIT")
            except sqlite3.Error:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        if isinstance(exc, sqlite3.IntegrityError):
            raise ConstraintViolation(str(exc)) from exc
