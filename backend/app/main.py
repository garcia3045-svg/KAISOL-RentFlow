"""Fictional demonstration API and local monthly ledger."""
from contextlib import asynccontextmanager
from typing import Literal

from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.exceptions import RequestValidationError
from .core import CSV_COLUMNS, parse_payments_csv, reconcile
from .spreadsheet import csv_cell
from .demo import TENANTS, PAYMENTS, PROPERTIES
from . import auth, bank_import, collect_api, customer_success as cs, demo_report, exchange, exports, legal_api, master_api, owner_documents as documents, owner_output, sales, storage, workflow
from datetime import date
import csv
import os
import io
from time import perf_counter

@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_in_threadpool(auth.initialize)
    for organization in {value[0] for value in auth.ACCOUNTS.values()}:
        context = storage.organization.set(organization)
        try:
            await run_in_threadpool(storage.initialize)
        finally:
            storage.organization.reset(context)
    yield


app = FastAPI(title="KAISOL RentFlow Demo API", version="0.2.0", lifespan=lifespan)
@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError):
    return JSONResponse({"detail": "入力内容を確認してください。"}, status_code=422)


@app.middleware("http")
async def workspace(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/"):
        if request.method not in {"GET", "HEAD", "OPTIONS"} and (
            request.headers.get("X-RentFlow-Request") != "1"
            or request.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            return JSONResponse({"detail": "この操作はアプリから実行してください。"}, 403)
        if path not in {"/api/auth/login", "/api/health"}:
            account = await run_in_threadpool(auth.session, request.cookies.get(auth.COOKIE))
            if account is None:
                return JSONResponse({"detail": "ログインしてください。"}, 401)
            request.state.account = account
            token = storage.organization.set(account["organization"])
            try:
                started = perf_counter()
                response = await call_next(request)
                elapsed_ms = (perf_counter() - started) * 1000
                route = getattr(request.scope.get("route"), "path", None)
                if (request.method != "GET" or response.status_code == 403
                        or path.endswith((".pdf", ".xlsx", ".csv", ".zip"))):
                    await run_in_threadpool(auth.activity, account["username"], account["organization"],
                                            f"{request.method} {route or 'unknown'}", response.status_code)
                if (sales.realistic_mode() and route and
                        (group := demo_report.section(path, request.method))):
                    with storage.connect() as db:
                        demo_report.record(db, group, route, response.status_code, elapsed_ms,
                                           int(response.headers.get("X-RentFlow-Document-Count", "0")))
            finally:
                storage.organization.reset(token)
            response.headers["Cache-Control"] = "no-store"
            return response
    response = await call_next(request)
    if os.environ.get("RENTFLOW_STATIC_DIR") and not path.startswith("/api/"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def roles(*allowed):
    def check(request: Request):
        account = request.state.account
        if account["role"] not in allowed:
            raise HTTPException(403, "この操作を行う権限がありません。")
        return account
    return check


ledger_reader = roles("admin", "accountant", "approver", "viewer")
ledger_writer = roles("admin", "accountant")
any_account = roles("admin", "accountant", "approver", "viewer", "support")
admin_account = roles("admin")


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


@app.post("/api/auth/login")
def login(body: Credentials, request: Request, response: Response):
    status, account, token = auth.login(body.username.strip().lower(), body.password)
    if status != 200:
        raise HTTPException(status, "しばらく待って再試行してください。" if status == 429
                            else "ユーザー名またはパスワードが正しくありません。")
    auth.revoke(request.cookies.get(auth.COOKIE))
    response.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_SECONDS, httponly=True, samesite="strict",
                        secure=os.environ.get("RENTFLOW_INSECURE_LOCAL") != "1")
    response.headers["Cache-Control"] = "no-store"
    return account


@app.get("/api/auth/me")
def me(account=Depends(any_account)):
    return account


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    auth.revoke(request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE)
    return {"logged_out": True}


@app.get("/api/auth/activity")
def activity(account=Depends(admin_account)):
    return auth.history(account["organization"])


@app.get("/api/health")
def health():
    return {"status": "ok", "mode": "fictional-demo"}

@app.get("/api/demo", dependencies=[Depends(ledger_reader)])
def demo():
    return reconcile(TENANTS, PAYMENTS, PROPERTIES, "2026-11-30")

@app.post("/api/reconcile-csv", dependencies=[Depends(ledger_reader)])
async def reconcile_csv(file: UploadFile = File(...)):
    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(400, "Only CSV files are supported in this phase")
    try:
        raw = await file.read(2_000_001)
        payments = parse_payments_csv(raw)
        return reconcile(TENANTS, payments, PROPERTIES, "2026-11-30")
    except csv.Error as exc:
        raise HTTPException(400, "Invalid CSV structure or field length") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

@app.get("/api/demo/delinquents.csv", dependencies=[Depends(ledger_reader)])
def delinquents_csv():
    result = reconcile(TENANTS, PAYMENTS, PROPERTIES, "2026-11-30")
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["物件", "部屋", "契約者", "電話番号", "請求額", "入金額", "未回収額", "期限"])
    for row in result["delinquents"]:
        writer.writerow(map(csv_cell, [row["property_name"], row["room"], row["name"], row["phone"],
                         row["expected"], row["paid"], row["balance"], row["due_date"]]))
    return Response("\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="delinquents-demo.csv"'})


def check_month(month: str):
    if month not in sales.months():
        raise HTTPException(404, "対象月が見つかりません。")


@app.get("/api/months", dependencies=[Depends(ledger_reader)])
def months():
    return {"months": sales.months(), "sales_date": sales.demo_date(), "realistic": sales.realistic_mode()}


@app.get("/api/months/{month}", dependencies=[Depends(ledger_reader)])
def monthly_ledger(month: str):
    check_month(month)
    return storage.snapshot(month)


async def read_bank_file(month, file, column_names):
    filename = (file.filename or "").replace("\\", "/").split("/")[-1][:200]
    payments = []
    error = ""
    try:
        headers = None if column_names is None else tuple(name.strip() for name in column_names)
        if headers is not None and any(not name or len(name) > 100 for name in headers):
            raise ValueError("列名は1〜100文字で指定してください。")
        raw = await file.read(2_000_001)
        payments = await run_in_threadpool(bank_import.read, filename, raw, headers)
        if not payments:
            raise ValueError("明細に取引がありません。")
        if any(payment.date[:7] != month for payment in payments):
            raise ValueError("対象月以外の取引を含んでいます。対象月ごとにファイルを分けてください。")
    except csv.Error:
        error = "CSVの構造または項目の長さが無効です。"
    except ValueError as exc:
        error = str(exc)
    return filename, payments, error


@app.post("/api/months/{month}/import-preview", dependencies=[Depends(ledger_writer)])
async def preview_month(month: str, file: UploadFile = File(...), column_names: list[str] | None = Form(None)):
    check_month(month)
    filename, payments, error = await read_bank_file(month, file, column_names)
    if error:
        raise HTTPException(400, error)
    return await run_in_threadpool(storage.preview_import, month, filename, payments)


@app.post("/api/months/{month}/imports")
async def import_month(
    month: str, file: UploadFile = File(...), column_names: list[str] | None = Form(None),
    preview_token: str | None = Form(None, max_length=64),
    account=Depends(ledger_writer),
):
    check_month(month)
    filename, payments, error = await read_bank_file(month, file, column_names)
    status, detail = await run_in_threadpool(
        storage.record_import, month, filename, payments, error, actor=account["username"],
        source="xlsx" if filename.lower().endswith(".xlsx") else "csv", preview_token=preview_token,
    )
    if status != "accepted":
        raise HTTPException(400 if error else 409, detail)
    return await run_in_threadpool(storage.snapshot, month)


@app.get("/api/months/{month}/statements.{extension}", dependencies=[Depends(ledger_reader)])
def export_statements(month: str, extension: str):
    check_month(month)
    formats = {
        "pdf": (exports.pdf, "application/pdf"),
        "xlsx": (exports.excel, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    }
    if extension not in formats:
        raise HTTPException(404, "出力形式が見つかりません。")
    with storage.connect() as db:
        statements = workflow.finalized(db, month)
    if not statements:
        raise HTTPException(409, "対象月に確定済みの明細がありません。")
    render, media_type = formats[extension]
    return Response(
        render(month, statements),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="owner-statements-{month}.{extension}"'},
    )


class StatementAction(BaseModel):
    action: Literal["submit", "approve", "finalize"]
    revisions: dict[str, str] = Field(min_length=1, max_length=100)
    versions: dict[str, int] | None = Field(default=None, max_length=100)


class ContactAction(BaseModel):
    contacted: bool
    next_date: date | None = None
    note: str | None = Field(default=None, max_length=500)
    version: int | None = Field(default=None, ge=0)


@app.post("/api/months/{month}/statement-actions")
def statement_action(month: str, body: StatementAction, account=Depends(ledger_reader)):
    allowed = {"admin", "accountant"} if body.action == "submit" else {"admin", "approver"}
    if account["role"] not in allowed:
        raise HTTPException(403, "この明細操作を行う権限がありません。")
    check_month(month)
    try:
        return storage.change_statements(month, body.action, account["username"], body.revisions, body.versions)
    except workflow.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/months/{month}/contacts/{unit_id}")
def contact_action(month: str, unit_id: str, body: ContactAction, account=Depends(ledger_writer)):
    check_month(month)
    try:
        return storage.record_contact(month, unit_id, account["username"], body.contacted,
                                      body.note, body.next_date.isoformat() if body.next_date else None, body.version)
    except workflow.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc


class PaperEntry(BaseModel):
    # The same validated fields can be populated by future OCR and reviewed by a person.
    reference: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9._-]+$")
    unit_id: str = Field(min_length=1, max_length=50)
    received: date
    amount: int = Field(gt=0, le=100_000_000, strict=True)


@app.get("/api/months/{month}/paper-candidates", dependencies=[Depends(ledger_writer)])
def paper_candidates(month: str, q: str = ""):
    check_month(month)
    return storage.candidate_units(month, q.strip()[:100])


@app.post("/api/months/{month}/paper-entries")
def paper_entry(month: str, body: PaperEntry, account=Depends(ledger_writer)):
    check_month(month)
    received = body.received.isoformat()
    try:
        if received[:7] != month:
            raise ValueError("対象月の入金日を入力してください。")
        payment = storage.paper_payment(month, body.unit_id, body.reference, received, body.amount)
    except ValueError as exc:
        storage.record_import(month, body.reference, [], str(exc), actor=account["username"], source="paper")
        raise HTTPException(400, str(exc)) from exc
    status, detail = storage.record_import(month, body.reference, [payment], actor=account["username"], source="paper")
    if status != "accepted":
        raise HTTPException(409, detail)
    return storage.snapshot(month)


@app.get("/api/support/catalog")
def support_catalog():
    return {"products": cs.CATALOG, "ai": "unconnected", "mode": "curated_faq"}


@app.get("/api/support/tickets")
def support_tickets(account=Depends(any_account)):
    with storage.connect() as db:
        return cs.tickets(db, account["username"], staff=account["role"] in {"admin", "support"})


@app.post("/api/support/tickets", status_code=201)
def open_ticket(body: cs.Intake, account=Depends(any_account)):
    with storage.connect() as db:
        try:
            cs.intake(db, account["username"], body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    return support_tickets(account)


def support_change(account, operation, *args):
    with storage.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            operation(db, account["username"], *args)
        except cs.Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    return support_tickets(account)


@app.post("/api/support/tickets/{ticket_id}/analysis")
def analyze_ticket(ticket_id: int, body: cs.Analysis, account=Depends(roles("support"))):
    return support_change(account, cs.analyze, ticket_id, body)


@app.post("/api/support/tickets/{ticket_id}/decision")
def decide_ticket(ticket_id: int, body: cs.Decision, account=Depends(admin_account)):
    return support_change(account, cs.decide, ticket_id, body.action)


@app.get("/api/support/tickets/{ticket_id}/handoff")
def task_handoff(ticket_id: int, account=Depends(roles("admin", "support"))):
    with storage.connect() as db:
        try:
            return cs.handoff(db, ticket_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc


@app.get("/api/months/{month}/sample.csv", dependencies=[Depends(ledger_reader)])
def sample_csv(month: str):
    check_month(month)
    return Response(sales.sample_csv(month), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="rentflow-sample-{month}.csv"'})


class ReviewAction(BaseModel):
    payment_id: str = Field(min_length=1, max_length=512)
    version: int = Field(ge=0)
    action: Literal["matched", "held", "excluded", "pending"]
    unit_id: str | None = Field(default=None, max_length=100)
    reason: str = Field(min_length=1, max_length=500)
    register_alias: bool = False


@app.post("/api/months/{month}/payment-review")
def payment_review(month: str, body: ReviewAction, account=Depends(ledger_writer)):
    check_month(month)
    try:
        return storage.review_payment(month, account["username"], body)
    except workflow.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc


class TicketMessage(BaseModel):
    staff_view: bool = False
    content: str | None = Field(default=None, max_length=1000)
    resolved: bool | None = None


@app.post("/api/support/tickets/{ticket_id}/conversation")
def ticket_conversation(ticket_id: int, body: TicketMessage, account=Depends(any_account)):
    staff = body.staff_view and account["role"] in {"support", "admin"}
    if body.staff_view and not staff:
        raise HTTPException(403, "管理画面の権限がありません。")
    with storage.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            cs.converse(db, account["username"], ticket_id, staff, content=body.content, resolved=body.resolved)
        except cs.Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    return support_tickets(account)


@app.get("/api/months/{month}/operations-sample.csv", dependencies=[Depends(ledger_reader)])
def operations_sample(month: str):
    check_month(month)
    if not sales.demo_date():
        raise HTTPException(404, "営業デモで利用できます。")
    return Response(sales.operations_csv(month), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="rentflow-operations-{month}.csv"'})


class CompanyProfile(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    address: str = Field(max_length=180)
    phone: str = Field(max_length=50)
    email: str = Field(max_length=100)
    color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    show_rooms: bool = True
    notes: str = Field(max_length=500)
    logo: str | None = Field(default=None, max_length=400000)


class FeeRule(BaseModel):
    kind: Literal["rate", "fixed"]
    value: int = Field(ge=0, le=100_000_000, strict=True)


class FinanceItem(BaseModel):
    kind: Literal["repair", "cleaning", "income", "deduction"]
    name: str = Field(min_length=1, max_length=70)
    amount: int = Field(ge=1, le=100_000_000, strict=True)
    reason: str = Field(min_length=1, max_length=160)


class StatementRule(BaseModel):
    scope: Literal["owner", "property"]
    target: str = Field(min_length=1, max_length=100)
    fee: FeeRule | None = None
    items: list[FinanceItem] = Field(default_factory=list, max_length=24)


class Recipient(BaseModel):
    address: str = Field(max_length=100)


def document_error(exc):
    return HTTPException(404 if isinstance(exc, LookupError) else 409, str(exc))


@app.get("/api/owner-document-settings")
def document_settings(account=Depends(admin_account)):
    with storage.connect() as db:
        history = [dict(row) for row in db.execute("""
            SELECT id, kind, target, actor, created_at
            FROM document_audit ORDER BY id DESC LIMIT 50
        """)]
        return {"company": documents.profile(db), "history": history}


@app.post("/api/owner-document-settings")
def update_document_settings(body: CompanyProfile, account=Depends(admin_account)):
    from base64 import b64decode, b64encode
    from binascii import Error
    from io import BytesIO
    from PIL import Image, UnidentifiedImageError

    values = body.model_dump()
    values["name"] = " ".join(body.name.split())
    if not values["name"]:
        raise HTTPException(400, "会社名を入力してください。")
    if body.logo:
        try:
            raw = b64decode(body.logo, validate=True)
            with Image.open(BytesIO(raw), formats=("PNG", "JPEG")) as image:
                if image.width * image.height > 2_000_000:
                    raise ValueError("画像の解像度が上限を超えています。")
                image.thumbnail((480, 480))
                output = BytesIO()
                clean = image.convert("RGBA")
                clean.info.clear()
                clean.save(output, format="PNG", optimize=True)
                if output.tell() > 300000:
                    raise ValueError("画像のサイズが上限を超えています。")
                values["logo"] = b64encode(output.getvalue()).decode()
        except (ValueError, Error, OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
            raise HTTPException(400, "会社ロゴは有効なPNGまたはJPEGを選択してください。") from exc
    with storage.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        documents.save_profile(db, account["username"], values)
    return document_settings(account)


@app.get("/api/owner-document-settings/audit/{event_id}")
def document_audit_detail(event_id: int, account=Depends(admin_account)):
    import json
    with storage.connect() as db:
        row = db.execute("SELECT * FROM document_audit WHERE id=?", (event_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "履歴が見つかりません。")
    return {**dict(row), "previous": json.loads(row["previous"]), "current": json.loads(row["current"])}


@app.get("/api/months/{month}/document-rules")
def document_rules(month: str, account=Depends(admin_account)):
    check_month(month)
    with storage.connect() as db:
        return [{"scope": scope, "target": target, **value}
                for (scope, target), value in documents.rules(db, month).items()]


@app.post("/api/months/{month}/document-rules")
def update_document_rule(month: str, body: StatementRule, account=Depends(admin_account)):
    check_month(month)
    if body.fee and body.fee.kind == "rate" and body.fee.value > 10000:
        raise HTTPException(400, "定率の管理手数料は0〜100%で指定してください。")
    if body.scope == "owner" and body.items:
        raise HTTPException(400, "収支項目は物件ごとに入力してください。")
    if any(not item.name.strip() or not item.reason.strip() for item in body.items):
        raise HTTPException(400, "項目名と理由を入力してください。")
    with storage.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        sql = "SELECT id FROM owners WHERE id=?" if body.scope == "owner" else "SELECT id FROM properties WHERE id=?"
        if not db.execute(sql, (body.target,)).fetchone():
            raise HTTPException(404, "対象が見つかりません。")
        before = storage.read_snapshot(db, month)
        affected = [row for row in before["statements"] if
                    (row["property_id"] if body.scope == "property" else row["owner_id"]) == body.target]
        if affected and all(row["status"] == "finalized" for row in affected):
            raise HTTPException(409, "対象は確定済みです。未確定の年月を選択してください。")
        previous = documents.rules(db, month).get((body.scope, body.target))
        value = {"fee": body.fee.model_dump() if body.fee else None,
                 "items": [item.model_dump() for item in body.items]}
        if value["fee"] is None and not value["items"]:
            db.execute("DELETE FROM statement_rules WHERE month=? AND scope=? AND target=?",
                       (month, body.scope, body.target))
        else:
            db.execute("""
                INSERT INTO statement_rules VALUES (?, ?, ?, ?)
                ON CONFLICT(month, scope, target) DO UPDATE SET payload=excluded.payload
            """, (month, body.scope, body.target, documents.encode(value)))
        event = documents.log(db, "finance", f"{month}/{body.scope}/{body.target}",
                              account["username"], previous, value)
        try:
            workflow.invalidate(db, storage.read_snapshot(db, month), event, reason="finance", actor=account["username"])
        except workflow.Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
    return storage.snapshot(month)


@app.get("/api/months/{month}/owner-documents")
def owner_document_catalog(month: str, account=Depends(ledger_reader)):
    check_month(month)
    with storage.connect() as db:
        db.execute("BEGIN")
        return documents.catalog(db, month)


@app.post("/api/months/{month}/owner-documents/{owner_id}/recipient")
def update_owner_recipient(month: str, owner_id: str, body: Recipient, account=Depends(admin_account)):
    import re
    check_month(month)
    address = body.address.strip()
    if address and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", address):
        raise HTTPException(400, "メールアドレスの形式を確認してください。")
    with storage.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM owners WHERE id=?", (owner_id,)).fetchone():
            raise HTTPException(404, "オーナーが見つかりません。")
        previous = db.execute("SELECT address FROM owner_recipients WHERE owner_id=?", (owner_id,)).fetchone()
        db.execute("""
            INSERT INTO owner_recipients VALUES (?, ?)
            ON CONFLICT(owner_id) DO UPDATE SET address=excluded.address
        """, (owner_id, address))
        if not previous or previous[0] != address:
            db.execute("DELETE FROM document_preparation WHERE owner_id=?", (owner_id,))
        documents.log(db, "recipient", owner_id, account["username"], previous[0] if previous else None, address)
    return owner_document_catalog(month, account)


@app.post("/api/months/{month}/owner-documents/{owner_id}/prepare")
def prepare_owner_document(month: str, owner_id: str, account=Depends(ledger_writer)):
    check_month(month)
    with storage.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            documents.prepare(db, account["organization"], month, owner_id, account["username"])
        except (documents.DocumentError, LookupError) as exc:
            raise document_error(exc) from exc
    return owner_document_catalog(month, account)


@app.get("/api/months/{month}/owner-documents/{owner_id}/preview")
def preview_owner_document(month: str, owner_id: str, account=Depends(ledger_reader)):
    check_month(month)
    with storage.connect() as db:
        db.execute("BEGIN")
        try:
            return documents.load(db, account["organization"], month, owner_id)
        except (documents.DocumentError, LookupError) as exc:
            raise document_error(exc) from exc


@app.get("/api/months/{month}/owner-documents/{owner_id}/download.{extension}")
def download_owner_document(month: str, owner_id: str, extension: str, account=Depends(ledger_reader)):
    if extension not in owner_output.RENDERS:
        raise HTTPException(404, "形式が見つかりません。")
    document = preview_owner_document(month, owner_id, account)
    render, media = owner_output.RENDERS[extension]
    return Response(render(document), media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{owner_output.file_name(document, extension)}"',
        "X-RentFlow-Document-Count": "1",
    })


@app.get("/api/months/{month}/owner-documents/batch/{extension}.zip")
def download_owner_batch(
    month: str, extension: str, owner: list[str] | None = Query(None), account=Depends(ledger_reader),
):
    check_month(month)
    if extension not in owner_output.RENDERS:
        raise HTTPException(404, "形式が見つかりません。")
    with storage.connect() as db:
        db.execute("BEGIN")
        selected = list(dict.fromkeys(owner)) if owner else [
            row["id"] for row in documents.catalog(db, month) if row["ready"]
        ]
        if not selected or len(selected) > 100:
            raise HTTPException(409, "発行可能なオーナーを1〜100名選択してください。")
        try:
            payload = [documents.load(db, account["organization"], month, oid) for oid in selected]
        except (documents.DocumentError, LookupError) as exc:
            raise document_error(exc) from exc
    return Response(owner_output.package(payload, extension), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="rentflow-owners-{month}-{extension}.zip"',
        "X-RentFlow-Document-Count": str(len(payload)),
    })


@app.get("/api/exchange/{dataset}.{extension}", dependencies=[Depends(admin_account)])
def canonical_exchange(dataset: Literal["properties", "units", "owners", "receivables"],
                       extension: Literal["csv", "xlsx"]):
    with storage.connect() as db:
        data = exchange.export(db, dataset, extension)
    media = "text/csv; charset=utf-8" if extension == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="rentflow-{dataset}.{extension}"'})


@app.get("/api/aoba/report/{month}", dependencies=[Depends(ledger_reader)])
def aoba_report(month: str):
    if not sales.realistic_mode():
        raise HTTPException(404, "青葉デモ専用です。")
    check_month(month)
    with storage.connect() as db:
        db.execute("BEGIN")
        return demo_report.summarize(db, month, storage.read_snapshot(db, month))


app.include_router(master_api.routes(admin_account))
app.include_router(collect_api.routes(ledger_reader, ledger_writer, admin_account))
app.include_router(legal_api.routes(ledger_reader, ledger_writer, admin_account))

if static_dir := os.environ.get("RENTFLOW_STATIC_DIR"):
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="sales-dashboard")
