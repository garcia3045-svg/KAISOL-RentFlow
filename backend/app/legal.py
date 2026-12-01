"""Versioned, rule-based contract review for fictional cases."""
from difflib import SequenceMatcher
from hashlib import sha256
import json
import re
from string import Formatter
from typing import Protocol

SCHEMA = """
CREATE TABLE IF NOT EXISTS legal_cases (
    id INTEGER PRIMARY KEY, payload TEXT NOT NULL, revision INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS legal_templates (kind TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS legal_rules (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS legal_versions (
    id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES legal_cases, kind TEXT NOT NULL,
    number INTEGER NOT NULL, content TEXT NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft', origin INTEGER, standard TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(case_id,kind,number)
);
CREATE TABLE IF NOT EXISTS legal_originals (
    id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES legal_cases, kind TEXT NOT NULL,
    extension TEXT NOT NULL, filename TEXT NOT NULL, raw BLOB NOT NULL, extraction TEXT NOT NULL,
    version_id INTEGER REFERENCES legal_versions, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS legal_events (
    id INTEGER PRIMARY KEY, case_id INTEGER, version_id INTEGER, action TEXT NOT NULL,
    actor TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS legal_approvals (
    version_id INTEGER PRIMARY KEY REFERENCES legal_versions,
    case_revision INTEGER NOT NULL, examiner TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS legal_findings (
    version_id INTEGER NOT NULL REFERENCES legal_versions, finding TEXT NOT NULL,
    status TEXT NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL,
    PRIMARY KEY(version_id, finding)
);
"""
KINDS = {
    "contract": "不動産売買契約書", "disclosure": "重要事項説明書", "special": "特約事項",
    "amendment": "契約変更合意書",
}
FIELDS = {
    "seller": "売主", "buyer": "買主", "property": "物件", "price": "売買価格", "deposit": "手付金",
    "contract_date": "契約日", "settlement_date": "決済日", "delivery_date": "引渡日", "special": "特約",
    "assignee": "担当者", "examiner": "宅建士",
    "location": "物件所在地", "area": "専有面積", "remaining": "残代金",
}
DISCLAIMER = "架空案件の検証用 · ルール検査は法的判断や適法性の保証ではありません。"
LIMITS = "比較範囲：抽出した文章と表セルの文字列。レイアウト、書式、画像、署名、ネイティブ変更履歴は対象外。"


class Conflict(ValueError):
    pass


