"""Transactions list with a filter bar. Pure presentation over ``TransactionService``."""

from __future__ import annotations

from datetime import date

import flet as ft

from blokkol.apps.gui import strings as S
from blokkol.apps.gui.host import Formatter, Host
from blokkol.bootstrap import Services
from blokkol.core.domain.models import Direction, Period, Transaction, TxnFilter
from blokkol.core.domain.timeutil import local_datetime

ALL_KEY = "all"
PAGE_SIZE = 200


def recent_months(today: date, count: int = 12) -> list[Period]:
    """The last ``count`` calendar months, newest first."""
    year, month = today.year, today.month
    months: list[Period] = []
    for _ in range(count):
        months.append(Period.month(year, month))
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return months


class TransactionsView:
    def __init__(self, services: Services, host: Host, fmt: Formatter) -> None:
        self._svc = services
        self._host = host
        self._fmt = fmt
        self.search = ft.TextField(
            hint_text=S.SEARCH_HINT,
            prefix_icon=ft.Icons.SEARCH,
            dense=True,
            col={"xs": 12, "md": 6},
            on_change=lambda e: self.refresh(),
        )
        self.direction = ft.Dropdown(
            label=S.FILTER_DIRECTION,
            value=ALL_KEY,
            dense=True,
            col={"xs": 6, "md": 3},
            options=[ft.DropdownOption(key=ALL_KEY, text=S.ALL)]
            + [ft.DropdownOption(key=k, text=v) for k, v in S.DIRECTION_LABELS.items()],
            on_select=lambda e: self.refresh(),
        )
        months = recent_months(date.today())
        self._months = {m.start.strftime("%Y-%m"): m for m in months}
        self.month = ft.Dropdown(
            label=S.FILTER_MONTH,
            value=ALL_KEY,
            dense=True,
            col={"xs": 6, "md": 3},
            options=[ft.DropdownOption(key=ALL_KEY, text=S.ALL)]
            + [ft.DropdownOption(key=key, text=key) for key in self._months],
            on_select=lambda e: self.refresh(),
        )
        self.rows = ft.ListView(expand=True, spacing=0, divider_thickness=1)
        self.empty = ft.Text(S.NO_TRANSACTIONS, italic=True, visible=False)
        self.shown: list[Transaction] = []

    def build(self) -> ft.Control:
        filters = ft.ResponsiveRow([self.search, self.direction, self.month], run_spacing=8)
        return ft.Column([filters, self.empty, self.rows], spacing=8)

    def on_show(self) -> None:
        self.refresh()

    def _filter(self) -> TxnFilter:
        period = self._months.get(self.month.value or ALL_KEY)
        direction = self.direction.value
        return TxnFilter(
            date_from=period.start if period else None,
            date_to=period.end if period else None,
            direction=direction if direction in S.DIRECTION_LABELS else None,  # type: ignore[arg-type]
            text=(self.search.value or "").strip() or None,
        )

    def refresh(self) -> None:
        cat = self._svc.catalog
        names: dict[str, str] = {}
        for rows in (cat.list_vendors(), cat.list_categories(), cat.list_accounts()):
            names.update({r.id: r.name for r in rows})
        self.shown = self._svc.transactions.search(self._filter(), limit=PAGE_SIZE)
        self.rows.controls = [self._row(t, names) for t in self.shown]
        self.empty.visible = not self.shown
        self._host.update()

    def _row(self, txn: Transaction, names: dict[str, str]) -> ft.Control:
        when = local_datetime(txn.occurred_at, txn.tz_offset_min)
        title = names.get(txn.vendor_id or "") or txn.note or S.UNKNOWN_VENDOR
        if txn.direction == "transfer":
            title = f"→ {names.get(txn.transfer_account_id or '', '?')}"
        parts = [when.strftime("%Y-%m-%d %H:%M"), names.get(txn.account_id, "")]
        if txn.category_id:
            parts.append(names.get(txn.category_id, ""))
        if txn.status != "posted":
            parts.append(S.SCHEDULED_SUFFIX)
        direction: Direction = txn.direction
        sign = {"in": "+", "out": "-", "transfer": ""}[direction]
        color = {"in": ft.Colors.GREEN, "out": None, "transfer": ft.Colors.BLUE}[direction]
        return ft.ListTile(
            title=ft.Text(title, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            subtitle=ft.Text(" · ".join(p for p in parts if p), max_lines=1),
            trailing=ft.Text(
                f"{sign}{self._fmt.money(txn.amount_minor, txn.currency)}",
                color=color,
                weight=ft.FontWeight.W_600,
            ),
            on_click=lambda e, txn_id=txn.id: self._host.navigate("edit", txn_id=txn_id),
            data=txn.id,
        )
