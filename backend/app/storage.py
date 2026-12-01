"""Local SQLite ledger for fictional data."""
from calendar import monthrange
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import astuple
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import sqlite3

from . import collect, customer_success, demo_report, legal, master_import, owner_documents, review, sales, workflow
from .core import Payment, Property, Tenant, reconcile
from .demo import PAYMENTS, PROPERTIES, TENANTS

DEFAULT_PATH = Path(__file__).resolve().parents[1] / "instance" / "rentflow.sqlite3"
organization = ContextVar("organization", default="kaisol")
SCHEMA = """
CREATE TABLE IF NOT EXISTS owners (id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS properties (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, owner_id TEXT NOT NULL REFERENCES owners,
    fee_rate INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS units (
    id TEXT PRIMARY KEY, property_id TEXT NOT NULL REFERENCES properties,
    room TEXT NOT NULL, name TEXT NOT NULL, alias TEXT NOT NULL, phone TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS receivables (
    month TEXT NOT NULL, unit_id TEXT NOT NULL REFERENCES units,
    amount INTEGER NOT NULL, due_date TEXT NOT NULL, PRIMARY KEY (month, unit_id)
);
CREATE TABLE IF NOT EXISTS import_log (
    id INTEGER PRIMARY KEY, filename TEXT NOT NULL, month TEXT NOT NULL,
    status TEXT NOT NULL, row_count INTEGER NOT NULL, detail TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE IF NOT EXISTS import_operators (
    import_id INTEGER PRIMARY KEY REFERENCES import_log, username TEXT NOT NULL, source TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payments (
    id TEXT PRIMARY KEY, date TEXT NOT NULL, payer TEXT NOT NULL, amount INTEGER NOT NULL,
    import_id INTEGER REFERENCES import_log
);
CREATE INDEX IF NOT EXISTS payments_date_idx ON payments(date);
"""


def base_path():
    return Path(os.environ.get("RENTFLOW_DATABASE", DEFAULT_PATH))


