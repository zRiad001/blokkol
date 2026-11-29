"""Add / edit a transaction, with an inline items editor and a live reconcile indicator.

The view collects what the user typed and hands it to ``TransactionService``. The
only arithmetic here is the shared, pure ``reconcile`` helper from the core, used to
paint the indicator; the services re-check every rule when saving.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import flet as ft

from blokkol.apps.common.inputs import parse_when
from blokkol.apps.gui import strings as S
from blokkol.apps.gui.host import Formatter, Host
from blokkol.bootstrap import Services
from blokkol.core.domain.errors import BlokkolError, ValidationError
from blokkol.core.domain.models import (
    Account,
    Direction,
    ItemDraft,
    NewItem,
    NewTransaction,
    TransactionPatch,
)
from blokkol.core.domain.money import from_minor, parse_decimal, to_minor
from blokkol.core.domain.reconcile import line_total, reconcile_difference, reconcile_state
from blokkol.core.domain.timeutil import local_datetime
from blokkol.core.domain.units import format_quantity, quantity_to_milli

NO_UNIT = "-"


@dataclass
class ItemRow:
    """The controls of one line in the items editor."""

    name: ft.TextField
    qty: ft.TextField
    unit: ft.Dropdown
    list_price: ft.TextField
    discount: ft.TextField
    container: ft.Control
    item_id: str | None = None
    carried: dict[str, object] = field(default_factory=dict)  # product/category kept on edit


class EditTransactionView:
    def __init__(
        self, services: Services, host: Host, fmt: Formatter, txn_id: str | None = None
    ) -> None:
        self._svc = services
        self._host = host
        self._fmt = fmt
        self.txn_id = txn_id
        self._accounts: list[Account] = services.catalog.list_accounts()
        self._units = services.catalog.list_units()
        self.rows: list[ItemRow] = []

        change = self._on_change
        self.account = ft.Dropdown(
            label=S.F_ACCOUNT,
            options=[
                ft.DropdownOption(key=a.id, text=f"{a.name} ({a.currency})") for a in self._accounts
            ],
            value=self._accounts[0].id if self._accounts else None,
            on_select=lambda e: self._on_change(),
            col={"xs": 12, "md": 6},
        )
        self.direction = ft.Dropdown(
            label=S.F_DIRECTION,
            value="out",
            options=[ft.DropdownOption(key=k, text=v) for k, v in S.DIRECTION_LABELS.items()],
            on_select=lambda e: self._on_direction(),
            col={"xs": 12, "md": 6},
        )
        self.to_account = ft.Dropdown(
            label=S.F_TO_ACCOUNT,
            options=[ft.DropdownOption(key=a.id, text=a.name) for a in self._accounts],
            visible=False,
            col={"xs": 12, "md": 6},
        )
        self.amount = ft.TextField(
            label=S.F_AMOUNT, keyboard_type=ft.KeyboardType.NUMBER, on_change=change,
            col={"xs": 6, "md": 3},
        )  # fmt: skip
        self.adjustment = ft.TextField(
            label=S.F_ADJUSTMENT, keyboard_type=ft.KeyboardType.NUMBER, on_change=change,
            col={"xs": 6, "md": 3},
        )  # fmt: skip
        self.when = ft.TextField(
            label=S.F_WHEN,
            value=parse_when(None).strftime("%Y-%m-%d %H:%M"),
            col={"xs": 12, "md": 6},
        )
        self.vendor = ft.TextField(label=S.F_VENDOR, col={"xs": 12, "md": 6})
        self.category = ft.TextField(label=S.F_CATEGORY, col={"xs": 12, "md": 6})
        self.group = ft.TextField(label=S.F_GROUP, col={"xs": 12, "md": 6})
        self.tags = ft.TextField(label=S.F_TAGS, col={"xs": 12, "md": 6})
        self.method = ft.TextField(label=S.F_METHOD, col={"xs": 12, "md": 6})
        self.note = ft.TextField(label=S.F_NOTE, col={"xs": 12, "md": 6})

        self.indicator_icon = ft.Icon(ft.Icons.INFO)
        self.indicator_text = ft.Text("")
        self.indicator = ft.Container(
            content=ft.Row([self.indicator_icon, self.indicator_text], spacing=8),
            padding=10,
            border_radius=8,
        )
        self.indicator_state = "no_items"
        self.items_column = ft.Column(spacing=8)
        self.allocate_button = ft.TextButton(S.ALLOCATE_REMAINDER, on_click=self.allocate_remainder)
        self.delete_button = ft.TextButton(
            S.DELETE, icon=ft.Icons.DELETE, visible=txn_id is not None, on_click=self.ask_delete
        )

    # ------------------------------------------------------------------ layout

    def build(self) -> ft.Control:
        title = S.TITLE_EDIT if self.txn_id else S.TITLE_NEW
        if not self._accounts:
            return ft.Column([ft.Text(title, size=20), ft.Text(S.NO_ACCOUNTS)])
        form = ft.ResponsiveRow(
            [
                self.account, self.direction, self.to_account, self.amount, self.adjustment,
                self.when, self.vendor, self.category, self.group, self.tags, self.method,
                self.note,
            ],
            run_spacing=8,
        )  # fmt: skip
        actions = ft.Row(
            [
                ft.FilledButton(S.SAVE, icon=ft.Icons.SAVE, on_click=self.save),
                ft.OutlinedButton(S.CANCEL, on_click=lambda e: self._host.navigate("transactions")),
                self.delete_button,
            ],
            wrap=True,
        )
        return ft.Column(
            [
                ft.Text(title, size=20, weight=ft.FontWeight.W_600),
                form,
                ft.Text(S.ITEMS_TITLE, weight=ft.FontWeight.W_600),
                self.indicator,
                self.items_column,
                ft.Row(
                    [
                        ft.TextButton(S.ADD_ITEM, icon=ft.Icons.ADD, on_click=self.add_row),
                        self.allocate_button,
                    ],
                    wrap=True,
                ),
                actions,
            ],
            spacing=12,
            scroll=ft.ScrollMode.AUTO,
        )

    def on_show(self) -> None:
        if self.txn_id:
            self._load()
        self._on_direction()
        self._update_indicator()

    # ----------------------------------------------------------------- loading

    def _load(self) -> None:
        full = self._svc.transactions.get(self.txn_id or "")
        txn = full.transaction
        exponent = self._fmt.exponent(txn.currency)
        names: dict[str, str] = {}
        cat = self._svc.catalog
        for rows in (cat.list_vendors(), cat.list_categories(), cat.list_groups(), cat.list_tags()):
            names.update({r.id: r.name for r in rows})
        self.account.value = txn.account_id
        self.direction.value = txn.direction
        self.to_account.value = txn.transfer_account_id
        self.amount.value = str(from_minor(txn.amount_minor, exponent))
        self.adjustment.value = (
            str(from_minor(txn.adjustment_minor, exponent)) if txn.adjustment_minor else ""
        )
        self.when.value = local_datetime(txn.occurred_at, txn.tz_offset_min).strftime(
            "%Y-%m-%d %H:%M"
        )
        self.vendor.value = names.get(txn.vendor_id or "", "")
        self.category.value = names.get(txn.category_id or "", "")
        self.group.value = names.get(txn.group_id or "", "")
        self.tags.value = ", ".join(names.get(t, "") for t in txn.tag_ids)
        self.method.value = txn.method or ""
        self.note.value = txn.note or ""
        self.rows.clear()
        self.items_column.controls.clear()
        for item in full.items:
            row = self._new_row(item_id=item.id)
            row.name.value = item.name
            row.qty.value = format_quantity(item.quantity_milli)
            row.unit.value = item.unit or NO_UNIT
            row.list_price.value = str(from_minor(item.list_price_minor, exponent))
            row.discount.value = (
                str(from_minor(item.discount_minor, exponent)) if item.discount_minor else ""
            )
            row.carried = {
                "product_id": item.product_id,
                "category_id": item.category_id,
                "item_type": item.item_type,
                "note": item.note,
                "tag_ids": item.tag_ids,
            }

    # ------------------------------------------------------------- item editor

    def _new_row(self, item_id: str | None = None) -> ItemRow:
        change = self._on_change
        name = ft.TextField(label=S.ITEM_NAME, dense=True, col={"xs": 12, "md": 4})
        qty = ft.TextField(
            label=S.ITEM_QTY, value="1", dense=True, on_change=change, col={"xs": 3, "md": 1}
        )
        unit = ft.Dropdown(
            label=S.ITEM_UNIT,
            value=NO_UNIT,
            dense=True,
            options=[ft.DropdownOption(key=NO_UNIT, text=NO_UNIT)]
            + [ft.DropdownOption(key=u.code, text=u.code) for u in self._units],
            col={"xs": 4, "md": 2},
        )
        price = ft.TextField(
            label=S.ITEM_LIST, dense=True, on_change=change, col={"xs": 5, "md": 2}
        )
        discount = ft.TextField(
            label=S.ITEM_DISCOUNT, dense=True, on_change=change, col={"xs": 5, "md": 2}
        )
        row = ItemRow(name, qty, unit, price, discount, container=ft.Container(), item_id=item_id)
        remove = ft.IconButton(
            ft.Icons.CLOSE, tooltip=S.DELETE, on_click=lambda e, r=row: self.remove_row(r),
            col={"xs": 2, "md": 1},
        )  # fmt: skip
        row.container = ft.ResponsiveRow([name, qty, unit, price, discount, remove], run_spacing=4)
        self.rows.append(row)
        self.items_column.controls.append(row.container)
        return row

    def add_row(self, e: object = None) -> ItemRow:
        row = self._new_row()
        self._update_indicator()
        return row

    def remove_row(self, row: ItemRow) -> None:
        self.rows.remove(row)
        self.items_column.controls.remove(row.container)
        self._update_indicator()

    def allocate_remainder(self, e: object = None) -> None:
        """Append an "Other / unallocated" row for whatever the items do not cover yet."""
        parsed = self._parse_numbers()
        if parsed is None:
            return
        amount, adjustment, totals = parsed
        difference = reconcile_difference(amount, adjustment, totals)
        if difference <= 0:
            return
        row = self._new_row()
        row.name.value = S.UNALLOCATED_NAME
        row.list_price.value = str(from_minor(difference, self._exponent()))
        self._update_indicator()

    # -------------------------------------------------------------- indicator

    def _currency(self) -> str:
        account = next((a for a in self._accounts if a.id == self.account.value), None)
        return account.currency if account else "EUR"

    def _exponent(self) -> int:
        return self._fmt.exponent(self._currency())

    def _money(self, text: str | None) -> int:
        return to_minor(text.strip(), self._exponent()) if text and text.strip() else 0

    def _row_totals(self) -> list[int]:
        totals: list[int] = []
        for row in self.rows:
            price = self._money(row.list_price.value)
            discount = self._money(row.discount.value)
            totals.append(line_total(price, discount))
        return totals

    def _parse_numbers(self) -> tuple[int, int, list[int]] | None:
        try:
            for row in self.rows:
                parse_decimal(row.qty.value or "1")
            return (
                self._money(self.amount.value),
                self._money(self.adjustment.value),
                self._row_totals(),
            )
        except BlokkolError:
            return None

    def _on_change(self, e: object = None) -> None:
        self._update_indicator()

    def _on_direction(self) -> None:
        self.to_account.visible = self.direction.value == "transfer"
        self._host.update()

    def _update_indicator(self) -> None:
        parsed = self._parse_numbers()
        if parsed is None:
            self.indicator_state = "invalid"
            text, icon, color = S.RECONCILE_INVALID, ft.Icons.WARNING_AMBER, ft.Colors.AMBER_700
        else:
            amount, adjustment, totals = parsed
            state = reconcile_state(amount, adjustment, totals)
            self.indicator_state = state
            difference = reconcile_difference(amount, adjustment, totals)
            money = self._fmt.money(abs(difference), self._currency())
            text, icon, color = {
                "no_items": (S.RECONCILE_NONE, ft.Icons.INFO, ft.Colors.OUTLINE),
                "balanced": (S.RECONCILE_OK, ft.Icons.CHECK_CIRCLE, ft.Colors.GREEN_700),
                "under": (
                    S.RECONCILE_UNDER.format(amount=money),
                    ft.Icons.WARNING_AMBER,
                    ft.Colors.AMBER_700,
                ),
                "over": (S.RECONCILE_OVER.format(amount=money), ft.Icons.ERROR, ft.Colors.RED_700),
            }[state]
        self.indicator_text.value = text
        self.indicator_text.color = color
        self.indicator_icon.icon = icon
        self.indicator_icon.color = color
        self.indicator.border = ft.Border.all(1, color)
        self.allocate_button.visible = self.indicator_state == "under"
        self._host.update()

    # -------------------------------------------------------------------- save

    def _drafts(self) -> list[ItemDraft]:
        drafts: list[ItemDraft] = []
        for row in self.rows:
            name = (row.name.value or "").strip()
            if not name:
                raise ValidationError("every item needs a name (or remove the empty row)")
            unit = row.unit.value if row.unit.value and row.unit.value != NO_UNIT else None
            carried = row.carried
            drafts.append(
                ItemDraft(
                    NewItem(
                        name=name,
                        list_price_minor=self._money(row.list_price.value),
                        quantity_milli=quantity_to_milli(row.qty.value or "1"),
                        unit=unit,
                        discount_minor=self._money(row.discount.value),
                        product_id=carried.get("product_id"),  # type: ignore[arg-type]
                        category_id=carried.get("category_id"),  # type: ignore[arg-type]
                        item_type=carried.get("item_type"),  # type: ignore[arg-type]
                        note=carried.get("note"),  # type: ignore[arg-type]
                        tag_ids=carried.get("tag_ids", ()),  # type: ignore[arg-type]
                    ),
                    row.item_id,
                )
            )
        return drafts

    def save(self, e: object = None) -> None:
        try:
            self._save()
        except BlokkolError as exc:
            self._host.toast(str(exc), error=True)

    def _save(self) -> None:
        cat = self._svc.catalog
        direction: Direction = self.direction.value or "out"  # type: ignore[assignment]
        amount = self._money(self.amount.value)
        if not (self.amount.value or "").strip():
            raise ValidationError("enter an amount")
        fields = {
            "account_id": self.account.value or "",
            "direction": direction,
            "amount_minor": amount,
            "adjustment_minor": self._money(self.adjustment.value),
            "method": (self.method.value or "").strip() or None,
            "note": (self.note.value or "").strip() or None,
            "vendor_id": cat.upsert_vendor(self.vendor.value).id
            if (self.vendor.value or "").strip()
            else None,
            "category_id": cat.upsert_category(self.category.value).id
            if (self.category.value or "").strip()
            else None,
            "group_id": cat.upsert_group(self.group.value).id
            if (self.group.value or "").strip()
            else None,
            "transfer_account_id": self.to_account.value if direction == "transfer" else None,
            "tag_ids": tuple(
                cat.upsert_tag(t).id for t in (self.tags.value or "").split(",") if t.strip()
            ),
        }
        when = parse_when((self.when.value or "").strip() or None)
        drafts = self._drafts()
        if self.txn_id is None:
            created = self._svc.transactions.add_transaction(
                NewTransaction(occurred_at=when, **fields),  # type: ignore[arg-type]
                [d.item for d in drafts],
                require_exact=False,
            )
            self.txn_id = created.id
        else:
            patch = TransactionPatch(occurred_at=when, **fields)  # type: ignore[arg-type]
            self._svc.transactions.save_items(self.txn_id, drafts, patch)
        self._host.toast(S.SAVED)
        self._host.navigate("transactions")

    def ask_delete(self, e: object = None) -> None:
        self._host.confirm(S.CONFIRM_DELETE_TITLE, S.CONFIRM_DELETE_BODY, self._delete)

    def _delete(self) -> None:
        if self.txn_id:
            try:
                self._svc.transactions.delete_transaction(self.txn_id)
            except BlokkolError as exc:
                self._host.toast(str(exc), error=True)
                return
            self._host.toast(S.DELETED)
            self._host.navigate("transactions")
