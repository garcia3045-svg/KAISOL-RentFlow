"""Append-only master import with deterministic preview and guarded rollback."""
import csv
from hashlib import sha256
from io import StringIO
import json
import re
from unicodedata import normalize

from . import bank_import, sales
from .core import normalize_name

SCHEMA = """
CREATE TABLE IF NOT EXISTS master_runs (
    id INTEGER PRIMARY KEY, dataset TEXT NOT NULL, filename TEXT NOT NULL, actor TEXT NOT NULL,
    records TEXT NOT NULL, count INTEGER NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    cancelled_by TEXT, cancelled_at TEXT
);
CREATE TABLE IF NOT EXISTS unit_rent_terms (
    unit_id TEXT PRIMARY KEY REFERENCES units, rent INTEGER NOT NULL, common_fee INTEGER NOT NULL, due_day INTEGER NOT NULL
);
"""
COLUMNS = {
    "owners": {"id": "オーナーID", "name": "オーナー名"},
    "properties": {"id": "物件ID", "name": "物件名", "owner_id": "オーナーID", "fee_rate": "管理料率bp"},
    "units": {"id": "契約ID", "property_id": "物件ID", "room": "部屋番号", "name": "入居者名",
              "alias": "振込照合名義", "phone": "電話番号", "address": "郵送先住所",
              "rent": "賃料", "common_fee": "共益費", "due_day": "支払日"},
}
OPTIONAL = {"phone", "address"}
IDS = {"id", "owner_id", "property_id"}


def parse(dataset, filename, raw, mapping):
    raw = bank_import.tabular_bytes(filename, raw)
    for encoding in ("utf-8-sig", "cp932"):
        try:
            source = raw.decode(encoding)
            break
        except UnicodeError:
            continue
    else:
        raise ValueError("CSVはUTF-8またはCP932で保存してください。")
    rows = csv.reader(StringIO(source), strict=True)
    headers = [cell.strip() for cell in next(rows, [])]
    if not headers or len(headers) > 48 or len(set(headers)) != len(headers) or any(not key for key in headers):
        raise ValueError("重複や空欄のない列名を指定してください。")
    fields = COLUMNS[dataset]
    if not isinstance(mapping, dict) or set(mapping) - fields.keys():
        raise ValueError("列マッピングが無効です。")
    columns = {}
    for field, label in fields.items():
        source_name = mapping.get(field, field if field in headers else label if label in headers else "")
        if not isinstance(source_name, str) or (source_name not in headers and (source_name or field not in OPTIONAL)):
            raise ValueError(f"「{label}」の取り込み元を選択してください。")
        if source_name:
            columns[field] = headers.index(source_name)
    if len(set(columns.values())) != len(columns):
        raise ValueError("同じ入力列を複数の項目に割り当てられません。")
    records = []
    for line, row in enumerate(rows, 2):
        if line > 5001:
            raise ValueError("1ファイル5,000件までです。")
        if not any(row):
            continue
        if len(row) != len(headers):
            raise ValueError(f"{line}行目の列数がヘッダーと異なります。")
        try:
            record = {field: row[columns[field]].strip() if field in columns else "" for field in fields}
            for field, value in record.items():
                if len(value) > 240 or any(ord(char) < 32 for char in value) or (not value and field not in OPTIONAL):
                    raise ValueError(f"{fields[field]}の長さまたは入力内容を確認してください。")
                if field in IDS and not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", value):
                    raise ValueError(f"{fields[field]}は48文字以内の英数字・ハイフン・下線です。")
            for field, (minimum, maximum) in {"fee_rate": (0, 10000), "rent": (1, 100_000_000),
                                              "common_fee": (0, 100_000_000), "due_day": (1, 28)}.items():
                if field not in record:
                    continue
                value = normalize("NFKC", record[field]).replace(",", "")
                if not re.fullmatch(r"[0-9]+", value) or not minimum <= int(value) <= maximum:
                    raise ValueError(f"{fields[field]}は{minimum}〜{maximum}の整数です。")
                record[field] = int(value)
            if dataset == "units" and not normalize_name(record["alias"]):
                raise ValueError("振込照合名義を指定してください。")
        except ValueError as exc:
            raise ValueError(f"{line}行目 {exc}") from exc
        records.append(record)
    if not records:
        raise ValueError("取り込むデータがありません。")
    return records