@contextmanager
def connect():
    path = base_path()
    if organization.get() != "kaisol":
        path = path.with_name(f"{path.name}.{organization.get()}")
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize():
    with connect() as db:
        db.executescript(SCHEMA + workflow.SCHEMA + customer_success.SCHEMA + review.SCHEMA + owner_documents.SCHEMA + collect.SCHEMA + legal.SCHEMA + master_import.SCHEMA + demo_report.SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            INSERT INTO payment_sequence (payment_id)
            SELECT p.id FROM payments p LEFT JOIN payment_sequence s ON s.payment_id=p.id
            WHERE s.id IS NULL ORDER BY p.rowid
        """)
        if sales.realistic_mode():
            from . import realistic
            realistic.initialize(db, organization.get())
            return
        if not db.execute("SELECT 1 FROM owners LIMIT 1").fetchone():
            seed_portfolio(db)
        seed_months(db)
        if sales.demo_date():
            collect.seed(db)
            legal.seed(db, organization.get())
        legacy_months = [row[0] for row in db.execute("""
            SELECT DISTINCT month FROM statement_workflow
            WHERE status='finalized' AND json_extract(frozen, '$.owner_id') IS NULL
        """)]
        for month in legacy_months:
            owner_documents.migrate(db, read_snapshot(db, month))


def seed_portfolio(db):
    properties = [*PROPERTIES, *(
        Property(f"D{i:02}", f"デモレジデンス {i:02}", f"架空オーナー {i:02}", 500)
        for i in range(3, 31)
    )]
    units = list(TENANTS)
    for index in range(6, 301):
        prop = properties[(index - 6) % len(properties)]
        units.append(Tenant(
            f"d{index:03}", prop.id, prop.name, str(100 + index),
            ("架空同姓 同名" if sales.demo_date() and index in {7, 8} else f"架空契約者 {index:03}"), 60_000 + (index % 40) * 1_000,
            "2026-11-28", (f"デモ{index:03}",),
        ))
    db.executemany("INSERT INTO owners VALUES (?, ?)", ((p.id, p.owner) for p in properties))
    db.executemany("INSERT INTO properties VALUES (?, ?, ?, ?)", (
        (p.id, p.name, p.id, p.fee_rate_basis_points) for p in properties
    ))
    db.executemany("INSERT INTO units VALUES (?, ?, ?, ?, ?, ?)", (
        (t.id, t.property_id, t.room, t.name, t.aliases[0], t.phone) for t in units
    ))



def seed_months(db):
    units = db.execute("""
        SELECT u.id,u.alias,t.rent,t.common_fee,t.due_day FROM units u
        LEFT JOIN unit_rent_terms t ON t.unit_id=u.id ORDER BY u.rowid
    """).fetchall()
    rents = {t.id: t.expected for t in TENANTS}
    today = sales.demo_date()
    for month in sales.months():
        if db.execute("SELECT 1 FROM receivables WHERE month = ? LIMIT 1", (month,)).fetchone():
            continue
        # A stable month index keeps seeded patterns independent of the rolling window.
        month_index = 11 - int(month[5:])
        seed = []
        if today is None and month == "2026-11":
            seed.extend(PAYMENTS)
        for index, unit in enumerate(units, start=1):
            imported = unit["rent"] is not None
            amount = unit["rent"] + unit["common_fee"] if imported else rents.get(unit["id"], 60_000 + (index % 40) * 1_000)
            due_day = unit["due_day"] if imported else 28
            db.execute("INSERT INTO receivables VALUES (?, ?, ?, ?)",
                       (month, unit["id"], amount, f"{month}-{due_day:02}"))
            if imported:
                continue
            if today is None and month == "2026-11" and index <= len(TENANTS):
                continue
            if today and unit["id"] in {"t3", "t5"}:
                continue
            if (index + month_index) % 11 == 0:
                continue
            day = 25
            if today:
                day = 1 + (index * 11 + month_index) % 26
                # Store synthetic scheduled arrivals. Reconciliation excludes dates after the as-of date.
            seed.append(Payment(f"seed-{month}-{index}", f"{month}-{day:02}",
                                unit["alias"], amount - 15_000 if index % 9 == 0 else amount))
        db.executemany("INSERT INTO payments VALUES (?, ?, ?, ?, NULL)", map(astuple, seed))
        if today and month != today.isoformat()[:7]:
            seed_workflow(db, month)


def seed_workflow(db, month):
    rows = {row["property_id"]: row for row in read_snapshot(db, month)["statements"]}
    for action, actor, properties in (
        ("submit", "demo-accounting", ("D28", "D29", "D30")),
        ("approve", "demo-reviewer", ("D29", "D30")),
        ("finalize", "demo-reviewer", ("D30",)),
    ):
        workflow.transition(db, read_snapshot(db, month), action, actor,
                            {pid: rows[pid]["revision"] for pid in properties})



def read_snapshot(db, month: str) -> dict:
    year, number = map(int, month.split("-"))
    end = date(year, number, monthrange(year, number)[1]).isoformat()
    start = f"{month}-01"
    properties = [
        Property(row["id"], row["name"], row["owner_name"], row["fee_rate"])
        for row in db.execute("""
            SELECT p.*, o.name AS owner_name FROM properties p JOIN owners o ON p.owner_id = o.id
            ORDER BY p.id
        """)
    ]
    tenants = [
        Tenant(row["id"], row["property_id"], row["property_name"], row["room"],
               row["name"], row["amount"], row["due_date"], (row["alias"],), row["phone"])
        for row in db.execute("""
            SELECT u.*, r.amount, r.due_date, p.name AS property_name
            FROM receivables r JOIN units u ON r.unit_id = u.id
            JOIN properties p ON u.property_id = p.id WHERE r.month = ?
            ORDER BY u.property_id, u.room
        """, (month,))
    ]
    today = sales.demo_date()
    cutoff = min(end, today.isoformat()) if today else end
    payment_rows = list(db.execute("""
        SELECT s.id AS payment_rowid, p.id, p.date, p.payer, p.amount, p.import_id
        FROM payments p JOIN payment_sequence s ON s.payment_id=p.id
        WHERE p.date BETWEEN ? AND ? ORDER BY p.date, p.id
    """, (start, end)))
    if today:
        payment_rows = [row for row in payment_rows if row["date"] <= cutoff or not row["id"].startswith("seed-")]
    realistic = sales.realistic_mode()
    if realistic:
        # A later import with an earlier-looking bank ID must not take precedence over an existing receipt.
        payment_rows.sort(key=lambda row: (row["date"], row["payment_rowid"]))
    history, aliases = review.inputs(db, month, payment_rows)
    payments = [Payment(row["id"], row["date"], row["payer"], row["amount"]) for row in payment_rows]
    result = reconcile(tenants, payments, properties, cutoff,
                       decisions={pid: entries[0] for pid, entries in history.items()}, aliases=aliases,
                       width=realistic, review_repeats=realistic)
    result["review_cases"] = review.cases(result, payment_rows, tenants, history, aliases)
    result["reconciliation_version"] = db.execute("SELECT COALESCE(MAX(id), 0) FROM payment_review").fetchone()[0]
    result["review_pending"] = sum(row["status"] == "pending" for row in result["review_cases"])
    result["month"] = month
    result["portfolio"] = {
        "units": len(tenants),
        "owners": db.execute("SELECT COUNT(*) FROM owners").fetchone()[0],
    }
    result["imports"] = [dict(row) for row in db.execute("""
        SELECT i.*, o.username, COALESCE(o.source, 'csv') AS source
        FROM import_log i LEFT JOIN import_operators o ON o.import_id = i.id
        WHERE i.month = ? ORDER BY i.id DESC LIMIT 100
    """, (month,))]
    workflow.decorate(db, result, payments)
    return result


def snapshot(month: str) -> dict:
    with connect() as db:
        db.execute("BEGIN")
        return read_snapshot(db, month)


def record_import(month: str, filename: str, payments: list[Payment], error: str = "", *, actor=None, source="csv", preview_token=None) -> tuple[str, str]:
    """Serialize check and write, committing the outcome even when the batch is rejected."""
    status = "rejected" if error else "accepted"
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if not error and preview_token is not None:
            if preview_token != import_token(read_snapshot(db, month), payments):
                status, error = "rejected", "台帳またはファイルが変更されました。再プレビューしてください。"
        if not error:
            # Temporary staging avoids the SQLite host-parameter limit for large batches.
            db.execute("CREATE TEMP TABLE incoming (id TEXT PRIMARY KEY, date TEXT, payer TEXT, amount INTEGER)")
            db.executemany("INSERT INTO incoming VALUES (?, ?, ?, ?)", map(astuple, payments))
            overlap, conflicts = db.execute("""
                SELECT COUNT(*), COUNT(CASE WHEN p.date != i.date OR p.payer != i.payer
                                            OR p.amount != i.amount THEN 1 END)
                FROM incoming i JOIN payments p USING (id)
            """).fetchone()
            if overlap:
                status = "duplicate" if overlap == len(payments) and not conflicts else "rejected"
                error = ("登録済みの取引です。" if status == "duplicate"
                         else "登録済みの取引IDが含まれています。CSV全体の登録を取り消しました。")
        event = db.execute("""
            INSERT INTO import_log (filename, month, status, row_count, detail)
            VALUES (?, ?, ?, ?, ?)
        """, (filename, month, status, len(payments), error))
        if actor:
            db.execute("INSERT INTO import_operators VALUES (?, ?, ?)", (event.lastrowid, actor, source))
        if status == "accepted":
            db.execute("SAVEPOINT batch")
            db.execute("INSERT INTO payments SELECT id, date, payer, amount, ? FROM incoming", (event.lastrowid,))
            try:
                workflow.invalidate(db, read_snapshot(db, month), event.lastrowid)
            except workflow.Conflict as exc:
                db.execute("ROLLBACK TO batch")
                status, error = "rejected", str(exc)
                db.execute("UPDATE import_log SET status = ?, detail = ? WHERE id = ?",
                           (status, error, event.lastrowid))
            db.execute("RELEASE batch")
    return status, error


def change_statements(month, action, actor, revisions, versions=None):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        workflow.transition(db, read_snapshot(db, month), action, actor, revisions, versions)
        return read_snapshot(db, month)


def record_contact(month, unit_id, actor, contacted, note=None, next_date=None, version=None):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        result = read_snapshot(db, month)
        if unit_id not in {row["id"] for row in result["delinquents"]}:
            raise workflow.Conflict("選択した契約はこの月の滞納一覧にありません。")
        history = result["contacts"].get(unit_id, [])
        current = history[0]["id"] if history else 0
        if version is not None and version != current:
            raise workflow.Conflict("対応履歴が更新されました。最新の内容を確認してください。")
        if note is not None or next_date is not None or not history or bool(history[0]["contacted"]) != contacted:
            audit_id = db.execute("""
                INSERT INTO contact_audit (month, unit_id, contacted, actor) VALUES (?, ?, ?, ?)
            """, (month, unit_id, contacted, actor)).lastrowid
            latest = history[0] if history else {}
            db.execute("INSERT INTO contact_details VALUES (?, ?, ?)", (
                audit_id, next_date if note is not None or next_date is not None else latest.get("next_date"),
                note if note is not None else latest.get("note", ""),
            ))
        return read_snapshot(db, month)


def candidate_units(month, query):
    from .core import normalize_name
    term = normalize_name(query)
    if not term:
        return []
    with connect() as db:
        matches = db.execute("""
            SELECT u.id, u.name, u.alias, u.room, p.name AS property
            FROM receivables r JOIN units u ON u.id = r.unit_id
            JOIN properties p ON p.id = u.property_id WHERE r.month = ?
            ORDER BY p.name, u.room
        """, (month,))
        return [dict(row) for row in matches if any(
            term in normalize_name(row[key]) for key in ("name", "alias", "room", "property")
        )][:15]


def paper_payment(month, unit, reference, date_value, amount):
    from .core import normalize_name
    with connect() as db:
        rows = db.execute("""
            SELECT u.id, u.name, u.alias FROM units u
            JOIN receivables r ON r.unit_id = u.id WHERE r.month = ?
        """, (month,)).fetchall()
    selected = next((row for row in rows if row["id"] == unit), None)
    if selected is None:
        raise ValueError("この月の契約を選択してください。")
    alias = normalize_name(selected["alias"])
    if sum(alias in {normalize_name(row["name"]), normalize_name(row["alias"])} for row in rows) != 1:
        raise ValueError("この契約を一意に照合できません。")
    return Payment(reference, date_value, selected["alias"], amount)


def import_token(snapshot, payments):
    state = [
        snapshot["month"], snapshot["as_of"], snapshot["reconciliation_version"],
        [(row["status"], row["revision"]) for row in snapshot["statements"]],
        snapshot["unresolved"], [astuple(payment) for payment in payments],
    ]
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def preview_import(month, filename, payments):
    """Run the same reconciliation against a transaction that is always rolled back."""
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            before = read_snapshot(db, month)
            db.execute("CREATE TEMP TABLE preview (id TEXT PRIMARY KEY, date TEXT, payer TEXT, amount INTEGER)")
            db.executemany("INSERT INTO preview VALUES (?, ?, ?, ?)", map(astuple, payments))
            duplicates = {row[0] for row in db.execute("SELECT id FROM preview JOIN payments USING (id)")}
            db.execute("""
                INSERT INTO payments (id, date, payer, amount)
                SELECT id, date, payer, amount FROM preview
                WHERE id NOT IN (SELECT id FROM payments)
            """)
            after = read_snapshot(db, month)
        finally:
            db.rollback()
    prior = {row["property_id"]: row for row in before["statements"]}
    locked = [row["property_name"] for row in after["statements"]
              if prior[row["property_id"]]["status"] == "finalized"
              and prior[row["property_id"]]["revision"] != row["revision"]]
    by_payment = {pid: row for row in after["ledger"] for pid in row["payment_ids"]}
    unresolved = {row["id"]: row["reason"] for row in after["unresolved"]}
    old_balances = {row["id"]: row["balance"] for row in before["ledger"]}
    counts = dict(matched=0, duplicate=0, unresolved=0, mismatch=0)
    rows = []
    for payment in payments:
        tenant = by_payment.get(payment.id)
        if payment.id in duplicates:
            status = "duplicate"
        elif tenant is None:
            status = "unresolved"
        elif tenant["balance"] or tenant["unapplied"]:
            status = "mismatch"
        else:
            status = "matched"
        counts[status] += 1
        if len(rows) < 100:
            rows.append({"id": payment.id, "date": payment.date, "payer": payment.payer,
                         "amount": payment.amount, "status": status, "reason": unresolved.get(payment.id),
                         "tenant": tenant["name"] if tenant and status != "duplicate" else None,
                         "previous_balance": old_balances[tenant["id"]] if tenant and status != "duplicate" else None,
                         "balance_after": tenant["balance"] if status == "mismatch" else None,
                         "unapplied_after": tenant["unapplied"] if status == "mismatch" else None})
    return {"filename": filename, "month": month, "total": len(payments), "rows": rows,
            "counts": counts, "locked": locked, "can_import": not duplicates and not locked,
            "token": import_token(before, payments)}


def review_payment(month, actor, body):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        event = review.apply(db, month, actor, read_snapshot(db, month), body)
        result = read_snapshot(db, month)
        workflow.invalidate(db, result, event, reason="review", actor=actor)
        return read_snapshot(db, month)
