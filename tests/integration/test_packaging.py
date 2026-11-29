"""M6 groundwork: private storage override and the packaged-migrations copy."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from blokkol.apps.common import paths
from blokkol.bootstrap import open_services

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "sync_migrations.py"


@pytest.fixture(autouse=True)
def _reset_override() -> Iterator[None]:
    yield
    paths.set_data_dir_override(None)


def test_data_dir_override_wins_over_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BLOKKOL_HOME", str(tmp_path / "env-home"))
    monkeypatch.delenv("BLOKKOL_DB", raising=False)
    assert paths.data_dir() == tmp_path / "env-home"
    paths.set_data_dir_override(tmp_path / "private")
    assert paths.data_dir() == tmp_path / "private"
    assert paths.default_db_path() == tmp_path / "private" / "blokkol.db"
    monkeypatch.setenv("BLOKKOL_DB", str(tmp_path / "explicit.db"))
    assert paths.default_db_path() == tmp_path / "explicit.db"  # an explicit file still wins


def test_gui_storage_uses_the_flet_private_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("flet")
    from blokkol.apps.gui.platform import STORAGE_ENV, configure_storage

    private = tmp_path / "app-private-data"
    monkeypatch.setenv(STORAGE_ENV, str(private))
    monkeypatch.delenv("BLOKKOL_DB", raising=False)
    config = configure_storage()
    assert config.db_path == private / "blokkol.db"

    # The app creates its database there and a restart still sees the data.
    with open_services(config.db_path) as svc:
        svc.catalog.add_account("Main", "bank", "EUR")
    assert config.db_path.exists()
    with open_services(config.db_path) as svc:
        assert [a.name for a in svc.catalog.list_accounts()] == ["Main"]


def test_without_flet_storage_the_desktop_default_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("flet")
    from blokkol.apps.gui.platform import STORAGE_ENV, configure_storage

    monkeypatch.delenv(STORAGE_ENV, raising=False)
    monkeypatch.delenv("BLOKKOL_DB", raising=False)
    monkeypatch.delenv("BLOKKOL_HOME", raising=False)
    assert configure_storage().db_path.name == "blokkol.db"


def test_packaged_migrations_copy_is_never_stale() -> None:
    spec = importlib.util.spec_from_file_location("sync_migrations", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["sync_migrations"] = module
    spec.loader.exec_module(module)
    assert module.differences() == []
    assert module.MASTER.is_dir() and list(module.MASTER.glob("*.sql"))
