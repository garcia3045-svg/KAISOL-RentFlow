"""Tenant-scoped Legal routes. Identity checks stay server-side."""
from datetime import date, datetime
import json
from pathlib import PurePath
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import auth, document_render, legal, legal_extract, storage
from .collect_api import WORD, attachment
from .owner_documents import JST

Kind = Literal["contract", "disclosure", "special", "amendment"]
Granularity = Literal["paragraph", "clause", "character"]


class CaseData(BaseModel):
    revision: int = Field(default=0, ge=0)
    title: str = Field(min_length=1, max_length=120)
    seller: str = Field(default="", max_length=160)
    buyer: str = Field(default="", max_length=160)
    property: str = Field(default="", max_length=260)
    price: int | None = Field(default=None, ge=0, le=1000000000000)
    deposit: int | None = Field(default=None, ge=0, le=1000000000000)
    contract_date: date | None = None
    settlement_date: date | None = None
    delivery_date: date | None = None
    special: str = Field(default="", max_length=220)
    location: str = Field(default="", max_length=200)
    area: str = Field(default="", max_length=60)
    assignee: str = Field(default="", max_length=60)
    examiner: str = Field(default="", max_length=60)
    progress: Literal["準備中", "審査中", "決済待ち", "完了"] = "準備中"


class Edit(BaseModel):
    kind: Kind
    source: Literal["generate", "edit", "restore"]
    content: str = Field(default="", max_length=50000)
    expected: int | None = None
    origin: int | None = None
    reason: str = Field(min_length=1, max_length=300)


class Decision(BaseModel):
    action: Literal["submit", "changes", "approve", "finalize"]
    reason: str = Field(min_length=1, max_length=300)


class FindingDecision(BaseModel):
    action: Literal["adopt", "reject", "resolve"]
    reason: str = Field(min_length=1, max_length=300)


class Template(BaseModel):
    body: str = Field(min_length=1, max_length=10000)


class Basis(BaseModel):
    reference: str = Field(min_length=1, max_length=300)
    source: str = Field(min_length=1, max_length=300)
    condition: str = Field(min_length=1, max_length=300)
    verified: date


class Rule(BaseModel):
    kind: Literal["contract", "disclosure", "special", "amendment", "all"]
    target: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=280)
    candidate: str = Field(default="", max_length=200)
    severity: Literal["notice", "major", "expert"]
    references_law: bool = False
    basis: Basis | None = None


def problem(exc):
    return HTTPException(404 if isinstance(exc, LookupError) else 409, str(exc))


def valid_assignment(account, assignee, examiner):
    for name, roles in [(assignee, {"admin", "accountant"}), (examiner, {"approver"})]:
        if not name:
            continue
        credentials = auth.ACCOUNTS.get(name)
        if not credentials or credentials[0] != account["organization"] or credentials[1] not in roles:
            raise HTTPException(400, "同一企業の担当者と承認担当者を指定してください。")
    if assignee and assignee == examiner:
        raise HTTPException(400, "担当者と宅建士は別の利用者を指定してください。")


def case_payload(db, cid):
    result = legal.case(db, cid)
    result.update(
        versions=[dict(row) for row in db.execute("""
            SELECT id,kind,number,reason,actor,status,origin,created_at FROM legal_versions
            WHERE case_id=? ORDER BY id DESC
        """, (cid,))],
        originals=[dict(row) for row in db.execute("""
            SELECT id,kind,extension,filename,extraction,version_id,created_at FROM legal_originals
            WHERE case_id=? ORDER BY id DESC
        """, (cid,))],
        history=[dict(row) for row in db.execute("""
            SELECT * FROM legal_events WHERE case_id=? ORDER BY id DESC LIMIT 100
        """, (cid,))],
    )
    return result


def selected_version(db, cid, vid):
    row = legal.get_version(db, cid, vid)
    return {**row, "issues": legal.checks(db, cid, row)}


