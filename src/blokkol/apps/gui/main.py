"""Flet desktop/mobile app shell. Thin: builds the services, owns navigation, nothing else."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import flet as ft

from blokkol.apps.common.config import Config
from blokkol.apps.gui import strings as S
from blokkol.apps.gui.host import Formatter
from blokkol.apps.gui.platform import configure_storage
from blokkol.apps.gui.views.catalog import CatalogView
from blokkol.apps.gui.views.edit import EditTransactionView
from blokkol.apps.gui.views.reports import ReportsView
from blokkol.apps.gui.views.transactions import TransactionsView
from blokkol.bootstrap import Services, open_services

# screen name -> index of the navigation destination that stays highlighted
NAV_INDEX = {"transactions": 0, "edit": 1, "reports": 2, "catalog": 3}


class App:
    """Implements the ``Host`` protocol over a Flet ``Page``."""

    def __init__(self, page: ft.Page, services: Services) -> None:
        self.page = page
        self.services = services
        self.fmt = Formatter(services)
        self.body = ft.Container(padding=ft.Padding.symmetric(horizontal=12, vertical=8))
        self.nav = ft.NavigationBar(
            selected_index=0,
            on_change=self._on_nav,
            destinations=[
                ft.NavigationBarDestination(icon=ft.Icons.RECEIPT_LONG, label=S.NAV_TRANSACTIONS),
                ft.NavigationBarDestination(icon=ft.Icons.ADD_CIRCLE, label=S.NAV_ADD),
                ft.NavigationBarDestination(icon=ft.Icons.BAR_CHART, label=S.NAV_REPORTS),
                ft.NavigationBarDestination(icon=ft.Icons.CATEGORY, label=S.NAV_CATALOG),
            ],
        )
        self.screens: dict[str, Callable[..., Any]] = {
            "transactions": lambda **_: TransactionsView(services, self, self.fmt),
            "edit": lambda txn_id=None, **_: EditTransactionView(services, self, self.fmt, txn_id),
            "reports": lambda **_: ReportsView(services, self, self.fmt),
            "catalog": lambda **_: CatalogView(services, self),
        }
        self.current: Any = None

    # ---- Host protocol -------------------------------------------------

    def update(self) -> None:
        if self.page is not None:
            self.page.update()

    def toast(self, message: str, *, error: bool = False) -> None:
        bar = ft.SnackBar(
            ft.Text(message, color=ft.Colors.ON_ERROR if error else None),
            bgcolor=ft.Colors.ERROR if error else None,
        )
        self.page.show_dialog(bar)

    def confirm(self, title: str, message: str, on_yes: Callable[[], None]) -> None:
        def yes(e: object) -> None:
            self.page.pop_dialog()
            on_yes()

        self.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text(title),
                content=ft.Text(message),
                actions=[
                    ft.TextButton(S.CANCEL, on_click=lambda e: self.page.pop_dialog()),
                    ft.FilledButton(S.DELETE, on_click=yes),
                ],
            )
        )

    def navigate(self, screen: str, **params: Any) -> None:
        self.current = self.screens[screen](**params)
        self.nav.selected_index = NAV_INDEX[screen]
        self.body.content = self.current.build()
        self.current.on_show()
        self.update()

    def _on_nav(self, e: ft.Event[ft.NavigationBar]) -> None:
        screens = ["transactions", "edit", "reports", "catalog"]
        self.navigate(screens[int(e.control.selected_index or 0)])


def build_app(page: ft.Page, services: Services) -> App:
    page.title = S.APP_TITLE
    page.theme_mode = ft.ThemeMode.SYSTEM
    page.theme = ft.Theme(color_scheme_seed=ft.Colors.TEAL)
    page.padding = 0
    app = App(page, services)
    page.navigation_bar = app.nav
    page.add(ft.SafeArea(app.body, expand=True))
    app.navigate("transactions")
    return app


def make_main(config: Config | None = None) -> Callable[[ft.Page], None]:
    def main(page: ft.Page) -> None:
        cfg = config or configure_storage()
        services = open_services(cfg.db_path)
        page.on_close = lambda e: services.close()
        build_app(page, services)

    return main


def run() -> None:
    """Console-script entry point: ``blokkol-gui``."""
    ft.run(make_main())


if __name__ == "__main__":
    run()
