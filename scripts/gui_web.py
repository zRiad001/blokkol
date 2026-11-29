"""Serve the GUI in a browser over a demo database (for development and screenshots).

Usage:  python scripts/gui_web.py [DB_PATH] [--port 8550]
The database is seeded with sample data the first time it is created.
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import UTC, date, datetime
from pathlib import Path

import flet as ft

from blokkol.apps.common.config import Config
from blokkol.apps.gui.main import make_main
from blokkol.bootstrap import open_services
from blokkol.core.domain.models import NewItem, NewTransaction


def seed(db: Path) -> None:
    today = date.today()

    def when(day: int, month_offset: int = 0) -> datetime:
        month = today.month - month_offset
        year = today.year + (month - 1) // 12
        return datetime(year, (month - 1) % 12 + 1, day, 12, 30, tzinfo=UTC)

    with open_services(db) as svc:
        main = svc.catalog.add_account("Main account", "bank", "EUR")
        svc.catalog.add_account("Cash", "cash", "EUR")
        lidl = svc.catalog.upsert_vendor("Lidl", "supermarket")
        aldi = svc.catalog.upsert_vendor("Aldi", "supermarket")
        employer = svc.catalog.upsert_vendor("Employer Ltd")
        groceries = svc.catalog.upsert_category("Groceries")
        household = svc.catalog.upsert_category("Household")
        salary = svc.catalog.upsert_category("Salary")
        milk = svc.catalog.upsert_product("Milk", "l")
        flour = svc.catalog.upsert_product("Flour", "kg")

        def receipt(
            vendor_id: str, day: int, month_offset: int, items: list[NewItem], coupon: int = 0
        ) -> None:
            total = sum(i.list_price_minor - i.discount_minor for i in items) + coupon
            svc.transactions.add_transaction(
                NewTransaction(
                    main.id, "out", total, when(day, month_offset), vendor_id=vendor_id,
                    category_id=groceries.id, method="card", adjustment_minor=coupon,
                ),
                items,
            )  # fmt: skip

        receipt(
            lidl.id, 3, 0,
            [
                NewItem("Milk 1L", 240, 2000, "l", 40, product_id=milk.id),
                NewItem("Flour", 300, 1_500_000, "g", product_id=flour.id),
                NewItem("Sponges", 450, category_id=household.id),
                NewItem("Bread", 250),
            ],
            coupon=-100,
        )  # fmt: skip
        receipt(aldi.id, 8, 0, [NewItem("Flour", 380, 2000, "kg", product_id=flour.id), NewItem("Milk 1L", 190, 2000, "l", product_id=milk.id)])  # fmt: skip
        receipt(lidl.id, 14, 1, [NewItem("Flour", 180, 1000, "kg", product_id=flour.id)])
        svc.transactions.add_transaction(
            NewTransaction(main.id, "in", 250000, when(1, 0), vendor_id=employer.id, category_id=salary.id, note="Salary")
        )  # fmt: skip


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8550
    db = Path(args[0]) if args else Path(tempfile.gettempdir()) / "blokkol-demo.db"
    if not db.exists():
        seed(db)
    os.environ.setdefault("FLET_FORCE_WEB_SERVER", "true")  # serve only, do not open a browser
    ft.run(make_main(Config(db_path=db)), view=ft.AppView.WEB_BROWSER, port=port)


if __name__ == "__main__":
    main()