def routes(reader, writer, admin):
    router = APIRouter(prefix="/api/legal", tags=["Legal"])

    @router.get("/cases")
    def list_cases(account=Depends(reader)):
        with storage.connect() as db:
            return {"cases": [legal.case(db, row[0]) for row in db.execute("SELECT id FROM legal_cases ORDER BY id DESC")],
                    "kinds": legal.KINDS, "disclaimer": legal.DISCLAIMER, "limitations": legal.LIMITS,
                    "members": [{"name": name, "role": role} for name, (org, role) in auth.ACCOUNTS.items()
                                if org == account["organization"] and role in {"admin", "accountant", "approver"}]}

    @router.get("/work-queue", dependencies=[Depends(reader)])
    def work_queue():
        with storage.connect() as db:
            cases = {}
            for row in db.execute("""
                SELECT c.id, c.payload, v.kind, v.status FROM legal_cases c
                LEFT JOIN legal_versions v ON v.case_id=c.id AND v.id IN (
                    SELECT MAX(id) FROM legal_versions GROUP BY case_id, kind
                )
                ORDER BY c.id DESC
            """):
                cid = row["id"]
                if cid not in cases:
                    payload = json.loads(row["payload"])
                    cases[cid] = {key: payload[key] for key in ("title", "property", "progress",
                                  "contract_date", "settlement_date", "delivery_date")}
                    cases[cid].update(id=cid, documents=[])
                if row["kind"]:
                    cases[cid]["documents"].append({"kind": row["kind"], "status": row["status"]})
            return list(cases.values())

    @router.post("/cases")
    def save_case(body: CaseData, cid: int | None = None, account=Depends(writer)):
        valid_assignment(account, body.assignee, body.examiner)
        data = body.model_dump(mode="json", exclude={"revision"})
        if not body.title.strip():
            raise HTTPException(400, "案件名を入力してください。")
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if cid is None:
                cid = db.execute("INSERT INTO legal_cases (payload,revision) VALUES(?,1)", (legal.pack(data),)).lastrowid
            elif db.execute("UPDATE legal_cases SET payload=?,revision=revision+1 WHERE id=? AND revision=?",
                            (legal.pack(data), cid, body.revision)).rowcount != 1:
                raise HTTPException(409, "案件情報を再読み込みしてください。")
            legal.audit(db, cid, None, "case_save", account["username"], "案件情報を保存")
            return case_payload(db, cid)

    @router.get("/cases/{cid}", dependencies=[Depends(reader)])
    def read_case(cid: int):
        with storage.connect() as db:
            db.execute("BEGIN")
            try:
                return case_payload(db, cid)
            except LookupError as exc:
                raise problem(exc) from exc

    @router.get("/cases/{cid}/versions/{vid}", dependencies=[Depends(reader)])
    def read_version(cid: int, vid: int):
        with storage.connect() as db:
            db.execute("BEGIN")
            try:
                return selected_version(db, cid, vid)
            except LookupError as exc:
                raise problem(exc) from exc

    @router.post("/cases/{cid}/versions")
    def edit(cid: int, body: Edit, account=Depends(writer)):
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                content = body.content
                if body.source == "generate":
                    content = legal.render_template(db, body.kind, legal.case(db, cid))
                elif body.source == "restore":
                    original = legal.get_version(db, cid, body.origin)
                    if original["kind"] != body.kind:
                        raise legal.Conflict("同じ種類の書類を選択してください。")
                    content = original["content"]
                vid = legal.version(db, cid, body.kind, content, body.reason, account["username"], body.expected,
                                    origin=body.origin if body.source == "restore" else body.expected,
                                    inherit_standard=body.source == "edit")
                return selected_version(db, cid, vid)
            except (legal.Conflict, LookupError) as exc:
                raise problem(exc) from exc

    @router.post("/cases/{cid}/versions/{vid}/decision")
    def decide(cid: int, vid: int, body: Decision, account=Depends(reader)):
        if account["role"] not in ({"admin", "accountant"} if body.action in {"submit", "finalize"} else {"approver"}):
            raise HTTPException(403, "この承認操作の権限がありません。")
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                legal.transition(db, cid, vid, body.action, account["username"], body.reason)
                return selected_version(db, cid, vid)
            except (legal.Conflict, LookupError) as exc:
                raise problem(exc) from exc

    @router.post("/cases/{cid}/versions/{vid}/findings/{finding_id}")
    def finding_action(cid: int, vid: int, finding_id: str, body: FindingDecision, account=Depends(reader)):
        if account["role"] not in ({"approver"} if body.action == "resolve" else {"admin", "accountant"}):
            raise HTTPException(403, "この指摘操作の権限がありません。")
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = legal.get_version(db, cid, vid)
                if row["status"] in {"approved", "finalized"}:
                    raise legal.Conflict("承認済みの版を変更するには新しい版を作成してください。")
                if body.action == "resolve" and legal.case(db, cid)["examiner"] != account["username"]:
                    raise HTTPException(403, "案件に割り当てられた宅建士が確認してください。")
                item = next((item for item in legal.checks(db, cid, row) if item["id"] == finding_id), None)
                if not item or not body.reason.strip():
                    raise legal.Conflict("現在の指摘と確認理由を指定してください。")
                if body.action == "adopt":
                    if not item["candidate"]:
                        raise legal.Conflict("直接編集して新しい版で確認してください。")
                    label = item["target"]
                    lines = row["content"].splitlines()
                    indexes = [index for index, line in enumerate(lines)
                               if line.split("：", 1)[0].split(":", 1)[0].strip() == label]
                    if item["code"] == "company":
                        lines.append(item["candidate"])
                    elif indexes:
                        lines[indexes[0]] = item["candidate"]
                    else:
                        lines.append(item["candidate"])
                    new = legal.version(db, cid, row["kind"], "\n".join(lines), body.reason, account["username"], vid,
                                        origin=vid, inherit_standard=True)
                else:
                    new = vid
                db.execute("""
                    INSERT INTO legal_findings VALUES(?,?,?,?,?) ON CONFLICT(version_id,finding)
                    DO UPDATE SET status=excluded.status,reason=excluded.reason,actor=excluded.actor
                """, (vid, finding_id, {"adopt": "adopted", "reject": "rejected", "resolve": "resolved"}[body.action],
                      body.reason, account["username"]))
                legal.audit(db, cid, vid, "finding_" + body.action, account["username"], body.reason)
                return selected_version(db, cid, new)
            except (legal.Conflict, LookupError) as exc:
                raise problem(exc) from exc

    @router.post("/cases/{cid}/originals")
    async def import_original(cid: int, kind: Kind, file: UploadFile, account=Depends(writer)):
        filename = (file.filename or "original").replace("\\", "/").split("/")[-1][:180]
        extension = PurePath(filename).suffix.lower().removeprefix(".")
        raw = await file.read(2_000_001)
        if extension not in {"docx", "pdf"} or not raw or len(raw) > 2_000_000:
            raise HTTPException(400, "2MB以内のDOCXまたはPDFを指定してください。")
        if (extension == "pdf" and not raw.startswith(b"%PDF-")) or (extension == "docx" and not raw.startswith(b"PK\x03\x04")):
            raise HTTPException(400, "拡張子と原本の形式を確認してください。")
        text, extraction = await run_in_threadpool(legal_extract.extract, raw, extension)
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                legal.case(db, cid)
                latest = legal.latest(db, cid, kind)
                version_id = legal.version(db, cid, kind, text, f"外部原本から抽出: {filename}",
                                           account["username"], latest["id"] if latest else None) if text else None
                db.execute("""
                    INSERT INTO legal_originals (case_id,kind,extension,filename,raw,extraction,version_id)
                    VALUES(?,?,?,?,?,?,?)
                """, (cid, kind, extension, filename, raw, extraction, version_id))
                legal.audit(db, cid, version_id, "original", account["username"], extraction)
                return case_payload(db, cid)
            except (legal.Conflict, LookupError) as exc:
                raise problem(exc) from exc

    @router.get("/cases/{cid}/originals/{oid}/download", dependencies=[Depends(reader)])
    def original(cid: int, oid: int):
        with storage.connect() as db:
            row = db.execute("SELECT extension,raw FROM legal_originals WHERE id=? AND case_id=?", (oid, cid)).fetchone()
        if not row:
            raise HTTPException(404, "案件内の原本が見つかりません。")
        return attachment(row["raw"], WORD if row["extension"] == "docx" else "application/pdf",
                          f"legal-original-{oid}.{row['extension']}")

    def read_diff(cid, before, after, unit):
        with storage.connect() as db:
            db.execute("BEGIN")
            try:
                left, right = legal.get_version(db, cid, before), legal.get_version(db, cid, after)
                if left["kind"] != right["kind"]:
                    raise legal.Conflict("同じ書類種別の版を指定してください。")
            except (legal.Conflict, LookupError) as exc:
                raise problem(exc) from exc
        return legal.formatting_diff(left["content"], right["content"], unit)

    @router.get("/cases/{cid}/diff", dependencies=[Depends(reader)])
    def diff(cid: int, before: int, after: int, unit: Granularity = "paragraph"):
        return {"changes": read_diff(cid, before, after, unit), "limitations": legal.LIMITS}

    @router.get("/cases/{cid}/diff.pdf", dependencies=[Depends(reader)])
    def diff_pdf(cid: int, before: int, after: int, unit: Granularity = "paragraph"):
        changes = read_diff(cid, before, after, unit)
        lines = [legal.DISCLAIMER, legal.LIMITS]
        for change in changes:
            if change["kind"] == "equal":
                continue
            if change["before"]:
                lines.extend(["削除・変更前", change["before"]])
            if change["after"]:
                lines.extend(["追加・変更後", change["after"]])
        return attachment(document_render.pdf([("変更差分レポート", lines, None)]),
                          "application/pdf", f"legal-diff-{before}-{after}.pdf")

    @router.get("/cases/{cid}/versions/{vid}/download.{extension}", dependencies=[Depends(reader)])
    def document(cid: int, vid: int, extension: Literal["pdf", "docx"]):
        with storage.connect() as db:
            try:
                row = legal.get_version(db, cid, vid)
            except LookupError as exc:
                raise problem(exc) from exc
            history = db.execute("""
                SELECT e.action,e.actor,e.detail,e.created_at,v.number FROM legal_events e
                JOIN legal_versions v ON v.id=e.version_id
                WHERE e.case_id=? AND v.kind=? AND v.number<=? ORDER BY e.id
            """, (cid, row["kind"], row["number"])).fetchall()
        lines = [legal.DISCLAIMER, f'版 {row["number"]} · {row["status"]}', *row["content"].splitlines()]
        title = legal.KINDS[row["kind"]]
        if extension == "docx":
            lines.extend(["", "変更・承認履歴"])
            lines.extend(f'版 {item["number"]} · {item["created_at"]} UTC · {item["actor"]} · {item["action"]} · {item["detail"]}'
                         for item in history)
            output, mime = document_render.word(title, lines), WORD
        else:
            output, mime = document_render.pdf([(title, lines, None)]), "application/pdf"
        return attachment(output, mime, f"legal-{cid}-{vid}.{extension}")

    @router.get("/settings", dependencies=[Depends(admin)])
    def settings():
        import json
        with storage.connect() as db:
            return {"templates": {kind: legal.template(db, kind) for kind in legal.KINDS},
                    "rules": [dict(id=row["id"], **json.loads(row["payload"])) for row in db.execute("SELECT * FROM legal_rules")],
                    "history": [dict(row) for row in db.execute("""
                        SELECT * FROM legal_events WHERE case_id IS NULL ORDER BY id DESC LIMIT 50
                    """)]}

    @router.post("/templates/{kind}")
    def save_template(kind: Kind, body: Template, account=Depends(admin)):
        try:
            legal.validate_template(body.body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = legal.template(db, kind)
            db.execute("INSERT INTO legal_templates VALUES(?,?) ON CONFLICT(kind) DO UPDATE SET body=excluded.body", (kind, body.body))
            legal.audit(db, None, None, "template", account["username"], legal.pack({"kind": kind, "previous": previous, "current": body.body}))
        return settings()

    @router.post("/rules")
    def save_rule(body: Rule, rule_id: int | None = None, account=Depends(admin)):
        if body.references_law and (not body.basis or body.severity != "expert"):
            raise HTTPException(400, "法令参照は出典・適用条件・確認日を記入し、専門家確認に設定してください。")
        if body.basis and body.basis.verified > datetime.now(JST).date():
            raise HTTPException(400, "確認日は今日以前を指定してください。")
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            payload = legal.pack(body.model_dump(mode="json"))
            if rule_id is None:
                rule_id = db.execute("INSERT INTO legal_rules(payload) VALUES(?)", (payload,)).lastrowid
            elif db.execute("UPDATE legal_rules SET payload=? WHERE id=?", (payload, rule_id)).rowcount != 1:
                raise HTTPException(404, "審査ルールが見つかりません。")
            legal.audit(db, None, None, "rule", account["username"], f"{rule_id}: {payload}")
        return settings()

    return router
