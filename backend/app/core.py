"""Deterministic rent reconciliation engine. Amounts are integer JPY."""
from __future__ import annotations
import csv
import io
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from unicodedata import normalize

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

def normalize_name(value: str, *, width=False) -> str:
    if width:
        value = normalize("NFKC", value)
    return re.sub(r"[\s　・･._-]", "", value).casefold()

CSV_COLUMNS = ("id", "date", "payer", "amount")


BANK_HEADERS = (
    ("id", "取引ID", "取引番号", "明細番号", "受付番号"),
    ("date", "入金日", "取引日", "振込日", "日付"),
    ("payer", "振込名義", "振込依頼人", "振込人名", "振込人", "入金者名", "名義"),
    ("amount", "金額", "入金額", "振込金額", "お預り金額", "お預かり金額"),
)


def parse_payments_csv(content: bytes, headers: tuple[str, ...] | None = CSV_COLUMNS) -> list[Payment]:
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
    if headers is None:
        detected = [tuple(field for field in (rows.fieldnames or []) if field.strip() in aliases)
                    for aliases in BANK_HEADERS]
        if any(len(matches) != 1 for matches in detected):
            raise ValueError("CSV columns required: id,date,payer,amount（日本語列名が曖昧な場合は手動で指定してください）")
        headers = tuple(matches[0] for matches in detected)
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
            date_value = date.fromisoformat(re.sub(r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})$",
                                                lambda match: f"{match[1]}-{int(match[2]):02}-{int(match[3]):02}",
                                                date_value)).isoformat()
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

def reconcile(tenants: list[Tenant], payments: list[Payment], properties: list[Property], as_of: str, *, decisions=None, aliases=None, width=False, review_repeats=False) -> dict:
    cutoff = date.fromisoformat(as_of)
    due_dates = {t.id: date.fromisoformat(t.due_date) for t in tenants}
    names = defaultdict(set)
    for t in tenants:
        for name in (t.name, *t.aliases):
            names[normalize_name(name, width=width)].add(t.id)
    decisions = decisions or {}
    aliases = aliases or {}
    matched = defaultdict(list)
    unresolved = []
    excluded_amount = 0
    seen = set()
    signatures = set()
    for p in payments:
        if p.id in seen:
            raise ValueError("Duplicate payment ID")
        seen.add(p.id)
        payer = normalize_name(p.payer, width=width)
        signature = (p.date, payer, p.amount)
        repeated = signature in signatures
        signatures.add(signature)
        decision = decisions.get(p.id)
        candidates = names.get(payer, set()) | (aliases.get(p.id, set()) & due_dates.keys())
        if decision:
            if decision["disposition"] == "excluded":
                excluded_amount += p.amount
                continue
            if decision["disposition"] == "matched":
                candidates = {decision["unit_id"]}
        received_on = date.fromisoformat(p.date)
        if received_on > cutoff:
            reason = "future"
        elif decision and decision["disposition"] in {"held", "pending"}:
            reason = decision["disposition"]
        elif review_repeats and repeated and not decision:
            reason = "possible_duplicate"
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
    return {"as_of": as_of, "ledger": ledger, "excluded_amount": excluded_amount,
            "delinquents": [row for row in ledger if row["status"] == "overdue"],
            "unresolved": unresolved, "statements": statements,
            "summary": {"expected": sum(t.expected for t in tenants),
                        "collected": sum(row["paid"] for row in ledger),
                        "unapplied_amount": sum(row["unapplied"] for row in ledger),
                        "unresolved_amount": sum(p["amount"] for p in unresolved),
                        "overdue_count": sum(row["status"] == "overdue" for row in ledger)}}
