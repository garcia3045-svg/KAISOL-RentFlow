"""Delinquency routing and offline, explicitly simulated delivery."""
from base64 import b64decode
from collections import Counter
from datetime import date, datetime
from hashlib import sha256
import json
import re
from typing import Protocol
from unicodedata import normalize

from . import document_render, owner_documents

SCHEMA = """
CREATE TABLE IF NOT EXISTS collect_contacts (
    unit_id TEXT PRIMARY KEY REFERENCES units, numbers TEXT NOT NULL, address TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS collect_settings (
    id INTEGER PRIMARY KEY CHECK (id=1), payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS collect_sms (
    id INTEGER PRIMARY KEY, month TEXT NOT NULL, unit_id TEXT NOT NULL REFERENCES units, stage TEXT NOT NULL,
    number TEXT NOT NULL, message TEXT NOT NULL, amount INTEGER NOT NULL, result TEXT NOT NULL, actor TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(month, unit_id, stage)
);
CREATE UNIQUE INDEX IF NOT EXISTS collect_unique_delivery ON collect_sms(month, number, stage) WHERE result='mock_delivered';
CREATE TABLE IF NOT EXISTS collect_letters (
    month TEXT NOT NULL, unit_id TEXT NOT NULL REFERENCES units, generated_token TEXT NOT NULL,
    stage TEXT NOT NULL, state TEXT NOT NULL, PRIMARY KEY(month, unit_id)
);
CREATE TABLE IF NOT EXISTS collect_history (
    id INTEGER PRIMARY KEY, month TEXT, unit_id TEXT, actor TEXT NOT NULL,
    action TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""
STAGES = {"first": "初回の入金確認", "again": "再度のお支払いのお願い", "manual": "担当者による個別対応"}
DEFAULT = {
    "deadline": "", "bank": "", "deadline_month": "",
    "sms": {
        "first": "{name}様、{month}の賃料について{balance}円のお支払いを確認できておりません。行き違いの場合はご容赦ください。",
        "again": "{name}様、{month}の賃料{balance}円について再度ご案内いたします。ご確認をお願いいたします。",
        "manual": "{name}様、{month}の賃料{balance}円について担当窓口までご相談ください。",
    },
    "letter": {
        "first": "いつもお世話になっております。当月の賃料のお支払い状況をご確認くださいますようお願いいたします。",
        "again": "当月の賃料について、再度ご案内いたします。お手数ですがお支払い状況をご確認ください。",
        "manual": "お支払いについてご事情がございましたら、管理会社の担当窓口までご相談ください。",
    },
}


class Conflict(ValueError):
    pass


def phone(value):
    raw = normalize("NFKC", value).strip()
    if not raw:
        return {"kind": "missing", "number": ""}
    number = re.sub(r"[\s()\-‐‑–−ー]", "", raw)
    if number.startswith("0081"):
        number = "+81" + number[4:]
    if number.startswith("+81"):
        number = "0" + number[3:].removeprefix("0")
    elif re.fullmatch(r"\+[1-9][0-9]{7,14}", number):
        return {"kind": "other", "number": number}
    if re.fullmatch(r"0[789]0[0-9]{8}", number):
        return {"kind": "mobile", "number": number}
    if re.fullmatch(r"(?:050[0-9]{8}|020[0-9]{8,9}|060[0-9]{8}|0120[0-9]{6}|0570[0-9]{6}|0800[0-9]{7}|0990[0-9]{6})", number):
        return {"kind": "other", "number": number}
    if number.startswith(("070", "080", "090", "050", "020", "060", "0120", "0570", "0990")):
        return {"kind": "unknown", "number": ""}
    if re.fullmatch(r"0[1-9][0-9]{8}", number):
        return {"kind": "landline", "number": number}
    return {"kind": "unknown", "number": ""}


class SMSProvider(Protocol):
    def send(self, number: str, message: str) -> str: ...


class MockSMSProvider:
    def send(self, number, message):
        return "mock_failed" if number.endswith("0000") else "mock_delivered"


def log(db, month, unit, actor, action, detail=""):
    db.execute("INSERT INTO collect_history (month, unit_id, actor, action, detail) VALUES (?,?,?,?,?)",
               (month, unit, actor, action, detail))


def settings(db):
    row = db.execute("SELECT payload FROM collect_settings WHERE id=1").fetchone()
    return json.loads(row[0]) if row else DEFAULT


def seed(db):
    db.executemany("INSERT OR IGNORE INTO collect_contacts VALUES (?,?,?)", [
        ("t3", json.dumps(["090-0000-0003", "03-0000-0003"]), "架空住所 デモ市 3号"),
        ("t5", json.dumps(["03-0000-0005"]), "架空住所 デモ市 5号"),
        ("t2", json.dumps(["不明番号"]), ""),
    ])


def rows(db, month, read_snapshot):
    current = read_snapshot(db, month)
    past = Counter()
    for prior, in db.execute("SELECT DISTINCT month FROM receivables WHERE month < ? ORDER BY month", (month,)):
        previous = read_snapshot(db, prior)
        past.update({row["id"]: row["balance"] for row in previous["ledger"] if row["status"] == "overdue"})
    contacts = {row["unit_id"]: row for row in db.execute("SELECT * FROM collect_contacts")}
    activity = {row[0] for row in db.execute(
        """SELECT unit_id FROM collect_history WHERE month=?
           AND action IN ('mock_delivered', 'mailed') AND unit_id IS NOT NULL""", (month,),
    )}
    letters = {row["unit_id"]: dict(row) for row in db.execute("SELECT * FROM collect_letters WHERE month=?", (month,))}
    sms = list(map(dict, db.execute("SELECT * FROM collect_sms WHERE month=? ORDER BY id DESC", (month,))))
    outcomes = {}
    for entry in sms:
        outcomes.setdefault(entry["unit_id"], []).append(entry)
    result = []
    config = settings(db)
    for row in current["ledger"]:
        uid = row["id"]
        contact = contacts.get(uid)
        numbers = json.loads(contact["numbers"]) if contact else [row["phone"]] if row["phone"] else []
        classified = [phone(number) for number in numbers] or [phone("")]
        mobile = next((p["number"] for p in classified if p["kind"] == "mobile"), "")
        fixed = next((p["number"] for p in classified if p["kind"] == "landline"), "")
        address = contact["address"] if contact else ""
        issues = []
        if not address:
            issues.append("住所未登録")
        if config["deadline_month"] != month or not config["deadline"] or config["deadline"] < current["as_of"]:
            issues.append("対象月の有効な支払期限未設定")
        if not config["bank"]:
            issues.append("振込先未設定")
        status = "paid" if row["balance"] == 0 else "overdue" if row["status"] == "overdue" else "current"
        route = "sms" if mobile else "letter" if fixed else "manual"
        history = outcomes.get(uid, [])
        if route == "sms" and history and history[0]["result"] == "mock_failed":
            route = "manual"
        item = {key: row[key] for key in ("id", "name", "property_name", "room", "balance")}
        result.append({**item, "past": past[uid], "status": status, "mobile": mobile, "fixed": fixed,
                       "route": route, "numbers": numbers, "classified": classified, "address": address,
                       "issues": issues if fixed and not mobile else [], "letters": letters.get(uid),
                       "sms": history, "handled": uid in activity or bool(current["contacts"].get(uid, [{}])[0].get("contacted"))})
    duplicate = Counter(row["mobile"] for row in result if row["mobile"])
    for row in result:
        if row["mobile"] and duplicate[row["mobile"]] > 1:
            row["route"] = "manual"
            row["issues"].append("複数契約で同一の携帯番号を使用")
    return result, current["as_of"]


def token(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def sms_preview(db, month, stage, targets, current):
    config = settings(db)
    selected = [row for row in current if row["status"] == "overdue" and row["route"] == "sms"] if targets is None else [
        row for row in current if row["id"] in targets
    ]
    if targets is not None and len(selected) != len(set(targets)):
        raise Conflict("不明な対象が含まれています。")
    output = []
    for row in selected:
        if row["status"] != "overdue" or row["route"] != "sms" or any(item["stage"] == stage for item in row["sms"]):
            if targets is None:
                continue
            raise Conflict("入金済み・送信対象外・処理済みの対象が含まれています。")
        message = config["sms"][stage].format(name=row["name"], month=month, balance=f'{row["balance"]:,}')
        # Typical UCS-2 multipart estimate, including supplementary Unicode pairs.
        length = len(message.encode("utf-16-le")) // 2
        output.append({"id": row["id"], "number": row["mobile"], "name": row["name"], "balance": row["balance"],
                       "message": message, "length": length, "segments": 1 if length <= 70 else (length + 66) // 67})
    if not output:
        raise Conflict("模擬送信の対象がありません。")
    return {"items": output, "token": token([month, stage, output]), "provider": "mock"}


def send(db, month, stage, targets, supplied, current, actor, provider: SMSProvider):
    preview = sms_preview(db, month, stage, targets, current)
    if supplied != preview["token"]:
        raise Conflict("入金額・連絡先・テンプレート等が変わりました。再プレビューしてください。")
    results = []
    for entry in preview["items"]:
        result = provider.send(entry["number"], entry["message"])
        db.execute("""
            INSERT INTO collect_sms (month, unit_id, stage, number, message, amount, result, actor)
            VALUES (?,?,?,?,?,?,?,?)
        """, (month, entry["id"], stage, entry["number"], entry["message"], entry["balance"], result, actor))
        log(db, month, entry["id"], actor, result)
        results.append({**entry, "result": result})
    return results


def letter(db, month, row, stage):
    if row["status"] != "overdue" or row["route"] != "letter" or row["issues"]:
        raise Conflict("郵送対象外、または住所・支払期限・振込先を確認してください。")
    from .owner_documents import JST
    config = settings(db)
    company = owner_documents.profile(db)
    issued = datetime.now(JST).date().isoformat()
    lines = [
        f"発行日 {issued}", row["address"], f'{row["name"]} 様', f'{row["property_name"]} {row["room"]}号室',
        "", config["letter"][stage], "",
        f"対象年月 {month}", f'当月の未入金額 {row["balance"]:,}円',
    ]
    if row["past"]:
        lines.append(f'過去月の未収額（当月額とは別） {row["past"]:,}円')
    lines.extend([f'支払期限 {config["deadline"]}', f'振込先案内 {config["bank"]}', "",
                  "すでにお支払いいただいている場合は、行き違いにつきご容赦ください。",
                  company["name"], company["address"], f'{company["phone"]} / {company["email"]}'])
    return {"id": row["id"], "title": "賃料お支払いのお願い", "lines": lines, "logo": company["logo"],
            "token": token([month, stage, row["id"], lines, company["logo"]])}


def render_letter(document, extension):
    logo = b64decode(document["logo"]) if document["logo"] else None
    if extension == "pdf":
        return document_render.pdf([(document["title"], document["lines"], logo)])
    return document_render.word(document["title"], document["lines"], logo)
