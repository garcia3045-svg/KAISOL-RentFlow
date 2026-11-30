"""Company-scoped owner statement policy, immutable cohorts and preparation state."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

JST = timezone(timedelta(hours=9))
SCHEMA = """
CREATE TABLE IF NOT EXISTS document_settings (
    id INTEGER PRIMARY KEY CHECK (id=1), profile TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS document_audit (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, target TEXT NOT NULL, actor TEXT NOT NULL,
    previous TEXT, current TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE IF NOT EXISTS owner_document_context (
    month TEXT NOT NULL, owner_id TEXT NOT NULL REFERENCES owners,
    payload TEXT NOT NULL, PRIMARY KEY (month, owner_id)
);
CREATE TABLE IF NOT EXISTS statement_rules (
    month TEXT NOT NULL, scope TEXT NOT NULL, target TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY (month, scope, target)
);
CREATE TABLE IF NOT EXISTS owner_recipients (
    owner_id TEXT PRIMARY KEY REFERENCES owners, address TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS document_preparation (
    month TEXT NOT NULL, owner_id TEXT NOT NULL REFERENCES owners, recipient TEXT NOT NULL,
    number TEXT NOT NULL, formats TEXT NOT NULL,
    PRIMARY KEY (month, owner_id)
);
"""

DEFAULT = {
    "name": "架空管理会社 KAISOLデモ", "address": "架空住所 デモ中央区 1-2-3",
    "phone": "デモ窓口", "email": "office@example.invalid", "color": "#087E70",
    "show_rooms": True, "notes": "架空データによる参考明細です。", "logo": None,
}
ITEM_NAMES = {"repair": "修繕費", "cleaning": "清掃費", "income": "その他収入", "deduction": "その他控除"}


class DocumentError(ValueError):
    pass


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def log(db, kind, target, actor, previous, current):
    return db.execute("""
        INSERT INTO document_audit (kind, target, actor, previous, current) VALUES (?, ?, ?, ?, ?)
    """, (kind, target, actor, encode(previous), encode(current))).lastrowid


def profile(db):
    row = db.execute("SELECT profile FROM document_settings WHERE id=1").fetchone()
    return json.loads(row[0]) if row else dict(DEFAULT)


def save_profile(db, actor, value):
    previous = profile(db)
    db.execute("""
        INSERT INTO document_settings VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET profile=excluded.profile
    """, (encode(value),))
    log(db, "profile", "company", actor, previous, value)


def rules(db, month):
    return {(row["scope"], row["target"]): json.loads(row["payload"])
            for row in db.execute("SELECT * FROM statement_rules WHERE month=?", (month,))}


def financial(statement, owner_id, configured, frozen):
    """Apply rules to live receipts. Frozen rows retain their original rule for conflict detection."""
    if frozen:
        rule = frozen.get("financial")
        if not rule:
            return
    else:
        prop = configured.get(("property", statement["property_id"]), {})
        owner = configured.get(("owner", owner_id), {})
        if not prop and not owner:
            return
        rule = {
            "fee": prop.get("fee") or owner.get("fee")
            or {"kind": "rate", "value": statement["fee_rate_basis_points"]},
            "items": prop.get("items", []),
        }
    fee = rule["fee"]
    statement["fee"] = (
        statement["collected"] * fee["value"] // 10000 if fee["kind"] == "rate" else fee["value"]
    )
    statement["net"] = statement["collected"] - statement["fee"] + sum(
        item["amount"] if item["kind"] == "income" else -item["amount"] for item in rule["items"]
    )
    statement["financial"] = rule


def freeze(db, result, statement, *, legacy=False):
    month = result["month"]
    pid = statement["property_id"]
    property_row = db.execute("SELECT owner_id FROM properties WHERE id=?", (pid,)).fetchone()
    owner_id = property_row["owner_id"]
    row = db.execute("SELECT payload FROM owner_document_context WHERE month=? AND owner_id=?",
                     (month, owner_id)).fetchone()
    if row:
        context = json.loads(row["payload"])
        if pid not in context["property_ids"]:
            raise DocumentError("明細の物件構成が変更されています。")
    else:
        context = {
            "property_ids": [row[0] for row in db.execute(
                "SELECT id FROM properties WHERE owner_id=? ORDER BY id", (owner_id,))],
            "company": dict(DEFAULT) if legacy else profile(db),
        }
        db.execute("INSERT INTO owner_document_context VALUES (?, ?, ?)", (month, owner_id, encode(context)))
    stamp = datetime.now(JST).date().isoformat()
    if legacy:
        event = db.execute("""
            SELECT created_at FROM statement_audit WHERE month=? AND property_id=? AND status='finalized'
            ORDER BY id DESC LIMIT 1
        """, (month, pid)).fetchone()
        if event:
            stamp = datetime.fromisoformat(event[0].replace("Z", "+00:00")).astimezone(JST).date().isoformat()
    return {
        **statement, "owner_id": owner_id, "issued": stamp,
        "rooms": [{key: entry[key] for key in ("room", "expected", "paid", "balance")}
                  for entry in result["ledger"] if entry["property_id"] == pid],
    }


def migrate(db, result):
    """Recover legacy details only when the full original ledger fingerprint agrees."""
    month = result["month"]
    known = {row["property_id"]: row for row in result["statements"]}
    for row in db.execute("""
        SELECT property_id, revision, frozen FROM statement_workflow WHERE month=?
        AND status='finalized' ORDER BY property_id
    """, (month,)):
        original = json.loads(row["frozen"])
        current = known.get(row["property_id"])
        if "owner_id" in original or current is None or current["revision"] != row["revision"]:
            continue
        if db.execute("SELECT COUNT(*) FROM owners WHERE name=?", (original["owner"],)).fetchone()[0] != 1:
            continue
        document = freeze(db, result, original, legacy=True)
        db.execute("UPDATE statement_workflow SET frozen=? WHERE month=? AND property_id=?",
                   (encode(document), month, row["property_id"]))


def contexts(db, month):
    return {row["owner_id"]: json.loads(row["payload"]) for row in db.execute(
        "SELECT * FROM owner_document_context WHERE month=?", (month,)
    )}


def frozen_rows(db, month):
    return {row["property_id"]: json.loads(row["frozen"]) for row in db.execute("""
        SELECT property_id, frozen FROM statement_workflow
        WHERE month=? AND status='finalized' ORDER BY property_id
    """, (month,))}


def catalog(db, month):
    known = contexts(db, month)
    snapshots = frozen_rows(db, month)
    recipients = dict(db.execute("SELECT owner_id, address FROM owner_recipients"))
    prepared = {row["owner_id"]: dict(row) for row in db.execute(
        "SELECT * FROM document_preparation WHERE month=?", (month,)
    )}
    output = []
    for owner in db.execute("SELECT id, name FROM owners ORDER BY id"):
        oid = owner["id"]
        current = [dict(row) for row in db.execute("SELECT id, name FROM properties WHERE owner_id=? ORDER BY id", (oid,))]
        expected = set(known.get(oid, {}).get("property_ids", [])) | {row["id"] for row in current}
        if not expected:
            continue
        complete = sum(snapshots.get(pid, {}).get("owner_id") == oid for pid in expected)
        recipient = recipients.get(oid, "")
        prep = prepared.get(oid)
        output.append({
            "id": oid, "name": owner["name"], "properties": current, "total": len(expected),
            "complete": complete, "ready": complete == len(expected), "recipient": recipient,
            "prepared": bool(complete == len(expected) and prep and prep["recipient"] == recipient and recipient),
        })
    return output


def load(db, organization, month, owner_id):
    ctx = contexts(db, month).get(owner_id)
    if not ctx:
        if not db.execute("SELECT 1 FROM owners WHERE id=?", (owner_id,)).fetchone():
            raise LookupError("オーナーが見つかりません。")
        raise DocumentError("未確定、または確認可能な確定スナップショットがない物件があります。")
    current = {row[0] for row in db.execute("SELECT id FROM properties WHERE owner_id=?", (owner_id,))}
    expected = set(ctx["property_ids"]) | current
    frozen = frozen_rows(db, month)
    if not expected or any(frozen.get(pid, {}).get("owner_id") != owner_id for pid in expected):
        raise DocumentError("未確定、または確認可能な確定スナップショットがない物件があります。")
    rows = []
    for pid in sorted(expected):
        original = frozen[pid]
        row = {key: original[key] for key in ("property_id", "property_name", "owner", "issued", "collected", "fee", "net")}
        row["rooms"] = original["rooms"] if ctx["company"]["show_rooms"] else []
        row["financial"] = original.get("financial") or {
            "fee": {"kind": "rate", "value": original["fee_rate_basis_points"]}, "items": [],
        }
        rows.append(row)
    number = hashlib_id(organization, owner_id)
    return {
        "number": f"RF-{month.replace('-', '')}-{number}", "month": month, "owner_id": owner_id,
        "name": rows[0]["owner"], "issued": max(row["issued"] for row in rows), "company": ctx["company"],
        "properties": rows, "collected": sum(row["collected"] for row in rows),
        "fee": sum(row["fee"] for row in rows), "net": sum(row["net"] for row in rows),
    }


def hashlib_id(organization, owner_id):
    return sha256(encode([organization, owner_id]).encode()).hexdigest()[:24]


def prepare(db, organization, month, owner_id, actor):
    document = load(db, organization, month, owner_id)
    recipient = db.execute("SELECT address FROM owner_recipients WHERE owner_id=?", (owner_id,)).fetchone()
    if not recipient or not recipient[0]:
        raise DocumentError("送付先を設定してください。")
    formats = ["pdf", "xlsx"]
    db.execute("""
        INSERT INTO document_preparation VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(month, owner_id) DO UPDATE SET recipient=excluded.recipient,
            number=excluded.number, formats=excluded.formats
    """, (month, owner_id, recipient[0], document["number"], encode(formats)))
    log(db, "prepare", document["number"], actor, None, {"owner_id": owner_id, "formats": formats})
