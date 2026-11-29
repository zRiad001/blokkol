"""M3: scripted end-to-end CLI tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from blokkol.apps.cli.main import main, parse_when, table, to_jsonable
from blokkol.core.domain.errors import ValidationError


class Cli:
    def __init__(self, db: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.db = db
        self.capsys = capsys

    def run(self, *argv: str, expect: int = 0) -> str:
        code = main([*argv, "--db", str(self.db)])
        captured = self.capsys.readouterr()
        assert code == expect, f"exit {code}\nstdout: {captured.out}\nstderr: {captured.err}"
        return captured.out

    def json(self, *argv: str, expect: int = 0) -> dict:  # type: ignore[type-arg]
        return json.loads(self.run(*argv, "--json", expect=expect))  # type: ignore[no-any-return]

    def fail(self, *argv: str) -> str:
        main([*argv, "--db", str(self.db)])
        return self.capsys.readouterr().err


@pytest.fixture
def cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Cli:
    return Cli(tmp_path / "cli.db", capsys)


def test_init_creates_the_database(cli: Cli) -> None:
    assert "Database ready" in cli.run("init")
    assert cli.db.exists()
    assert cli.run("init")  # running it again is harmless


def test_grocery_receipt_reconciles_to_zero(cli: Cli) -> None:
    """Acceptance (M3): 5 items, one discounted, one checkout coupon, difference 0."""
    cli.run("init")
    cli.run("account", "add", "Main", "--kind", "bank", "--currency", "EUR")
    # items: 1.00 (1.20 less 0.20) + 2.50 + 3.00 + 4.30 + 6.00 = 16.80; coupon -1.00 => 15.80
    added = cli.json(
        "add", "--account", "Main", "--out", "15.80", "--adjustment", "-1.00",
        "--vendor", "Lidl", "--category", "Groceries", "--method", "card",
        "--at", "2026-10-10 12:30", "--tag", "weekly", "--tag", "food",
    )  # fmt: skip
    txn_id = added["id"]
    assert added["amount_minor"] == 1580
    assert added["adjustment_minor"] == -100
    assert len(added["tag_ids"]) == 2

    cli.run("item", "add", txn_id, "--name", "Milk 1L", "--qty", "2", "--unit", "l",
            "--list", "1.20", "--discount", "0.20", "--product", "Milk")  # fmt: skip
    cli.run("item", "add", txn_id, "--name", "Bread", "--list", "2.50")
    cli.run("item", "add", txn_id, "--name", "Apples", "--qty", "1.5", "--unit", "kg",
            "--list", "3.00", "--category", "Fruit")  # fmt: skip
    cli.run("item", "add", txn_id, "--name", "Cheese", "--list", "4.30", "--type", "food")
    cli.run("item", "add", txn_id, "--name", "Coffee", "--list", "6.00")

    # mid-way it would have been under-allocated; now it must be exact
    report = cli.json("reconcile", txn_id)
    assert report["difference_minor"] == 0
    assert report["item_count"] == 5
    assert report["items_total_minor"] == 1680
    assert report["is_reconciled"] is True

    text = cli.run("reconcile", txn_id)
    assert "reconciled" in text and "NOT" not in text
    assert "difference 0.00 EUR" in text

    shown = cli.run("show", txn_id)
    assert "Milk 1L" in shown and "Coffee" in shown
    assert "0.20 EUR" in shown  # the discount column
    assert "2026-10-10 12:30" in shown

    listing = cli.run("list")
    assert txn_id in listing and "Lidl" in listing and "-15.80 EUR" in listing


def test_reconcile_reports_a_gap_and_fix_unallocated_closes_it(cli: Cli) -> None:
    cli.run("account", "add", "Main")
    txn_id = cli.json("add", "--account", "Main", "--out", "10.00")["id"]
    cli.run("item", "add", txn_id, "--name", "Part", "--list", "4.00")
    gap = cli.json("reconcile", txn_id, expect=1)
    assert gap["difference_minor"] == 600
    assert gap["is_reconciled"] is False
    fixed = cli.json("reconcile", txn_id, "--fix-unallocated")
    assert fixed["difference_minor"] == 0
    assert "Other / unallocated" in cli.run("show", txn_id)


def test_transaction_without_items_is_fine(cli: Cli) -> None:
    cli.run("account", "add", "Main")
    txn_id = cli.json("add", "--account", "Main", "--in", "1200", "--vendor", "Employer")["id"]
    assert "no items" in cli.run("reconcile", txn_id)


def test_transfer_between_accounts(cli: Cli) -> None:
    cli.run("account", "add", "Main")
    cli.run("account", "add", "Cash", "--kind", "cash")
    txn = cli.json("add", "--account", "Main", "--transfer", "50", "--to", "Cash")
    assert txn["direction"] == "transfer"
    assert "Cash" in cli.run("show", txn["id"])
    assert "must go to a different account" in cli.fail(
        "add", "--account", "Main", "--transfer", "5", "--to", "Main"
    )
    assert "--to ACCOUNT" in cli.fail("add", "--account", "Main", "--transfer", "5")


def test_jpy_amounts_use_zero_exponent(cli: Cli) -> None:
    cli.run("account", "add", "Yen", "--currency", "JPY")
    txn = cli.json("add", "--account", "Yen", "--out", "1500")
    assert txn["amount_minor"] == 1500
    assert "-1500 JPY" in cli.run("list")


def test_list_filters(cli: Cli) -> None:
    cli.run("account", "add", "Main")
    cli.run("add", "--account", "Main", "--out", "10", "--vendor", "Lidl", "--at", "2026-10-02")
    cli.run("add", "--account", "Main", "--out", "20", "--vendor", "Aldi", "--at", "2026-11-03")
    cli.run("add", "--account", "Main", "--in", "99", "--note", "gift", "--at", "2026-11-04")
    assert len(cli.json("list", "--month", "2026-10")) == 1  # type: ignore[arg-type]
    assert len(cli.json("list", "--vendor", "aldi")) == 1  # type: ignore[arg-type]
    assert len(cli.json("list", "--direction", "in")) == 1  # type: ignore[arg-type]
    assert len(cli.json("list", "--min", "15")) == 2  # type: ignore[arg-type]
    assert len(cli.json("list", "--from", "2026-11-01", "--to", "2026-11-03")) == 1  # type: ignore[arg-type]
    assert len(cli.json("list", "--text", "gift")) == 1  # type: ignore[arg-type]
    assert len(cli.json("list", "--limit", "2")) == 2  # type: ignore[arg-type]
    assert "no transactions" in cli.run("list", "--vendor", "Lidl", "--month", "2026-11")


def test_filtering_does_not_create_vendors(cli: Cli) -> None:
    cli.run("account", "add", "Main")
    assert "not found" in cli.fail("list", "--vendor", "Nobody")


def test_errors_exit_nonzero_with_a_clear_message(cli: Cli) -> None:
    cli.run("account", "add", "Main")
    assert "account not found" in cli.fail("add", "--account", "Nope", "--out", "1")
    assert "exactly one of" in cli.fail("add", "--account", "Main")
    assert "not a valid number" in cli.fail("add", "--account", "Main", "--out", "abc")
    assert "transaction not found" in cli.fail("show", "01NOSUCHTRANSACTION00000000")


def test_json_flag_works_before_or_after_the_subcommand(
    cli: Cli, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.run("account", "add", "Main")
    assert main(["--json", "--db", str(cli.db), "account", "list"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["name"] == "Main"
    assert cli.json("account", "list")[0]["name"] == "Main"  # type: ignore[index]


def test_helpers() -> None:
    assert parse_when("2026-10-10 12:30").strftime("%H:%M") == "12:30"
    assert parse_when("2026-10-10T08:00:00+02:00").utcoffset().total_seconds() == 7200  # type: ignore[union-attr]
    with pytest.raises(ValidationError):
        parse_when("next tuesday")
    assert table([["a", "bb"]], ["x", "y"]).splitlines()[1].startswith("-")
    assert to_jsonable({"a": (1, 2)}) == {"a": [1, 2]}


# --- M4 commands ---------------------------------------------------------------

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_recurring_add_generate_confirm(cli: Cli) -> None:
    cli.run("account", "add", "Main")
    cli.run(
        "recurring", "add", "--rrule", "FREQ=MONTHLY;BYMONTHDAY=1", "--account", "Main",
        "--out", "650", "--label", "Rent", "--vendor", "Landlord", "--start", "2026-10-01",
    )  # fmt: skip
    first = cli.json("recurring", "generate", "--until", "2026-12-31")
    assert [t["occurred_at"][:10] for t in first] == ["2026-11-01", "2026-12-01"]  # type: ignore[index]
    assert "nothing new" in cli.run("recurring", "generate", "--until", "2026-12-31")  # idempotent
    scheduled = cli.json("list", "--status", "scheduled")
    assert len(scheduled) == 3  # type: ignore[arg-type]
    txn_id = scheduled[-1]["id"]  # type: ignore[index]
    done = cli.json("recurring", "confirm", txn_id, "--amount", "655")
    assert (done["status"], done["amount_minor"]) == ("posted", 65500)


def test_recurring_add_needs_exactly_one_direction_and_a_valid_rule(cli: Cli) -> None:
    cli.run("account", "add", "Main")
    assert "exactly one of --out or --in" in cli.fail(
        "recurring", "add", "--rrule", "FREQ=DAILY", "--account", "Main"
    )
    assert "invalid rrule" in cli.fail(
        "recurring", "add", "--rrule", "nonsense", "--account", "Main", "--out", "1"
    )


def test_report_summary_and_price(cli: Cli) -> None:
    cli.run("account", "add", "Main")
    for vendor, day, qty, unit, price in (("Lidl", "2026-10-02", "1500", "g", "3.00"),
                                          ("Aldi", "2026-10-05", "2", "kg", "3.80")):  # fmt: skip
        txn = cli.json("add", "--account", "Main", "--out", price, "--vendor", vendor,
                       "--category", "Groceries", "--at", day)  # fmt: skip
        cli.run("item", "add", txn["id"], "--name", "Flour", "--qty", qty, "--unit", unit,
                "--list", price, "--product", "Flour")  # fmt: skip

    summary = cli.run("report", "summary", "--by", "category", "--month", "2026-10")
    assert "Groceries" in summary and "6.80 EUR" in summary
    data = cli.json("report", "summary", "--by", "vendor", "--month", "2026-10")
    assert {r["label"] for r in data["rows"]} == {"Lidl", "Aldi"}  # type: ignore[index]

    price = cli.run("report", "price", "Flour")
    assert "2.00 EUR/kg" in price  # 1500 g for 3.00
    assert "1.90 EUR/kg" in price  # 2 kg for 3.80
    assert "cheapest vendor" in price
    cheapest_block = price.split("cheapest vendor")[1]
    assert cheapest_block.index("Aldi") < cheapest_block.index("Lidl")  # Aldi is cheaper now


def test_import_csv_command_is_rerunnable(cli: Cli) -> None:
    cli.run("account", "add", "Checking")
    args = ("import", "csv", str(FIXTURES / "bank_statement.csv"), "--mapping",
            str(FIXTURES / "bank_mapping.toml"))  # fmt: skip
    first = cli.run(*args)
    assert "imported 6, skipped 0" in first and "warning: line 7" in first
    assert "imported 0, skipped 6" in cli.run(*args)
    assert len(cli.json("list", "--limit", "100")) == 6  # type: ignore[arg-type]


def test_legacy_console_encoding_never_crashes_the_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import sys

    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp437"))
    code = main(["account", "add", "Əsas hesab", "--db", str(tmp_path / "legacy.db")])
    sys.stdout.flush()
    assert code == 0
    assert b"sas hesab" in raw.getvalue()  # the name is printed, the unencodable letter becomes '?'
    assert main(["account", "list", "--json", "--db", str(tmp_path / "legacy.db")]) == 0