def pack(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def audit(db, case_id, version, action, actor, detail):
    db.execute("INSERT INTO legal_events (case_id,version_id,action,actor,detail) VALUES(?,?,?,?,?)",
               (case_id, version, action, actor, detail))


def seed(db, organization):
    if db.execute("SELECT 1 FROM legal_cases LIMIT 1").fetchone():
        return
    data = {
        "title": "架空案件 · 緑が丘レジデンス", "seller": "架空売主 緑企画", "buyer": "架空買主 蒼商事",
        "property": "架空物件 緑が丘レジデンス 302号室", "price": 28000000, "deposit": 1400000,
        "contract_date": "2026-11-20", "settlement_date": "2026-12-18", "delivery_date": "2026-12-18",
        "special": "架空の引渡条件は双方が別途確認する。",
        "assignee": "demo-accounting" if organization == "kaisol" else "",
        "examiner": "demo-reviewer" if organization == "kaisol" else "",
        "progress": "準備中",
    }
    cid = db.execute("INSERT INTO legal_cases (payload,revision) VALUES(?,1)", (pack(data),)).lastrowid
    first = version(db, cid, "contract", render_template(db, "contract", {**data, "price": 27500000}),
                    "架空の修正前原稿", "demo-seed", None)
    version(db, cid, "contract", render_template(db, "contract", data), "架空の売買価格を訂正", "demo-seed", first)
    version(db, cid, "disclosure", render_template(db, "disclosure", data), "架空の重説原稿", "demo-seed", None)
    audit(db, cid, None, "case_seed", "demo-seed", "架空案件")


def case(db, cid):
    row = db.execute("SELECT * FROM legal_cases WHERE id=?", (cid,)).fetchone()
    if not row:
        raise LookupError("案件が見つかりません。")
    return {"id": cid, "revision": row["revision"], **json.loads(row["payload"])}


def get_version(db, cid, vid):
    row = db.execute("SELECT * FROM legal_versions WHERE id=? AND case_id=?", (vid, cid)).fetchone()
    if not row:
        raise LookupError("案件内の版が見つかりません。")
    return dict(row)


def latest(db, cid, kind):
    row = db.execute("SELECT * FROM legal_versions WHERE case_id=? AND kind=? ORDER BY number DESC LIMIT 1",
                     (cid, kind)).fetchone()
    return dict(row) if row else None


def version(db, cid, kind, content, reason, actor, expected, *, origin=None, inherit_standard=False):
    data = case(db, cid)
    if not reason.strip() or not content.strip() or len(content) > 50000:
        raise Conflict("本文と変更理由を入力してください（本文は5万文字以内）。")
    previous = latest(db, cid, kind)
    if expected != (previous["id"] if previous else None):
        raise Conflict("最新版が変更されました。再読み込みして確認してください。")
    sequence = previous["number"] + 1 if previous else 1
    standard = previous["standard"] if previous and inherit_standard else render_template(db, kind, data)
    vid = db.execute("""
        INSERT INTO legal_versions (case_id,kind,number,content,reason,actor,origin,standard)
        VALUES (?,?,?,?,?,?,?,?)
    """, (cid, kind, sequence, content, reason.strip(), actor, origin, standard)).lastrowid
    audit(db, cid, vid, "version", actor, reason.strip())
    return vid


def template(db, kind):
    existing = db.execute("SELECT body FROM legal_templates WHERE kind=?", (kind,)).fetchone()
    demo_clauses = {
        "contract": "第1条 架空の売買目的物と当事者\n第2条 架空の代金・決済条件",
        "disclosure": "第1条 架空の対象物件・当事者の説明\n第2条 条件の確認事項（実務要件は専門家が確認）",
        "special": "第1条 架空案件の特約確認",
        "amendment": "第1条 架空の変更対象\n第2条 変更後の条件（変更内容を担当者が追記）",
    }
    return existing["body"] if existing else demo_clauses[kind] + "\n" + "\n".join(
        f"{label}：{{{key}}}" for key, label in FIELDS.items() if key not in {"location", "area", "remaining"})


def validate_template(body):
    if not body.strip() or any(field is not None and (field not in FIELDS or spec or conversion)
                               for _, field, spec, conversion in Formatter().parse(body)):
        raise ValueError("テンプレートの差込項目または書式を確認してください。")


def render_template(db, kind, data):
    fields = {key: data.get(key) if data.get(key) is not None else "" for key in FIELDS}
    if data.get("price") is not None and data.get("deposit") is not None and data.get("location"):
        fields["remaining"] = data["price"] - data["deposit"]
    source = template(db, kind)
    if not db.execute("SELECT 1 FROM legal_templates WHERE kind=?", (kind,)).fetchone():
        for key in ("location", "area", "remaining"):
            if fields[key] != "":
                source += f"\n{FIELDS[key]}：{{{key}}}"
    return source.format_map(fields)


def extracted_fields(content):
    result = {}
    for line in content.splitlines():
        parts = re.split(r"[:：]", line, maxsplit=1)
        if len(parts) == 2:
            result.setdefault(parts[0].strip(), []).append(parts[1].strip())
    return result


def normalized_field(key, value):
    if key in {"price", "deposit", "remaining"}:
        cleaned = re.sub(r"[¥￥円,\s]", "", value)
        return int(cleaned) if re.fullmatch(r"[0-9]{1,15}", cleaned) else None
    return " ".join(value.split())


def finding(code, target, reason, severity, candidate=None, basis=None, marker=None):
    fingerprint = sha256(pack([code, target, reason, marker, basis]).encode()).hexdigest()[:24]
    return {"id": fingerprint, "code": code, "target": target, "reason": reason, "severity": severity,
            "candidate": candidate, "basis": basis}


class ReviewEngine(Protocol):
    def inspect(self, case_data: dict, version_data: dict, counterpart: dict | None, rules: list[dict]) -> list[dict]: ...


class RuleReview:
    def inspect(self, case_data, version_data, counterpart, rules):
        content = version_data["content"]
        fields = extracted_fields(content)
        required = ("seller", "buyer", "property", "price", "deposit", "contract_date", "settlement_date", "delivery_date", "special")
        if case_data.get("location"):
            required += ("location",)
        if case_data.get("area"):
            required += ("area",)
        issues = []
        if version_data["kind"] in {"contract", "disclosure"}:
            for key in required:
                label = FIELDS[key]
                values = fields.get(label, [])
                expected = case_data.get(key)
                if not expected and expected != 0:
                    issues.append(finding("missing_case", label, "案件の必須項目が未入力です。", "major"))
                elif not any(values):
                    issues.append(finding("missing", label, "本文に必須項目がありません。", "major", f"{label}：{expected}"))
                elif len(set(normalized_field(key, value) for value in values)) > 1:
                    issues.append(finding("duplicate", label, "同じ項目に異なる値が記載されています。", "major"))
                elif normalized_field(key, values[0]) != (normalized_field(key, expected) if isinstance(expected, str) else expected):
                    issues.append(finding("mismatch", label, f"案件台帳の登録値は「{expected}」です。", "major", f"{label}：{expected}", marker=values))
            amounts = [normalized_field(key, fields.get(FIELDS[key], [""])[0]) for key in ("price", "deposit")]
            if all(value is not None for value in amounts) and (amounts[0] <= 0 or amounts[1] > amounts[0]):
                issues.append(finding("money", "売買価格・手付金", "売買価格が正で、手付金が売買価格以下か確認してください。", "major"))
            if case_data.get("location") or "残代金" in fields:
                remaining = normalized_field("remaining", fields.get("残代金", [""])[0])
                price, deposit = case_data.get("price"), case_data.get("deposit")
                if price is not None and deposit is not None:
                    expected = price - deposit
                    document_amount = amounts[0] - amounts[1] if all(value is not None for value in amounts) else None
                    if remaining != expected or (document_amount is not None and remaining != document_amount):
                        reason = f"案件台帳の売買価格 {price:,} 円 − 手付金 {deposit:,} 円 = {expected:,} 円。"
                        if document_amount is not None:
                            reason += f"本文内の売買価格 − 手付金は {document_amount:,} 円です。"
                        candidate = f"残代金：{expected}" if remaining != expected else None
                        issues.append(finding("remaining", "残代金", reason, "major", candidate,
                                              marker=[remaining, document_amount]))
            if any(fields.get("専門家確認事項", [])):
                issues.append(finding("expert_clause", "専門家確認事項",
                                      "特約の適用条件・当事者の負担を専門家が確認してください。", "expert"))
            dates = [fields.get(FIELDS[key], [""])[0] for key in ("contract_date", "settlement_date", "delivery_date")]
            if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) for value in dates) and dates != sorted(dates):
                issues.append(finding("dates", "契約日・決済日・引渡日", "案件の予定順と異なります。例外は担当者が確認してください。", "major"))
            if not counterpart:
                issues.append(finding("no_counterpart", "契約書・重説", "比較相手の最新版がありません。", "major"))
            else:
                other_fields = extracted_fields(counterpart["content"])
                for key in (key for key in required if key != "special"):
                    label = FIELDS[key]
                    own = fields.get(label, [""])[0]
                    other = other_fields.get(label, [""])[0]
                    if not own or not other or normalized_field(key, own) != normalized_field(key, other):
                        issues.append(finding("cross", label, "売買契約書と重要事項説明書の記載を確認してください。",
                                              "major", marker=[counterpart["id"], own, other]))
        if version_data["kind"] == "special" and not any(fields.get("特約", [])):
            issues.append(finding("special", "特約", "特約が記載されていません。", "major"))
        if version_data["kind"] == "amendment":
            for key in ("seller", "buyer", "property", "contract_date", "special"):
                if not any(fields.get(FIELDS[key], [])):
                    issues.append(finding("amendment_missing", FIELDS[key], "変更案の確認項目が未入力です。", "major"))
        standard = version_data["standard"]
        if content.strip() != standard.strip():
            data_labels = set(FIELDS.values()) | {"専門家確認事項"}
            ignored_titles = {title + "（営業デモ専用）" for title in KINDS.values()}
            def clauses(text):
                return {line.strip() for line in text.splitlines() if line.strip()
                        and re.split(r"[:：]", line, maxsplit=1)[0].strip() not in data_labels
                        and line.strip() not in ignored_titles}
            expected_lines, actual_lines = clauses(standard), clauses(content)
            if expected_lines != actual_lines:
                issues.append(finding("standard", "本文", "生成時点の標準テンプレートと差異があります。", "expert"))
        for rule in rules:
            if rule["kind"] in {version_data["kind"], "all"} and rule["text"] not in content:
                issues.append(finding("company", rule["target"], rule["reason"], rule["severity"],
                                      rule["candidate"] or None, rule.get("basis"), marker=rule["id"]))
        return issues


