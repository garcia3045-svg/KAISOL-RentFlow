"""Deterministic rent reconciliation engine. Amounts are integer JPY."""
from __future__ import annotations
import csv
import io
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

@dataclass(frozen=True)
class Tenant:
    id: str
    property_id: str
    property_name: str
    room: str
    name: str
    expected: int
    due_date: str
    aliases: tuple[str, ...] = ()
    phone: str = ""

@dataclass(frozen=True)
class Payment:
    id: str
    date: str
    payer: str
    amount: int

@dataclass(frozen=True)
class Property:
    id: str
    name: str
    owner: str
    fee_rate_basis_points: int

def normalize_name(value: str) -> str:
    return re.sub(r"[\s　・･._-]", "", value).casefold()

CSV_COLUMNS = ("id", "date", "payer", "amount")


def parse_payments_csv(content: bytes, headers: tuple[str, ...] = CSV_COLUMNS) -> list[Payment]:
    if len(content) > 2_000_000:
        raise ValueError("CSV exceeds 2 MB")
    decoded = None
    for encoding in ("utf-8-sig", "cp932"):
        try:
            decoded = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if decoded is None:
        raise ValueError("CSV encoding must be UTF-8 or CP932")
    rows = csv.DictReader(io.StringIO(decoded))
    if len(headers) != len(CSV_COLUMNS) or len(set(headers)) != len(CSV_COLUMNS):
        raise ValueError("取り込みに使う4つの列名はそれぞれ異なる必要があります。")
    if not rows.fieldnames or any(rows.fieldnames.count(header) != 1 for header in headers):
        raise ValueError(f"CSV columns required: {','.join(headers)}")
    id_column, date_column, payer_column, amount_column = headers
    payments = []
    ids = set()
    for row in rows:
        if len(payments) >= 10000:
            raise ValueError("Too many rows")
        try:
            pid = (row[id_column] or "").strip()
            payer = (row[payer_column] or "").strip()
            amount_text = (row[amount_column] or "").replace(",", "").strip()
            date_value = (row[date_column] or "").strip()
            date_value = date.fromisoformat(date_value).isoformat()
            if not pid or not payer or not re.fullmatch(r"[0-9]+", amount_text):
                raise ValueError("Missing or invalid payment field")
            amount = int(amount_text)
            if amount <= 0 or amount > 100_000_000:
                raise ValueError("Invalid payment amount")
            if pid in ids:
                raise ValueError("Duplicate payment ID in file")
            ids.add(pid)
            payments.append(Payment(pid, date_value, payer, amount))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Invalid payment row {len(payments)+2}: {exc}") from exc
    return payments

def reconcile(tenants: list[Tenant], payments: list[Payment], properties: list[Property], as_of: str) -> dict:
    cutoff = date.fromisoformat(as_of)
    due_dates = {t.id: date.fromisoformat(t.due_date) for t in tenants}
    names = defaultdict(set)
    for t in tenants:
        for name in (t.name, *t.aliases):
            names[normalize_name(name)].add(t.id)
    matched = defaultdict(list)
    unresolved = []
    seen = set()
    for p in payments:
        if p.id in seen:
            raise ValueError("Duplicate payment ID")
        seen.add(p.id)
        candidates = names.get(normalize_name(p.payer), set())
        received_on = date.fromisoformat(p.date)
        if received_on > cutoff:
            reason = "future"
        elif len(candidates) != 1:
            reason = "ambiguous" if candidates else "unknown"
        else:
            tenant_id = next(iter(candidates))
            due = due_dates[tenant_id]
            if (received_on.year, received_on.month) == (due.year, due.month):
                matched[tenant_id].append(p)
                continue
            reason = "out_of_period"
        unresolved.append({"id": p.id, "date": p.date, "payer": p.payer,
                           "amount": p.amount, "reason": reason})
    ledger = []
    for t in tenants:
        matched_amount = sum(p.amount for p in matched[t.id])
        paid = min(matched_amount, t.expected)
        unapplied = matched_amount - paid
        balance = t.expected - paid
        overdue = balance > 0 and due_dates[t.id] < cutoff
        status = ("overpaid" if unapplied > 0 else "paid" if balance == 0
                  else "overdue" if overdue else "pending")
        ledger.append({"id": t.id, "property_id": t.property_id,
                       "property_name": t.property_name, "room": t.room,
                       "name": t.name, "phone": t.phone, "due_date": t.due_date,
                       "expected": t.expected, "paid": paid, "balance": balance, "unapplied": unapplied,
                       "status": status, "payment_ids": [p.id for p in matched[t.id]]})
    statements = []
    for prop in properties:
        gross = sum(row["paid"] for row in ledger if row["property_id"] == prop.id)
        fee = gross * prop.fee_rate_basis_points // 10000
        statements.append({"property_id": prop.id, "property_name": prop.name,
                           "owner": prop.owner, "collected": gross,
                           "fee": fee, "net": gross-fee,
                           "fee_rate_basis_points": prop.fee_rate_basis_points})
    return {"as_of": as_of, "ledger": ledger,
            "delinquents": [row for row in ledger if row["status"] == "overdue"],
            "unresolved": unresolved, "statements": statements,
            "summary": {"expected": sum(t.expected for t in tenants),
                        "collected": sum(row["paid"] for row in ledger),
                        "unapplied_amount": sum(row["unapplied"] for row in ledger),
                        "unresolved_amount": sum(p["amount"] for p in unresolved),
                        "overdue_count": sum(row["status"] == "overdue" for row in ledger)}}
