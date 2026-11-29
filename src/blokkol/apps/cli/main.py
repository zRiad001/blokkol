"""``blokkol`` command line. Thin wrappers over the services: no SQL, no business rules."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from blokkol.apps.common.config import Config
from blokkol.bootstrap import Services, open_services
from blokkol.core.domain.errors import BlokkolError, NotFoundError, ValidationError
from blokkol.core.domain.models import (
    ACCOUNT_KINDS,
    GROUP_BYS,
    UNSET,
    Direction,
    NewItem,
    NewTransaction,
    Period,
    ReconcileReport,
    Transaction,
    TransactionPatch,
    TxnFilter,
)
from blokkol.core.domain.money import format_minor, to_minor
from blokkol.core.domain.timeutil import local_datetime
from blokkol.core.domain.units import format_quantity, quantity_to_milli

# ------------------------------------------------------------------ helpers


def to_jsonable(obj: Any) -> Any:
    """Convert dataclasses, dates and Decimals into plain JSON types."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        data = {f.name: to_jsonable(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
        if isinstance(obj, ReconcileReport):
            data["is_reconciled"] = obj.is_reconciled
        return data
    if isinstance(obj, dict):
        return {k: to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return str(obj)
    return obj


def parse_when(text: str | None) -> datetime:
    """Parse ``--at``. Naive values are local time; the local UTC offset is recorded."""
    if not text:
        return datetime.now().astimezone()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).astimezone()
        except ValueError:
            continue
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise ValidationError(f"cannot read date/time {text!r}; use YYYY-MM-DD [HH:MM]") from None
    return moment if moment.tzinfo else moment.astimezone()


def parse_day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValidationError(f"cannot read date {text!r}; use YYYY-MM-DD") from None


def parse_month(text: str) -> Period:
    try:
        year, month = (int(part) for part in text.split("-"))
        return Period.month(year, month)
    except ValueError:
        raise ValidationError(f"cannot read month {text!r}; use YYYY-MM") from None


def table(rows: Sequence[Sequence[str]], headers: Sequence[str] | None = None) -> str:
    if not rows:
        return ""
    all_rows = ([list(headers)] if headers else []) + [list(r) for r in rows]
    widths = [max(len(r[i]) for r in all_rows) for i in range(len(all_rows[0]))]
    lines = [
        "  ".join(cell.ljust(w) for cell, w in zip(r, widths, strict=True)).rstrip()
        for r in all_rows
    ]
    if headers:
        lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)


@dataclass
class Context:
    services: Services
    as_json: bool
    _exponents: dict[str, int] | None = None

    def money(self, minor: int, currency: str) -> str:
        if self._exponents is None:
            self._exponents = {c.code: c.exponent for c in self.services.catalog.list_currencies()}
        return format_minor(minor, self._exponents[currency], currency)

    def to_minor(self, amount: str, currency: str) -> int:
        return to_minor(amount, self.services.catalog.exponent(currency))

    def out(self, data: Any, human: str) -> None:
        print(json.dumps(to_jsonable(data), indent=2) if self.as_json else human)

    def names(self) -> dict[str, str]:
        cat = self.services.catalog
        found: dict[str, str] = {}
        for rows in (
            cat.list_vendors(),
            cat.list_categories(),
            cat.list_groups(),
            cat.list_accounts(),
        ):
            found.update({r.id: r.name for r in rows})
        return found


def _describe(ctx: Context, txn: Transaction, names: dict[str, str]) -> list[str]:
    when = local_datetime(txn.occurred_at, txn.tz_offset_min)
    sign = {"in": "+", "out": "-", "transfer": "~"}[txn.direction]
    status = "" if txn.status == "posted" else f" [{txn.status}]"
    return [
        txn.id,
        when.strftime("%Y-%m-%d %H:%M"),
        f"{sign}{ctx.money(txn.amount_minor, txn.currency)}",
        names.get(txn.vendor_id or "", "") or names.get(txn.transfer_account_id or "", ""),
        names.get(txn.category_id or "", ""),
        (txn.note or "") + status,
    ]