def checks(db, cid, row):
    other = {"contract": "disclosure", "disclosure": "contract"}.get(row["kind"])
    rules = [dict(id=entry["id"], **json.loads(entry["payload"])) for entry in db.execute("SELECT * FROM legal_rules")]
    results = RuleReview().inspect(case(db, cid), row, latest(db, cid, other) if other else None, rules)
    statuses = {entry["finding"]: dict(entry) for entry in db.execute(
        "SELECT * FROM legal_findings WHERE version_id=?", (row["id"],)
    )}
    return [{**item, "status": statuses.get(item["id"], {}).get("status", "open"),
             "resolution": statuses.get(item["id"], {}).get("reason")} for item in results]


def transition(db, cid, vid, action, actor, reason):
    row = get_version(db, cid, vid)
    document = latest(db, cid, row["kind"])
    data = case(db, cid)
    previous, following, assignment = {
        "submit": ("draft", "pending", "assignee"), "changes": ("pending", "changes", "examiner"),
        "approve": ("pending", "approved", "examiner"), "finalize": ("approved", "finalized", "assignee"),
    }[action]
    if document["id"] != vid or row["status"] != previous:
        raise Conflict("最新版または申請状態が変わりました。")
    if not reason.strip() or not data[assignment] or data[assignment] != actor or data["assignee"] == data["examiner"]:
        raise Conflict("案件の担当者・宅建士の割当と確認理由を確認してください。")
    if action in {"approve", "finalize"} and any(
            issue["severity"] in {"major", "expert"} and issue["status"] != "resolved"
            for issue in checks(db, cid, row)):
        raise Conflict("重大指摘または専門家確認が未解決です。")
    if action == "finalize":
        approval = db.execute("SELECT * FROM legal_approvals WHERE version_id=?", (vid,)).fetchone()
        if not approval or approval["case_revision"] != data["revision"] or approval["examiner"] != data["examiner"]:
            raise Conflict("承認後に案件情報が変更されました。新しい版で再確認してください。")
    if action == "approve":
        db.execute("INSERT INTO legal_approvals VALUES(?,?,?)", (vid, data["revision"], actor))
    db.execute("UPDATE legal_versions SET status=? WHERE id=?", (following, vid))
    audit(db, cid, vid, action, actor, reason.strip())


def formatting_diff(before, after, granularity):
    if granularity == "clause":
        split = lambda text: re.split(r"(?m)(?=^第[0-9一二三四五六七八九十百]+条)", text)
    elif granularity == "character":
        split = list
    else:
        split = lambda text: text.splitlines(keepends=True)
    left, right = split(before), split(after)
    matcher = SequenceMatcher(None, left, right, autojunk=granularity == "character" or max(len(left), len(right)) > 2500)
    return [{"kind": operation, "before": "".join(left[i:j]), "after": "".join(right[k:l]),
             "index": index} for index, (operation, i, j, k, l) in enumerate(matcher.get_opcodes())]
