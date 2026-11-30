from dataclasses import replace

import pytest
from app.core import Payment, parse_payments_csv, reconcile
from app.demo import TENANTS, PAYMENTS, PROPERTIES

def test_demo_totals():
    result = reconcile(TENANTS, PAYMENTS, PROPERTIES, "2026-11-30")
    assert result["summary"] == {"expected": 402000, "collected": 297000, "unapplied_amount": 0, "unresolved_amount": 0, "overdue_count": 2}
    assert sum(s["net"] for s in result["statements"]) == 282150
    assert sorted(x["balance"] for x in result["delinquents"]) == [30000, 75000]

def test_unknown_name_not_assigned():
    result = reconcile(TENANTS, PAYMENTS + [Payment("extra", "2026-11-29", "不明", 1000)], PROPERTIES, "2026-11-30")
    assert len(result["unresolved"]) == 1
    assert result["summary"]["collected"] == 297000

def test_duplicate_transaction_rejected():
    with pytest.raises(ValueError, match="Duplicate"):
        reconcile(TENANTS, PAYMENTS + [PAYMENTS[0]], PROPERTIES, "2026-11-30")

def test_csv_cp932():
    body = "id,date,payer,amount\nx01,2026-11-29,ヤマダタロウ,85000\n".encode("cp932")
    result = parse_payments_csv(body)
    assert result[0].amount == 85000

def test_csv_duplicate_rejected():
    body = b"id,date,payer,amount\na,2026-11-29,test,100\na,2026-11-29,test,100\n"
    with pytest.raises(ValueError):
        parse_payments_csv(body)


def test_month_boundaries_cutoff_and_unapplied_money():
    tenant = TENANTS[0]
    payer = tenant.aliases[0]
    payments = [
        Payment("previous", "2026-10-31", payer, 800),
        Payment("first", "2026-11-01", payer, 85_000),
        Payment("cutoff", "2026-11-29", payer, 3_000),
        Payment("future", "2026-11-30", payer, 700),
    ]
    result = reconcile([tenant], payments, PROPERTIES, "2026-11-29")

    row = result["ledger"][0]
    assert (row["paid"], row["balance"], row["status"]) == (85_000, 0, "overpaid")
    assert row["payment_ids"] == ["first", "cutoff"]
    assert {p["id"]: p["reason"] for p in result["unresolved"]} == {
        "previous": "out_of_period", "future": "future",
    }
    summary = result["summary"]
    assert summary["unapplied_amount"] == row["unapplied"] == 3_000
    assert sum(p.amount for p in payments) == (
        summary["collected"] + summary["unapplied_amount"] + summary["unresolved_amount"]
    )
    statement = result["statements"][0]
    assert (statement["collected"], statement["fee"], statement["net"]) == (85_000, 4_250, 80_750)


def test_shared_alias_remains_ambiguous_on_due_date():
    first, second = TENANTS[:2]
    second = replace(second, aliases=first.aliases)
    payment = Payment("shared", first.due_date, first.aliases[0], first.expected)
    result = reconcile([first, second], [payment], PROPERTIES, first.due_date)

    assert result["unresolved"][0]["reason"] == "ambiguous"
    assert [row["status"] for row in result["ledger"]] == ["pending", "pending"]
    assert result["summary"]["collected"] == 0
