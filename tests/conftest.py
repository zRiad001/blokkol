from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from blokkol.bootstrap import Services, open_services


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "blokkol.db"


@pytest.fixture
def svc(db_path: Path) -> Iterator[Services]:
    """Services over a real temporary SQLite file (never mocks)."""
    services = open_services(db_path)
    try:
        yield services
    finally:
        services.close()
