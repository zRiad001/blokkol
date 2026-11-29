"""Entry point for ``flet build`` (Android/desktop packaging). Not used by the CLI or tests.

``flet build`` packages the ``src`` directory and runs this module, so the package
and its migrations (see ``scripts/sync_migrations.py``) must live under ``src/``.
"""

import flet as ft

from blokkol.apps.gui.main import make_main

if __name__ == "__main__":
    ft.run(make_main())
