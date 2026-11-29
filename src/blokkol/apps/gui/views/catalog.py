"""Catalog management: accounts, vendors, categories, products, groups."""

from __future__ import annotations

import flet as ft

from blokkol.apps.gui import strings as S
from blokkol.apps.gui.host import Host
from blokkol.bootstrap import Services
from blokkol.core.domain.errors import BlokkolError
from blokkol.core.domain.models import ACCOUNT_KINDS, AccountKind

KINDS = {
    "accounts": S.C_ACCOUNTS,
    "vendors": S.C_VENDORS,
    "categories": S.C_CATEGORIES,
    "products": S.C_PRODUCTS,
    "groups": S.C_GROUPS,
}
NO_PARENT = "-"


class CatalogView:
    def __init__(self, services: Services, host: Host) -> None:
        self._svc = services
        self._host = host
        self.kind = ft.SegmentedButton(
            segments=[ft.Segment(value=k, label=v) for k, v in KINDS.items()],
            selected=["accounts"],
            on_change=self._on_kind,
        )
        self.listing = ft.Column(spacing=0, scroll=ft.ScrollMode.AUTO, expand=True)
        self.name = ft.TextField(label=S.C_NAME, dense=True, expand=True)
        self.account_kind = ft.Dropdown(
            label=S.C_KIND, value="bank", dense=True, width=130,
            options=[ft.DropdownOption(key=k, text=k) for k in ACCOUNT_KINDS],
        )  # fmt: skip
        self.currency = ft.Dropdown(label=S.C_CURRENCY, value="EUR", dense=True, width=110)
        self.parent = ft.Dropdown(label=S.C_PARENT, value=NO_PARENT, dense=True, width=190)
        self.base_unit = ft.Dropdown(label=S.C_BASE_UNIT, dense=True, width=190)
        self.brand = ft.TextField(label=S.C_BRAND, dense=True, width=150)
        self.extra_kind = ft.TextField(label=S.C_KIND, dense=True, width=150)
        self.add_button = ft.FilledButton(S.ADD, icon=ft.Icons.ADD, on_click=self.add)
        self._extras = ft.Row(wrap=True, spacing=8, run_spacing=8)

    @property
    def current(self) -> str:
        return (self.kind.selected or ["accounts"])[0]

    def build(self) -> ft.Control:
        form = ft.Column([ft.Row([self.name, self.add_button], spacing=8), self._extras], spacing=8)
        return ft.Column([self.kind, form, ft.Divider(), self.listing], spacing=10)

    def on_show(self) -> None:
        self.currency.options = [
            ft.DropdownOption(key=c.code, text=c.code) for c in self._svc.catalog.list_currencies()
        ]
        units = sorted({u.base_unit for u in self._svc.catalog.list_units()})
        self.base_unit.options = [ft.DropdownOption(key=u, text=u) for u in units]
        self.base_unit.value = self.base_unit.value or (units[0] if units else None)
        self.refresh()

    def _on_kind(self, e: object = None) -> None:
        self.refresh()

    def refresh(self) -> None:
        cat = self._svc.catalog
        kind = self.current
        lines: list[tuple[str, str]]
        if kind == "accounts":
            lines = [(a.name, f"{a.kind} · {a.currency}") for a in cat.list_accounts()]
            extras: list[ft.Control] = [self.account_kind, self.currency]
        elif kind == "vendors":
            lines = [(v.name, v.kind or "") for v in cat.list_vendors()]
            extras = [self.extra_kind]
        elif kind == "categories":
            categories = cat.list_categories()
            by_id = {c.id: c.name for c in categories}
            lines = [(c.name, by_id.get(c.parent_id or "", "")) for c in categories]
            self.parent.options = [ft.DropdownOption(key=NO_PARENT, text=S.NONE_OPTION)] + [
                ft.DropdownOption(key=c.id, text=c.name) for c in categories
            ]
            extras = [self.parent]
        elif kind == "products":
            lines = [
                (p.name, f"{p.brand or ''} {p.base_unit}".strip()) for p in cat.list_products()
            ]
            extras = [self.base_unit, self.brand]
        else:
            lines = [(g.name, g.kind or "") for g in cat.list_groups()]
            extras = [self.extra_kind]
        self._extras.controls = extras
        self.listing.controls = [
            ft.ListTile(title=ft.Text(title), subtitle=ft.Text(sub) if sub else None, dense=True)
            for title, sub in lines
        ]
        self._host.update()

    def add(self, e: object = None) -> None:
        cat = self._svc.catalog
        name = (self.name.value or "").strip()
        kind = self.current
        try:
            if kind == "accounts":
                account_kind: AccountKind = self.account_kind.value or "bank"  # type: ignore[assignment]
                cat.add_account(name, account_kind, self.currency.value or "EUR")
            elif kind == "vendors":
                cat.upsert_vendor(name, (self.extra_kind.value or "").strip() or None)
            elif kind == "categories":
                parent = self.parent.value
                cat.upsert_category(name, None if parent in (None, NO_PARENT) else parent)
            elif kind == "products":
                cat.upsert_product(
                    name, self.base_unit.value or "piece", (self.brand.value or "").strip() or None
                )
            else:
                cat.upsert_group(name, (self.extra_kind.value or "").strip() or None)
        except BlokkolError as exc:
            self._host.toast(str(exc), error=True)
            return
        self.name.value = ""
        self._host.toast(S.C_ADDED.format(name=name))
        self.refresh()