# ----------------------------------------------------------------- commands


def cmd_init(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    ctx.out({"db": str(config.db_path)}, f"Database ready at {config.db_path}")
    return 0


def cmd_account_add(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    account = ctx.services.catalog.add_account(args.name, args.kind, args.currency)
    ctx.out(account, f"added account {account.name} ({account.currency}) {account.id}")
    return 0


def cmd_account_list(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    accounts = ctx.services.catalog.list_accounts()
    rows = [[a.id, a.name, a.kind, a.currency] for a in accounts]
    ctx.out(accounts, table(rows, ["id", "name", "kind", "currency"]) or "no accounts yet")
    return 0


def cmd_add(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    svc = ctx.services
    account = svc.catalog.find_account(args.account)
    currency = (args.currency or account.currency).upper()
    options: list[tuple[Direction, str | None]] = [
        ("out", args.out),
        ("in", args.in_),
        ("transfer", args.transfer),
    ]
    chosen = [(d, v) for d, v in options if v]
    if len(chosen) != 1:
        raise ValidationError("give exactly one of --out, --in or --transfer")
    direction, amount = chosen[0]
    destination = svc.catalog.find_account(args.to).id if args.to else None
    if (direction == "transfer") != (destination is not None):
        raise ValidationError("--to ACCOUNT is required for --transfer and only valid with it")
    new = NewTransaction(
        account_id=account.id,
        direction=direction,
        amount_minor=ctx.to_minor(amount, currency),
        occurred_at=parse_when(args.at),
        currency=currency,
        adjustment_minor=ctx.to_minor(args.adjustment, currency) if args.adjustment else 0,
        method=args.method,
        vendor_id=svc.catalog.upsert_vendor(args.vendor).id if args.vendor else None,
        category_id=svc.catalog.upsert_category(args.category).id if args.category else None,
        group_id=svc.catalog.upsert_group(args.group).id if args.group else None,
        transfer_account_id=destination,
        note=args.note,
        tag_ids=tuple(svc.catalog.upsert_tag(t).id for t in args.tag or ()),
    )
    txn = svc.transactions.add_transaction(new)
    ctx.out(txn, f"added {txn.id}  {direction} {ctx.money(txn.amount_minor, txn.currency)}")
    return 0


def cmd_item_add(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    svc = ctx.services
    txn = svc.transactions.get(args.txn_id).transaction
    product_id = None
    if args.product:
        try:
            product_id = svc.catalog.find_product(args.product).id
        except NotFoundError:
            base = next(
                (u.base_unit for u in svc.catalog.list_units() if u.code == args.unit), "piece"
            )
            product_id = svc.catalog.upsert_product(args.product, base).id
    new = NewItem(
        name=args.name,
        list_price_minor=ctx.to_minor(args.list, txn.currency),
        quantity_milli=quantity_to_milli(args.qty),
        unit=args.unit,
        discount_minor=ctx.to_minor(args.discount, txn.currency) if args.discount else 0,
        product_id=product_id,
        category_id=svc.catalog.upsert_category(args.category).id if args.category else None,
        item_type=args.type,
        note=args.note,
    )
    item = svc.transactions.add_item(args.txn_id, new)
    ctx.out(
        item,
        f"added item {item.id}  {item.name}  {ctx.money(item.line_total_minor, txn.currency)}",
    )
    return 0


def _reconcile_line(ctx: Context, report: ReconcileReport) -> str:
    if report.item_count == 0:
        return "no items (a transaction without items is valid)"
    verdict = "reconciled" if report.is_reconciled else "NOT reconciled"
    return (
        f"items {ctx.money(report.items_total_minor, report.currency)} + adjustment "
        f"{ctx.money(report.adjustment_minor, report.currency)} vs amount "
        f"{ctx.money(report.amount_minor, report.currency)}: difference "
        f"{ctx.money(report.difference_minor, report.currency)} ({verdict})"
    )


def cmd_show(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    svc = ctx.services
    full = svc.transactions.get(args.txn_id)
    txn = full.transaction
    report = svc.transactions.reconcile_report(txn.id)
    names = ctx.names()
    lines = [
        "  ".join(_describe(ctx, txn, names)[:3]),
        f"account: {names.get(txn.account_id, txn.account_id)}"
        + (
            f" -> {names.get(txn.transfer_account_id or '', '')}" if txn.transfer_account_id else ""
        ),
        f"vendor: {names.get(txn.vendor_id or '', '-')}"
        f"   category: {names.get(txn.category_id or '', '-')}"
        f"   group: {names.get(txn.group_id or '', '-')}   method: {txn.method or '-'}",
    ]
    if txn.note:
        lines.append(f"note: {txn.note}")
    if full.items:
        rows = [
            [
                str(i.position + 1),
                i.name,
                f"{format_quantity(i.quantity_milli)} {i.unit or ''}".strip(),
                ctx.money(i.list_price_minor, txn.currency),
                ctx.money(i.discount_minor, txn.currency),
                ctx.money(i.line_total_minor, txn.currency),
            ]
            for i in full.items
        ]
        lines.append(table(rows, ["#", "item", "qty", "list", "discount", "paid"]))
    lines.append(_reconcile_line(ctx, report))
    ctx.out({"transaction": txn, "items": full.items, "reconcile": report}, "\n".join(lines))
    return 0


def _filter_from_args(svc: Services, args: argparse.Namespace) -> TxnFilter:
    date_from = parse_day(args.from_) if args.from_ else None
    date_to = parse_day(args.to) if args.to else None
    if args.month:
        period = parse_month(args.month)
        date_from, date_to = period.start, period.end
    cat = svc.catalog
    currency = cat.find_account(args.account).currency if args.account else "EUR"
    return TxnFilter(
        date_from=date_from,
        date_to=date_to,
        direction=args.direction,
        account_id=cat.find_account(args.account).id if args.account else None,
        vendor_id=cat.find_vendor(args.vendor).id if args.vendor else None,
        category_id=cat.find_category(args.category).id if args.category else None,
        group_id=cat.find_group(args.group).id if args.group else None,
        tag_id=cat.find_tag(args.tag).id if args.tag else None,
        min_amount_minor=to_minor(args.min, cat.exponent(currency)) if args.min else None,
        max_amount_minor=to_minor(args.max, cat.exponent(currency)) if args.max else None,
        text=args.text,
        status=args.status,
    )


def cmd_list(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    txns = ctx.services.transactions.search(_filter_from_args(ctx.services, args), args.limit)
    names = ctx.names()
    rows = [_describe(ctx, t, names) for t in txns]
    human = table(rows, ["id", "when", "amount", "vendor", "category", "note"]) or "no transactions"
    ctx.out(txns, human)
    return 0


def cmd_reconcile(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    tx = ctx.services.transactions
    if args.fix_unallocated:
        report = tx.reconcile_report(args.txn_id)
        if report.difference_minor > 0:
            tx.add_unallocated_item(args.txn_id)
    report = tx.reconcile_report(args.txn_id)
    ctx.out(report, _reconcile_line(ctx, report))
    return 0 if report.is_reconciled else 1


def cmd_recurring_add(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    svc = ctx.services
    account = svc.catalog.find_account(args.account)
    currency = account.currency
    if bool(args.in_) == bool(args.out):
        raise ValidationError("give exactly one of --out or --in")
    direction: Direction = "in" if args.in_ else "out"
    amount = args.in_ or args.out
    starts = parse_day(args.start) if args.start else date.today()
    template = NewTransaction(
        account_id=account.id,
        direction=direction,
        amount_minor=ctx.to_minor(amount, currency),
        occurred_at=parse_when(starts.isoformat()),
        method=args.method,
        vendor_id=svc.catalog.upsert_vendor(args.vendor).id if args.vendor else None,
        category_id=svc.catalog.upsert_category(args.category).id if args.category else None,
        group_id=svc.catalog.upsert_group(args.group).id if args.group else None,
        note=args.note,
    )
    recurrence = svc.recurrence.create_recurrence(
        template, args.rrule, starts, parse_day(args.until) if args.until else None, args.label
    )
    ctx.out(recurrence, f"added recurrence {recurrence.id}  {args.rrule}  from {starts}")
    return 0


def cmd_recurring_generate(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    created = ctx.services.recurrence.generate_scheduled(parse_day(args.until))
    names = ctx.names()
    rows = [_describe(ctx, t, names) for t in created]
    ctx.out(
        created,
        table(rows, ["id", "when", "amount", "vendor", "category", "note"])
        or "nothing new to generate",
    )
    return 0


def cmd_recurring_confirm(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    txn = ctx.services.transactions.get(args.txn_id).transaction
    patch = TransactionPatch(
        amount_minor=ctx.to_minor(args.amount, txn.currency) if args.amount else UNSET,
        occurred_at=parse_when(args.at) if args.at else UNSET,
    )
    confirmed = ctx.services.recurrence.confirm_scheduled(args.txn_id, patch)
    ctx.out(
        confirmed,
        f"confirmed {confirmed.id}  {ctx.money(confirmed.amount_minor, confirmed.currency)}",
    )
    return 0


def cmd_report_summary(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    if args.month:
        period = parse_month(args.month)
    else:
        period = Period(
            parse_day(args.from_) if args.from_ else date(1970, 1, 1),
            parse_day(args.to) if args.to else date.today(),
        )
    report = ctx.services.reports.summary(period, args.by, include_transfers=args.include_transfers)
    headers = ["", "currency", "income", "spending", "net", "txns"]
    if args.include_transfers:
        headers.insert(5, "transfers")

    def row(r: Any) -> list[str]:
        cells = [
            r.label,
            r.currency,
            ctx.money(r.income_minor, r.currency),
            ctx.money(r.spending_minor, r.currency),
            ctx.money(r.net_minor, r.currency),
            str(r.transaction_count),
        ]
        if args.include_transfers:
            cells.insert(5, ctx.money(r.transfer_minor, r.currency))
        return cells

    rows = [row(r) for r in report.rows] + [row(t) for t in report.totals]
    ctx.out(
        report,
        f"{period.start} .. {period.end}  by {args.by}\n"
        + (table(rows, headers) if rows else "no data"),
    )
    return 0


def cmd_report_price(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    svc = ctx.services
    product = svc.catalog.find_product(args.product)
    since = parse_day(args.since) if args.since else date(1970, 1, 1)
    history = svc.reports.product_price_history(product.id, since)
    cheapest = svc.reports.cheapest_vendor_for(product.id, since)

    def per_unit(value: float, currency: str, base: str) -> str:
        return f"{ctx.money(round(value), currency)}/{base}"

    lines = [f"{product.name}: price paid per {product.base_unit}"]
    hist_rows = [
        [
            p.occurred_at[:10],
            p.vendor_name or "-",
            per_unit(p.paid_minor_per_base_unit, p.currency, p.base_unit),
            per_unit(p.list_minor_per_base_unit, p.currency, p.base_unit),
        ]
        for p in history
    ]
    lines.append(
        table(hist_rows, ["date", "vendor", "paid", "list"]) if hist_rows else "no priced purchases"
    )
    if cheapest:
        lines.append("")
        lines.append("cheapest vendor (latest price):")
        rows = [
            [
                v.vendor_name,
                per_unit(v.latest_paid_minor_per_base_unit, v.currency, v.base_unit),
                per_unit(v.lowest_paid_minor_per_base_unit, v.currency, v.base_unit),
                str(v.samples),
            ]
            for v in cheapest
        ]
        lines.append(table(rows, ["vendor", "latest", "lowest", "buys"]))
    ctx.out({"product": product, "history": history, "cheapest": cheapest}, "\n".join(lines))
    return 0


def cmd_import_csv(ctx: Context, args: argparse.Namespace, config: Config) -> int:
    result = ctx.services.import_csv(Path(args.file), Path(args.mapping))
    human = f"imported {result.imported}, skipped {result.skipped_duplicates} already present"
    if result.errors:
        human += "\n" + "\n".join(f"warning: {e}" for e in result.errors)
    ctx.out(result, human)
    return 1 if result.errors and not (result.imported or result.skipped_duplicates) else 0


# ------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", metavar="PATH", default=argparse.SUPPRESS, help="database file")
    common.add_argument(
        "--json", action="store_true", default=argparse.SUPPRESS, help="JSON output"
    )

    parser = argparse.ArgumentParser(
        prog="blokkol",
        description="Local-first personal finance tracker.",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(
        name: str, handler: Callable[..., int], help_: str, group: Any = None
    ) -> argparse.ArgumentParser:
        p = (group or sub).add_parser(name, help=help_, parents=[common])
        p.set_defaults(handler=handler)
        return p

    add("init", cmd_init, "create the database and apply migrations")

    account = sub.add_parser("account", help="manage accounts", parents=[common])
    account_sub = account.add_subparsers(dest="account_command", required=True, metavar="ACTION")
    p = add("add", cmd_account_add, "add an account", account_sub)
    p.add_argument("name")
    p.add_argument("--kind", choices=ACCOUNT_KINDS, default="bank")
    p.add_argument("--currency", default="EUR")
    add("list", cmd_account_list, "list accounts", account_sub)

    p = add("add", cmd_add, "add a transaction")
    p.add_argument("--account", required=True, help="account name or id")
    p.add_argument("--out", metavar="AMOUNT", help="money going out (major units, e.g. 23.40)")
    p.add_argument("--in", dest="in_", metavar="AMOUNT", help="money coming in")
    p.add_argument("--transfer", metavar="AMOUNT", help="move money to another account (see --to)")
    p.add_argument("--to", metavar="ACCOUNT", help="destination account of a transfer")
    p.add_argument("--currency", help="defaults to the account currency")
    p.add_argument(
        "--adjustment", metavar="AMOUNT", help="signed: checkout coupon -1.00, bag fee 0.10"
    )
    p.add_argument("--vendor")
    p.add_argument("--category")
    p.add_argument("--method", help="card, cash, transfer, direct_debit ...")
    p.add_argument(
        "--at", metavar="WHEN", help='local time, e.g. "2026-10-10 12:30" (default: now)'
    )
    p.add_argument("--group", help='"part of something": a trip, a renovation ...')
    p.add_argument("--tag", action="append", help="repeatable")
    p.add_argument("--note")

    item = sub.add_parser("item", help="manage items of a transaction", parents=[common])
    item_sub = item.add_subparsers(dest="item_command", required=True, metavar="ACTION")
    p = add("add", cmd_item_add, "add an item to a transaction", item_sub)
    p.add_argument("txn_id", metavar="TXN_ID")
    p.add_argument("--name", required=True)
    p.add_argument("--qty", default="1", help="quantity, e.g. 2 or 1.5 (default 1)")
    p.add_argument("--unit", help="g, kg, ml, l, piece, pack")
    p.add_argument("--list", required=True, metavar="AMOUNT", help="normal total price of the line")
    p.add_argument("--discount", metavar="AMOUNT", help="amount taken off the line")
    p.add_argument("--product", help="product name (created on first use)")
    p.add_argument("--category")
    p.add_argument("--type", help="free label: food, household ...")
    p.add_argument("--note")

    p = add("show", cmd_show, "show a transaction with its items")
    p.add_argument("txn_id", metavar="TXN_ID")

    p = add("list", cmd_list, "list transactions")
    p.add_argument("--from", dest="from_", metavar="DATE")
    p.add_argument("--to", metavar="DATE")
    p.add_argument("--month", metavar="YYYY-MM")
    p.add_argument("--account")
    p.add_argument("--vendor")
    p.add_argument("--category", help="includes sub-categories")
    p.add_argument("--group")
    p.add_argument("--tag")
    p.add_argument("--direction", choices=["in", "out", "transfer"])
    p.add_argument("--status", choices=["posted", "scheduled"])
    p.add_argument("--min", metavar="AMOUNT")
    p.add_argument("--max", metavar="AMOUNT")
    p.add_argument("--text", help="search notes and item names")
    p.add_argument("--limit", type=int, default=50)

    p = add("reconcile", cmd_reconcile, "check that items add up to the amount")
    p.add_argument("txn_id", metavar="TXN_ID")
    p.add_argument(
        "--fix-unallocated", action="store_true", help='add an "Other / unallocated" item'
    )

    recurring = sub.add_parser("recurring", help="recurring transactions", parents=[common])
    rec_sub = recurring.add_subparsers(dest="recurring_command", required=True, metavar="ACTION")
    p = add("add", cmd_recurring_add, "add a recurring transaction", rec_sub)
    p.add_argument("--rrule", required=True, help='RFC 5545, e.g. "FREQ=MONTHLY;BYMONTHDAY=1"')
    p.add_argument("--account", required=True)
    p.add_argument("--out", metavar="AMOUNT")
    p.add_argument("--in", dest="in_", metavar="AMOUNT")
    p.add_argument("--start", metavar="DATE", help="first occurrence on/after (default today)")
    p.add_argument("--until", metavar="DATE", help="last date of the schedule")
    p.add_argument("--label")
    p.add_argument("--vendor")
    p.add_argument("--category")
    p.add_argument("--group")
    p.add_argument("--method")
    p.add_argument("--note")
    p = add(
        "generate", cmd_recurring_generate, "create scheduled transactions up to a date", rec_sub
    )
    p.add_argument("--until", required=True, metavar="DATE")
    p = add("confirm", cmd_recurring_confirm, "post a scheduled transaction", rec_sub)
    p.add_argument("txn_id", metavar="TXN_ID")
    p.add_argument("--amount", metavar="AMOUNT")
    p.add_argument("--at", metavar="WHEN")

    report = sub.add_parser("report", help="reports", parents=[common])
    report_sub = report.add_subparsers(dest="report_command", required=True, metavar="REPORT")
    p = add("summary", cmd_report_summary, "income and spending summary", report_sub)
    p.add_argument("--by", choices=GROUP_BYS, default="category")
    p.add_argument("--month", metavar="YYYY-MM")
    p.add_argument("--from", dest="from_", metavar="DATE")
    p.add_argument("--to", metavar="DATE")
    p.add_argument("--include-transfers", action="store_true")
    p = add("price", cmd_report_price, "price per kg/l history and cheapest vendor", report_sub)
    p.add_argument("product", metavar="PRODUCT")
    p.add_argument("--since", metavar="DATE")

    imp = sub.add_parser("import", help="import data", parents=[common])
    imp_sub = imp.add_subparsers(dest="import_command", required=True, metavar="FORMAT")
    p = add("csv", cmd_import_csv, "import a CSV file using a mapping file", imp_sub)
    p.add_argument("file")
    p.add_argument("--mapping", required=True, metavar="mapping.toml")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = Config.from_db_arg(getattr(args, "db", None))
    as_json = bool(getattr(args, "json", False))
    try:
        with open_services(config.db_path) as services:
            return int(args.handler(Context(services, as_json), args, config))
    except BlokkolError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def run() -> None:
    """Console-script entry point."""
    sys.exit(main())


if __name__ == "__main__":
    run()
