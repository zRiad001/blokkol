"""Default file locations. The one place that knows about the platform.

Everything else receives paths through ``Config``. An Android build calls
:func:`set_data_dir_override` once at startup with the app-private directory.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "blokkol"
DB_FILE_NAME = "blokkol.db"

_data_dir_override: Path | None = None


def set_data_dir_override(path: Path | None) -> None:
    """Force the data directory (used by the Android entry point and by tests)."""
    global _data_dir_override
    _data_dir_override = path


def data_dir() -> Path:
    """Where Blokkol keeps its data on this platform.

    Order: explicit override, ``$BLOKKOL_HOME``, then the platform convention
    (``%APPDATA%`` on Windows, ``~/Library/Application Support`` on macOS,
    ``$XDG_DATA_HOME`` or ``~/.local/share`` elsewhere).
    """
    if _data_dir_override is not None:
        return _data_dir_override
    env_home = os.environ.get("BLOKKOL_HOME")
    if env_home:
        return Path(env_home).expanduser()
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / APP_DIR_NAME


def default_db_path() -> Path:
    """``$BLOKKOL_DB`` if set, else ``<data dir>/blokkol.db``."""
    env_db = os.environ.get("BLOKKOL_DB")
    if env_db:
        return Path(env_db).expanduser()
    return data_dir() / DB_FILE_NAME


def default_export_dir() -> Path:
    return data_dir() / "exports"