def inspect(db, dataset, filename, rows):
    existing = {row[0] for row in db.execute(f"SELECT id FROM {dataset}")}
    parents = {"properties": ("owners", "owner_id"), "units": ("properties", "property_id")}
    parent_table, parent_key = parents.get(dataset, (None, None))
    parent_ids = {row[0] for row in db.execute(f"SELECT id FROM {parent_table}")} if parent_table else set()
    rooms = {(row[0], normalize("NFKC", row[1]).casefold()) for row in
             db.execute("SELECT property_id,room FROM units")} if dataset == "units" else set()
    errors = []
    payers = set()
    submitted = set()
    if dataset == "units":
        payers = {normalize_name(row[0], width=sales.realistic_mode())
                  for row in db.execute("SELECT DISTINCT payer FROM payments")}
        submitted = {row[0] for row in db.execute(
            "SELECT DISTINCT property_id FROM statement_workflow WHERE status!='draft'")}

    for record in rows:
        label = record["id"]
        if label in existing:
            errors.append(f"{label} 同じIDが登録済み、またはファイル内で重複しています。")
        existing.add(label)
        if parent_key and record[parent_key] not in parent_ids:
            errors.append(f"{label} 参照先 {record[parent_key]} が未登録です。")
        if dataset == "units":
            if record["property_id"] in submitted:
                errors.append(f"{label} 承認フロー中または確定済みの物件です。")
            if any(normalize_name(record[field], width=sales.realistic_mode()) in payers for field in ("name", "alias")):
                errors.append(f"{label} 登録済みの入金名義と一致するため、既存照合の影響を確認してください。")
            key = (record["property_id"], normalize("NFKC", record["room"]).casefold())
            if key in rooms:
                errors.append(f"{label} 同じ物件・部屋番号が登録されています。")
            rooms.add(key)
    token = sha256(json.dumps([dataset, filename, rows], sort_keys=True).encode()).hexdigest()
    return {"dataset": dataset, "filename": filename, "count": len(rows), "rows": rows[:20],
            "errors": errors[:30], "can_import": not errors, "token": token}


def commit(db, dataset, filename, rows, actor, expected):
    preview = inspect(db, dataset, filename, rows)
    if not preview["can_import"]:
        raise ValueError(preview["errors"][0])
    if preview["token"] != expected:
        raise ValueError("ファイルまたは項目マッピングが変わりました。再プレビューしてください。")
    for row in rows:
        if dataset == "owners":
            db.execute("INSERT INTO owners VALUES (:id,:name)", row)
        elif dataset == "properties":
            db.execute("INSERT INTO properties VALUES (:id,:name,:owner_id,:fee_rate)", row)
        else:
            db.execute("INSERT INTO units VALUES (:id,:property_id,:room,:name,:alias,:phone)", row)
            db.execute("INSERT INTO unit_rent_terms VALUES (:id,:rent,:common_fee,:due_day)", row)
            db.execute("INSERT INTO collect_contacts VALUES (?,?,?)",
                       (row["id"], json.dumps([row["phone"]] if row["phone"] else []), row["address"]))
            for month in sales.months():
                db.execute("INSERT INTO receivables VALUES (?,?,?,?)",
                           (month, row["id"], row["rent"] + row["common_fee"], f'{month}-{row["due_day"]:02}'))
    result = db.execute("INSERT INTO master_runs (dataset,filename,actor,records,count) VALUES (?,?,?,?,?)",
                        (dataset, filename, actor, json.dumps(rows, ensure_ascii=False), len(rows)))
    return result.lastrowid


def history(db):
    return [dict(row) for row in db.execute("""
        SELECT id,dataset,filename,actor,count,created,cancelled_by,cancelled_at FROM master_runs ORDER BY id DESC LIMIT 100
    """)]


def cancel(db, batch, actor):
    run = db.execute("SELECT * FROM master_runs WHERE id=? AND cancelled_at IS NULL", (batch,)).fetchone()
    if not run:
        raise ValueError("取り消せる取り込みがありません。")
    dataset = run["dataset"]
    records = json.loads(run["records"])
    relevant_payers = {
        normalize_name(value, width=sales.realistic_mode())
        for row in records for value in (row["name"], row.get("alias", row["name"]))
    } if dataset == "units" else set()
    if relevant_payers and any(normalize_name(row[0], width=sales.realistic_mode()) in relevant_payers
                              for row in db.execute("SELECT DISTINCT payer FROM payments")):
        raise ValueError("取り込んだ契約の入金履歴があるため取り消せません。")
    for row in records:
        uid = row["id"]
        if dataset == "units":
            if (db.execute("SELECT 1 FROM statement_workflow WHERE property_id=?", (row["property_id"],)).fetchone()
                    or db.execute("SELECT 1 FROM collect_history WHERE unit_id=?", (uid,)).fetchone()):
                raise ValueError("関連する送金・督促履歴があるため取り消せません。")
            contact = db.execute("SELECT numbers,address FROM collect_contacts WHERE unit_id=?", (uid,)).fetchone()
            if not contact or json.loads(contact["numbers"]) != ([row["phone"]] if row["phone"] else []) or contact["address"] != row["address"]:
                raise ValueError("登録後に連絡先が変更されたため取り消せません。")
            for table in ("unit_rent_terms", "collect_contacts", "receivables"):
                db.execute(f"DELETE FROM {table} WHERE unit_id=?", (uid,))
        elif db.execute("SELECT 1 FROM statement_rules WHERE target=? AND scope=?",
                        (uid, "owner" if dataset == "owners" else "property")).fetchone():
            raise ValueError("収支設定で利用されているため取り消せません。")
        db.execute(f"DELETE FROM {dataset} WHERE id=?", (uid,))
    db.execute("UPDATE master_runs SET cancelled_by=?,cancelled_at=CURRENT_TIMESTAMP WHERE id=?", (actor, batch))
