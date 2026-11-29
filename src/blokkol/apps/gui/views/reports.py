"""Reports: period summary and product price history. Presentation only."""

from __future__ import annotations

from datetime import date

import flet as ft

from blokkol.apps.gui import strings as S
from blokkol.apps.gui.host import Formatter, Host
from blokkol.apps.gui.views.transactions import recent_months
from blokkol.bootstrap import Services
from blokkol.core.domain.errors import BlokkolError
from blokkol.core.domain.models import GroupBy, Period, SummaryRow

NO_PRODUCT = "none"


class ReportsView:
    def __init__(self, services: Services, host: Host, fmt: Formatter) -> None:
        self._svc = services
        self._host = host
        self._fmt = fmt
        self._months = {m.start.strftime("%Y-%m"): m for m in recent_months(date.today())}
        self.month = ft.Dropdown(
            label=S.R_PERIOD,
            value=next(iter(self._months)),
            options=[ft.DropdownOption(key=k, text=k) for k in self._months],
            on_select=lambda e: self.refresh(),
            width=150,
        )
        self.group_by = ft.Dropdown(
            label=S.R_GROUP_BY,
            value="category",
            options=[ft.DropdownOption(key=k, text=v) for k, v in S.GROUP_BY_LABELS.items()],
            on_select=lambda e: self.refresh(),
            width=170,
        )
        self.transfers = ft.Switch(
            label=S.R_TRANSFERS, value=False, on_change=lambda e: self.refresh()
        )
        self.summary = ft.Column(spacing=0)
        self.product = ft.Dropdown(
            label=S.R_PRODUCT_PICK,
            value=NO_PRODUCT,
            options=[ft.DropdownOption(key=NO_PRODUCT, text=S.NONE_OPTION)],
            on_select=lambda e: self.refresh_product(),
            width=260,
        )
        self.history = ft.Column(spacing=0)
        self.cheapest = ft.Column(spacing=0)

    def build(self) -> ft.Control:
        return ft.Column(
            [
                ft.Text(S.R_SUMMARY, size=18, weight=ft.FontWeight.W_600),
                ft.Row([self.month, self.group_by, self.transfers], wrap=True, spacing=12),
                self.summary,
                ft.Divider(),
                ft.Text(S.R_PRODUCT, size=18, weight=ft.FontWeight.W_600),
                self.product,
                self.history,
                self.cheapest,
            ],
            spacing=10,
            scroll=ft.ScrollMode.AUTO,
        )

    def on_show(self) -> None:
        products = self._svc.catalog.list_products()
        self.product.options = [ft.DropdownOption(key=NO_PRODUCT, text=S.NONE_OPTION)] + [
            ft.DropdownOption(key=p.id, text=p.name) for p in products
        ]
        self.refresh()

    def refresh(self) -> None:
        period: Period = self._months[self.month.value or next(iter(self._months))]
        group_by: GroupBy = self.group_by.value or "category"  # type: ignore[assignment]
        report = self._svc.reports.summary(
            period, group_by, include_transfers=bool(self.transfers.value)
        )
        controls = [self._summary_row(r) for r in report.rows]
        controls += [self._summary_row(t, bold=True) for t in report.totals]
        self.summary.controls = controls or [ft.Text(S.NO_DATA, italic=True)]
        self.refresh_product(update=False)
        self._host.update()

    def _summary_row(self, row: SummaryRow, bold: bool = False) -> ft.Control:
        weight = ft.FontWeight.W_700 if bold else ft.FontWeight.W_400
        money = self._fmt.money
        return ft.ListTile(
            dense=True,
            title=ft.Text(S.TOTAL if bold else row.label, weight=weight),
            subtitle=ft.Text(
                f"{S.COL_INCOME} {money(row.income_minor, row.currency)}"
                f" · {S.COL_NET} {money(row.net_minor, row.currency)} · {row.transaction_count}"
            ),
            trailing=ft.Text(
                f"{'-' if row.spending_minor else ''}{money(row.spending_minor, row.currency)}",
                weight=weight,
            ),
        )

    def refresh_product(self, update: bool = True) -> None:
        self.history.controls = []
        self.cheapest.controls = []
        if self.product.value and self.product.value != NO_PRODUCT:
            try:
                points = self._svc.reports.product_price_history(self.product.value)
                best = self._svc.reports.cheapest_vendor_for(self.product.value, date(1970, 1, 1))
            except BlokkolError as exc:
                self._host.toast(str(exc), error=True)
                return
            self.history.controls = [
                ft.ListTile(
                    dense=True,
                    title=ft.Text(p.vendor_name or S.UNKNOWN_VENDOR),
                    subtitle=ft.Text(p.occurred_at[:10]),
                    trailing=ft.Text(
                        f"{self._fmt.money(round(p.paid_minor_per_base_unit), p.currency)}/{p.base_unit}"
                    ),
                )
                for p in points
            ]
            if best:
                self.cheapest.controls = [
                    ft.Text(S.R_CHEAPEST, weight=ft.FontWeight.W_600),
                    *[
                        ft.ListTile(
                            dense=True,
                            title=ft.Text(v.vendor_name),
                            trailing=ft.Text(
                                f"{self._fmt.money(round(v.latest_paid_minor_per_base_unit), v.currency)}"
                                f"/{v.base_unit}"
                            ),
                        )
                        for v in best
                    ],
                ]
        if update:
            self._host.update()
