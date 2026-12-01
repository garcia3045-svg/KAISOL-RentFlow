"""Audited decisions for bank entries and prospective payer aliases."""
from . import sales
from .core import normalize_name


def payer_name(value):
    return normalize_name(value, width=sales.realistic_mode())
from .workflow import Conflict

SCHEMA = """
CREATE TABLE IF NOT EXISTS payment_sequence (
    id INTEGER PRIMARY KEY, payment_id TEXT UNIQUE NOT NULL REFERENCES payments
);
CREATE TRIGGER IF NOT EXISTS sequence_bank_payment AFTER INSERT ON payments
BEGIN
    INSERT INTO payment_sequence (payment_id) VALUES (new.id);
END;
CREATE TABLE IF NOT EXISTS payment_review (
    id INTEGER PRIMARY KEY, month TEXT NOT NULL, payment_id TEXT NOT NULL REFERENCES payments,
    disposition TEXT NOT NULL, unit_id TEXT REFERENCES units, reason TEXT NOT NULL, actor TEXT NOT NULL,
    alias_id INTEGER, created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS payment_review_month_idx ON payment_review(month, payment_id, id);
CREATE TABLE IF NOT EXISTS payer_aliases (
    id INTEGER PRIMARY KEY, payer TEXT NOT NULL, normalized TEXT NOT NULL, unit_id TEXT NOT NULL REFERENCES units,
    after_rowid INTEGER NOT NULL, through_rowid INTEGER, payment_id TEXT NOT NULL REFERENCES payments,
    actor TEXT NOT NULL, retired_actor TEXT
);
CREATE INDEX IF NOT EXISTS payer_aliases_name_idx ON payer_aliases(normalized);
CREATE TABLE IF NOT EXISTS contact_details (
    audit_id INTEGER PRIMARY KEY REFERENCES contact_audit, next_date TEXT, note TEXT NOT NULL
);
"""


def inputs(db, month, payments):
    history = {}
    for row in db.execute("SELECT * FROM payment_review WHERE month=? ORDER BY id DESC", (month,)):
        history.setdefault(row["payment_id"], []).append(dict(row))
    aliases = {}
    for row in db.execute("SELECT * FROM payer_aliases"):
        aliases.setdefault(row["normalized"], []).append(row)
    active = {}
    for payment in payments:
        matched = {
            row["unit_id"] for row in aliases.get(payer_name(payment["payer"]), [])
            if row["after_rowid"] < payment["payment_rowid"]
            and (row["through_rowid"] is None or payment["payment_rowid"] <= row["through_rowid"])
        }
        if matched:
            active[payment["id"]] = matched
    return history, active


def cases(result, payments, tenants, history, aliases):
    unresolved = {row["id"]: row for row in result["unresolved"]}
    assigned = {pid: row for row in result["ledger"] for pid in row["payment_ids"]}
    names = {}
    fragments = {}
    for tenant in tenants:
        for name in (tenant.name, *tenant.aliases):
            normalized = payer_name(name)
            names.setdefault(normalized, set()).add(tenant.id)
            if len(normalized) >= 4:
                fragments.setdefault(normalized[:4], set()).add(tenant.id)
        family = payer_name(tenant.name.split()[0]) if tenant.name.split() else ""
        if len(family) >= 2 and any(character.isalpha() for character in family):
            fragments.setdefault(family, set()).add(tenant.id)
    rows = []
    for payment in payments:
        pid = payment["id"]
        decisions = history.get(pid, [])
        unknown = unresolved.get(pid)
        if not decisions and not unknown and payment["import_id"] is None:
            continue
        current = decisions[0] if decisions else None
        unit = assigned.get(pid)
        name = payer_name(payment["payer"])
        suggestions = names.get(name, set()) | aliases.get(pid, set())
        if unknown and not suggestions and name:
            for fragment, unit_ids in fragments.items():
                if fragment in name:
                    suggestions = suggestions | unit_ids
        rows.append({
            "id": pid, "date": payment["date"], "payer": payment["payer"], "amount": payment["amount"],
            "status": current["disposition"] if current else "pending" if unknown else "automatic",
            "reason": unknown["reason"] if unknown else None,
            "unit_id": unit["id"] if unit else None, "tenant": unit["name"] if unit else None,
            "version": current["id"] if current else 0, "history": decisions,
            "candidates": sorted(suggestions)[:20],
        })
    return rows


def apply(db, month, actor, result, body):
    case = next((item for item in result["review_cases"] if item["id"] == body.payment_id), None)
    if case is None:
        raise Conflict("対象の入金が見つかりません。")
    if case["version"] != body.version:
        raise Conflict("別の担当者が更新しました。最新の内容を確認してください。")
    if not body.reason.strip():
        raise Conflict("処理理由を入力してください。")
    valid_units = {row["id"] for row in result["ledger"]}
    assigned = body.unit_id if body.action == "matched" else None
    if body.action == "matched" and (assigned not in valid_units or case["date"] > result["as_of"]):
        raise Conflict("基準日までに入金された対象月の契約を選択してください。")
    if body.register_alias and (not assigned or not payer_name(case["payer"])):
        raise Conflict("名義登録には照合先と有効な振込名義が必要です。")
    boundary = db.execute("SELECT COALESCE(MAX(id), 0) FROM payment_sequence").fetchone()[0]
    previous_alias = case["history"][0]["alias_id"] if case["history"] else None
    if previous_alias and assigned != case["unit_id"]:
        db.execute("UPDATE payer_aliases SET through_rowid=?, retired_actor=? WHERE id=? AND through_rowid IS NULL",
                   (boundary, actor, previous_alias))
        previous_alias = None
    alias_id = previous_alias
    if body.register_alias and not alias_id:
        if not db.execute("""
            SELECT 1 FROM payer_aliases WHERE normalized=? AND unit_id=? AND through_rowid IS NULL
        """, (payer_name(case["payer"]), assigned)).fetchone():
            alias_id = db.execute("""
                INSERT INTO payer_aliases (payer, normalized, unit_id, after_rowid, payment_id, actor)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (case["payer"], payer_name(case["payer"]), assigned, boundary, case["id"], actor)).lastrowid
    return db.execute("""
        INSERT INTO payment_review (month, payment_id, disposition, unit_id, reason, actor, alias_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (month, case["id"], body.action, assigned, body.reason.strip(), actor, alias_id)).lastrowid
