import pytest
from app.core import Payment, parse_payments_csv, reconcile
from app.demo import TENANTS, PAYMENTS, PROPERTIES

def test_demo_totals():
    result = reconcile(TENANTS, PAYMENTS, PROPERTIES, "2026-11-30")
    assert result["summary"] == {"expected": 402000, "collected": 297000, "unresolved_amount": 0, "overdue_count": 2}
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
