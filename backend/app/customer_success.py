"""Product-keyed customer success workflow. External execution is unconnected."""
from typing import Literal

from pydantic import BaseModel, Field
import re

SCHEMA = """
CREATE TABLE IF NOT EXISTS cs_tickets (
    id INTEGER PRIMARY KEY, product TEXT NOT NULL, customer TEXT NOT NULL,
    category TEXT NOT NULL, topic TEXT NOT NULL, description TEXT NOT NULL, status TEXT NOT NULL,
    faq TEXT, resolution TEXT, priority TEXT, impact TEXT, proposal TEXT, risk TEXT, effort INTEGER,
    parent INTEGER REFERENCES cs_tickets, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS cs_events (
    id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL REFERENCES cs_tickets,
    actor TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS cs_messages (
    id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL REFERENCES cs_tickets,
    actor TEXT NOT NULL, author_type TEXT NOT NULL, content TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS cs_resolutions (
    ticket_id INTEGER PRIMARY KEY REFERENCES cs_tickets, resolved INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS cs_tasks (
    ticket_id INTEGER PRIMARY KEY REFERENCES cs_tickets, product TEXT NOT NULL,
    category TEXT NOT NULL, scope TEXT NOT NULL, stage TEXT NOT NULL
);
"""
# Adding a product requires a curated catalog. Tasks only use catalog keys and system IDs.
CATALOG = {
    "rentflow": {
        "import": "対象月を選び、取引ID・入金日・振込名義・金額を含むCSVを登録します。別の列名は列マッピングで指定できます。",
        "statement": "明細を確認へ回し、承認後に確定するとPDFとExcelを出力できます。",
        "contact": "滞納者一覧から電話対応を記録します。操作履歴は対象月ごとに表示されます。",
        "other": "操作の手順と、期待した結果を架空データだけで記載してください。",
    },
}
STAGES = {
    "development": ("approved", "development"),
    "qa": ("development", "qa"),
    "qa_failed": ("qa", "development"),
    "release_review": ("qa", "release_review"),
    "release_approved": ("release_review", "release_approved"),
    "release_held": ("release_review", "release_held"),
    "reconsider_release": ("release_held", "release_review"),
    "completed": ("release_approved", "completed"),
}


class Conflict(ValueError):
    pass


class Intake(BaseModel):
    product: str = Field(max_length=30)
    category: Literal["howto", "bug", "request"]
    topic: str = Field(max_length=30)
    description: str = Field(min_length=1, max_length=1000)


class Analysis(BaseModel):
    category: Literal["howto", "bug", "request"]
    topic: str = Field(max_length=30)
    resolution: Literal["existing", "development"]
    priority: Literal["low", "medium", "high"]
    impact: Literal["single", "multiple", "all"]
    proposal: str = Field(max_length=1000)
    risk: Literal["low", "medium", "high"]
    effort: int = Field(ge=1, le=160)
    parent: int | None = Field(default=None, gt=0)


class Decision(BaseModel):
    action: Literal[
        "approve", "reject", "hold", "development", "qa", "qa_failed", "release_review",
        "release_approved", "release_held", "reconsider_release", "completed",
    ]


def redact(text):
    text = re.sub(r"(?i)[\w.+%-]+@[\w.-]+\.[a-z]{2,}", "[メール削除]", text)
    return re.sub(r"\+?\d(?:[\d() .-]*\d){6,}", "[番号削除]", text).strip()


def event(db, ticket, actor, status):
    db.execute("INSERT INTO cs_events (ticket_id, actor, status) VALUES (?, ?, ?)", (ticket, actor, status))


FAQ_TERMS = {
    "rentflow": {
        "import": ("csv", "列名", "取り込み", "アップロード", "銀行明細"),
        "statement": ("送金明細", "pdf", "承認", "確定", "オーナー明細"),
        "contact": ("滞納", "電話対応", "架電"),
    },
}
CLARIFY = "どの画面で何をしようとしたか、期待した結果と実際の結果を架空データで教えてください。"


def relevant_faq(product, text):
    text = text.casefold()
    scores = [(sum(term in text for term in terms), topic)
              for topic, terms in FAQ_TERMS.get(product, {}).items()]
    if not scores:
        return None
    best = max(score for score, _ in scores)
    topics = [topic for score, topic in scores if score == best and score > 0]
    return CATALOG[product][topics[0]] if len(topics) == 1 else None


def message(db, ticket, actor, author_type, content):
    db.execute("INSERT INTO cs_messages (ticket_id, actor, author_type, content) VALUES (?, ?, ?, ?)",
               (ticket, actor, author_type, content))


def intake(db, actor, body):
    description = redact(body.description)
    if body.topic not in CATALOG.get(body.product, {}) or not description:
        raise ValueError("製品、問い合わせ分野、内容を確認してください。")
    faq = relevant_faq(body.product, description) if body.category == "howto" else None
    result = db.execute("""
        INSERT INTO cs_tickets (product, customer, category, topic, description, status, faq)
        VALUES (?, ?, ?, ?, ?, 'received', ?)
    """, (body.product, actor, body.category, body.topic, description, faq))
    ticket_id = result.lastrowid
    event(db, ticket_id, actor, "received")
    message(db, ticket_id, actor, "customer", description)
    if faq or body.category == "howto" or len(description) < 8:
        message(db, ticket_id, "faq", "guide", faq or CLARIFY)


