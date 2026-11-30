"""Statement approval and contact audit for the fictional workspace."""
import hashlib
import json

from . import owner_documents

TRANSITIONS = {
    "submit": ("draft", "pending"),
    "approve": ("pending", "approved"),
    "finalize": ("approved", "finalized"),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS statement_workflow (
    month TEXT NOT NULL, property_id TEXT NOT NULL REFERENCES properties,
    status TEXT NOT NULL, revision TEXT NOT NULL, frozen TEXT,
    PRIMARY KEY (month, property_id)
);
CREATE TABLE IF NOT EXISTS statement_audit (
    id INTEGER PRIMARY KEY, month TEXT NOT NULL, property_id TEXT NOT NULL REFERENCES properties,
    previous_status TEXT NOT NULL, status TEXT NOT NULL, actor TEXT NOT NULL,
    reason TEXT NOT NULL, revision TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE IF NOT EXISTS contact_audit (
    id INTEGER PRIMARY KEY, month TEXT NOT NULL, unit_id TEXT NOT NULL REFERENCES units,
    contacted INTEGER NOT NULL, actor TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS statement_audit_month_idx ON statement_audit(month, property_id, id);
CREATE INDEX IF NOT EXISTS contact_audit_month_idx ON contact_audit(month, id);
"""


class Conflict(ValueError):
    pass


def fingerprint(statement, ledger, payments):
    ids = {pid for row in ledger for pid in row["payment_ids"]}
    evidence = [statement, ledger, [
        (p.id, p.date, p.payer, p.amount) for p in payments if p.id in ids
    ]]
    packed = json.dumps(evidence, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(packed.encode()).hexdigest()


def audit(db, month, property_id, previous, status, actor, reason, revision):
    db.execute("""
        INSERT INTO statement_audit
            (month, property_id, previous_status, status, actor, reason, revision)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (month, property_id, previous, status, actor, reason, revision))


def states(db, month):
    return {row["property_id"]: row for row in db.execute(
        "SELECT * FROM statement_workflow WHERE month = ?", (month,),
    )}


def event_groups(db, table, key, month):
    # Table and key are selected by internal callers.
    grouped = {}
    for row in db.execute(f"SELECT * FROM {table} WHERE month = ? ORDER BY id DESC", (month,)):
        grouped.setdefault(row[key], []).append(dict(row))
    return grouped


def decorate(db, result, payments):
    month = result["month"]
    current = states(db, month)
    history = event_groups(db, "statement_audit", "property_id", month)
    owner_ids = dict(db.execute("SELECT id, owner_id FROM properties"))
    configured = owner_documents.rules(db, month)
    ledger_by_property = {}
    for row in result["ledger"]:
        ledger_by_property.setdefault(row["property_id"], []).append(row)
    for statement in result["statements"]:
        property_id = statement["property_id"]
        ledger = ledger_by_property.get(property_id, [])
        saved = current.get(property_id)
        frozen = json.loads(saved["frozen"]) if saved and saved["frozen"] else None
        owner_documents.financial(statement, owner_ids[property_id], configured, frozen)
        statement["revision"] = fingerprint(statement, ledger, payments)
        statement["status"] = saved["status"] if saved else "draft"
        statement["history"] = history.get(property_id, [])
        statement["owner_id"] = frozen.get("owner_id", owner_ids[property_id]) if frozen else owner_ids[property_id]
        statement["unapplied"] = sum(row["unapplied"] for row in ledger)
    by_id = {payment.id: payment for payment in payments}
    daily = [0] * int(result["as_of"][-2:])
    for row in result["ledger"]:
        remaining = row["paid"]
        for payment_id in row["payment_ids"]:
            payment = by_id[payment_id]
            applied = min(remaining, payment.amount)
            daily[int(payment.date[-2:]) - 1] += applied
            remaining -= applied
    result["daily_collected"] = daily
    contacts = {}
    for row in db.execute("""
        SELECT a.*, d.next_date, COALESCE(d.note, '') AS note
        FROM contact_audit a LEFT JOIN contact_details d ON d.audit_id=a.id
        WHERE a.month=? ORDER BY a.id DESC
    """, (month,)):
        contacts.setdefault(row["unit_id"], []).append(dict(row))
    result["contacts"] = contacts
    result["approval_pending"] = sum(row["status"] == "pending" for row in result["statements"])


def invalidate(db, result, import_id, *, reason="import", actor="system"):
    month = result["month"]
    current = states(db, month)
    for statement in result["statements"]:
        property_id = statement["property_id"]
        previous = current.get(property_id)
        revision = statement["revision"]
        if previous is None or previous["revision"] == revision:
            continue
        if previous["status"] == "finalized":
            raise Conflict("確定済み明細に影響するため、この変更は保存できません。")
        db.execute("""
            UPDATE statement_workflow SET status = 'draft', revision = ?
            WHERE month = ? AND property_id = ?
        """, (revision, month, property_id))
        audit(db, month, property_id, previous["status"], "draft", actor, f"{reason}:{import_id}", revision)


def transition(db, result, action, actor, revisions, versions=None):
    previous, status = TRANSITIONS[action]
    month = result["month"]
    selected = [row for row in result["statements"] if row["property_id"] in revisions]
    if len(selected) != len(revisions) or any(
        row["status"] != previous or row["revision"] != revisions[row["property_id"]]
        for row in selected
    ):
        raise Conflict("明細の状態または入金データが変わりました。最新の明細を確認してください。")
    if versions is not None and (
        versions.keys() != revisions.keys() or any(
            versions[row["property_id"]] != (row["history"][0]["id"] if row["history"] else 0)
            for row in selected
        )
    ):
        raise Conflict("承認履歴が更新されました。最新の明細を確認してください。")
    for row in selected:
        property_id = row["property_id"]
        revision = row["revision"]
        frozen = None
        if status == "finalized":
            try:
                frozen = owner_documents.encode(owner_documents.freeze(db, result, row))
            except owner_documents.DocumentError as exc:
                raise Conflict(str(exc)) from exc
        db.execute("""
            INSERT INTO statement_workflow (month, property_id, status, revision, frozen)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(month, property_id) DO UPDATE SET
                status = excluded.status, revision = excluded.revision, frozen = excluded.frozen
        """, (month, property_id, status, revision, frozen))
        audit(db, month, property_id, previous, status, actor, action, revision)


def finalized(db, month):
    return [json.loads(row["frozen"]) for row in db.execute("""
        SELECT frozen FROM statement_workflow WHERE month = ? AND status = 'finalized'
        ORDER BY property_id
    """, (month,))]
