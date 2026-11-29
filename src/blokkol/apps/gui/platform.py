"""The only module in the GUI that touches OS or packaging specifics.

Flet sets ``FLET_APP_STORAGE_DATA`` to the app-private data directory when it runs
as a packaged desktop or mobile app (on Android that is the app's own storage).
Outside such a build the normal desktop defaults from ``apps/common/paths.py`` apply.
"""

from __future__ import annotations

import os
from pathlib import Path

from blokkol.apps.common.config import Config
from blokkol.apps.common.paths import set_data_dir_override

STORAGE_ENV = "FLET_APP_STORAGE_DATA"


def configure_storage() -> Config:
    """Point the app at its private data directory (if any) and return the config."""
    private = os.environ.get(STORAGE_ENV)
    if private:
        set_data_dir_override(Path(private))
    return Config()