def converse(db, actor, ticket_id, staff, *, content=None, resolved=None):
    ticket = require_ticket(db, ticket_id)
    if not staff and ticket["customer"] != actor:
        raise LookupError("案件が見つかりません。")
    if resolved is not None:
        db.execute("""
            INSERT INTO cs_resolutions VALUES (?, ?)
            ON CONFLICT(ticket_id) DO UPDATE SET resolved=excluded.resolved
        """, (ticket_id, resolved))
        event(db, ticket_id, actor, "resolved" if resolved else "reopened")
        return
    clean = redact(content or "")
    if not clean:
        raise ValueError("返信内容を入力してください。")
    status = db.execute("SELECT resolved FROM cs_resolutions WHERE ticket_id=?", (ticket_id,)).fetchone()
    if status and status["resolved"]:
        raise Conflict("解決済みの案件を再開してから返信してください。")
    message(db, ticket_id, actor, "staff" if staff else "customer", clean)
    event(db, ticket_id, actor, "message")
    if not staff and ticket["category"] == "howto":
        faq = relevant_faq(ticket["product"], clean)
        message(db, ticket_id, "faq", "guide", faq or CLARIFY)


def require_ticket(db, ticket_id):
    row = db.execute("SELECT * FROM cs_tickets WHERE id = ?", (ticket_id,)).fetchone()
    if not row:
        raise LookupError("案件が見つかりません。")
    return row


def analyze(db, actor, ticket_id, body):
    row = require_ticket(db, ticket_id)
    faq = CATALOG[row["product"]].get(body.topic)
    if row["status"] not in {"received", "held"} or faq is None:
        raise Conflict("現在の状態では分析を更新できません。")
    if body.parent is not None:
        parent = require_ticket(db, body.parent)
        if (parent["id"] >= ticket_id or parent["product"] != row["product"]
                or parent["topic"] != body.topic or parent["category"] != body.category
                or parent["parent"] is not None):
            raise ValueError("同じ製品・分類・分野の先行案件を選択してください。")
    proposal = redact(body.proposal)
    if body.resolution == "development" and not proposal:
        raise ValueError("改善提案を入力してください。")
    status = "grouped" if body.parent else "answered" if body.resolution == "existing" else "pending"
    db.execute("""
        UPDATE cs_tickets SET category=?, topic=?, resolution=?, priority=?, impact=?, proposal=?, risk=?,
          effort=?, parent=?, status=?, faq=? WHERE id=?
    """, (body.category, body.topic, body.resolution, body.priority, body.impact, proposal, body.risk,
          body.effort, body.parent, status, faq if status == "answered" else None, ticket_id))
    if status == "answered":
        message(db, ticket_id, actor, "staff", faq)
    event(db, ticket_id, actor, status)


def decide(db, actor, ticket_id, action):
    row = require_ticket(db, ticket_id)
    if action in {"approve", "reject", "hold"}:
        if row["status"] not in {"pending", "held"}:
            raise Conflict("承認待ちまたは保留の案件を選択してください。")
        status = {"approve": "approved", "reject": "rejected", "hold": "held"}[action]
        if action == "approve":
            # A local handoff record contains only curated identifiers and approved scope.
            # Customer text and CS free text never enter this integration payload.
            db.execute("INSERT INTO cs_tasks VALUES (?, ?, ?, ?, ?)",
                       (ticket_id, row["product"], row["category"], row["topic"], status))
    else:
        previous, status = STAGES[action]
        if row["status"] != previous:
            raise Conflict("工程の順序を確認してください。")
        db.execute("UPDATE cs_tasks SET stage = ? WHERE ticket_id = ?", (status, ticket_id))
    db.execute("UPDATE cs_tickets SET status = ? WHERE id = ?", (status, ticket_id))
    event(db, ticket_id, actor, "qa_failed" if action == "qa_failed" else status)


def tickets(db, actor, staff):
    rows = db.execute("""
        SELECT t.*, parent.status AS parent_status FROM cs_tickets t
        LEFT JOIN cs_tickets parent ON t.parent = parent.id
        WHERE ? OR t.customer = ? ORDER BY t.id DESC
    """, (int(staff), actor))
    result = []
    for row in rows:
        ticket = dict(row)
        history = db.execute("SELECT status, actor, created FROM cs_events WHERE ticket_id = ? ORDER BY id DESC",
                             (row["id"],))
        if staff:
            ticket["history"] = [dict(item) for item in history]
        else:
            ticket = {key: ticket[key] for key in
                      ("id", "product", "category", "topic", "description", "status", "created", "faq", "parent_status")}
            ticket["history"] = [{"status": item["status"], "created": item["created"]} for item in history]
        messages = [dict(item) for item in db.execute("""
            SELECT author_type, content, created FROM cs_messages WHERE ticket_id=? ORDER BY id
        """, (row["id"],))]
        ticket["messages"] = messages or [{"author_type": "customer", "content": row["description"], "created": row["created"]}]
        if not messages and row["status"] != "answered":
            ticket["faq"] = None
        resolution = db.execute("SELECT resolved FROM cs_resolutions WHERE ticket_id=?", (row["id"],)).fetchone()
        ticket["resolved"] = bool(resolution["resolved"]) if resolution else False
        result.append(ticket)
    return result


def handoff(db, ticket_id):
    task = db.execute("SELECT * FROM cs_tasks WHERE ticket_id=?", (ticket_id,)).fetchone()
    if task is None:
        raise LookupError("承認済みの開発タスクが見つかりません。")
    return {**dict(task), "github": "unconnected", "automation": "unconnected",
            "release": "manual_only", "notification": "portal_only"}
