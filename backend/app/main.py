"""Fictional demonstration API and local monthly ledger."""
from contextlib import asynccontextmanager
from typing import Literal

from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from .core import CSV_COLUMNS, parse_payments_csv, reconcile
from .demo import TENANTS, PAYMENTS, PROPERTIES
from . import exports, storage, workflow
import csv
import io

@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_in_threadpool(storage.initialize)
    yield


app = FastAPI(title="KAISOL RentFlow Demo API", version="0.2.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_credentials=False, allow_methods=["GET", "POST"], allow_headers=["Content-Type"])

@app.get("/api/health")
def health():
    return {"status": "ok", "mode": "fictional-demo"}

@app.get("/api/demo")
def demo():
    return reconcile(TENANTS, PAYMENTS, PROPERTIES, "2026-11-30")

@app.post("/api/reconcile-csv")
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

@app.get("/api/demo/delinquents.csv")
def delinquents_csv():
    result = reconcile(TENANTS, PAYMENTS, PROPERTIES, "2026-11-30")
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["物件", "部屋", "契約者", "電話番号", "請求額", "入金額", "未回収額", "期限"])
    for row in result["delinquents"]:
        writer.writerow([row["property_name"], row["room"], row["name"], row["phone"],
                         row["expected"], row["paid"], row["balance"], row["due_date"]])
    return Response("\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="delinquents-demo.csv"'})


def check_month(month: str):
    if month not in storage.MONTHS:
        raise HTTPException(404, "対象月が見つかりません。")


@app.get("/api/months")
def months():
    return {"months": storage.MONTHS}


@app.get("/api/months/{month}")
def monthly_ledger(month: str):
    check_month(month)
    return storage.snapshot(month)


@app.post("/api/months/{month}/imports")
async def import_month(
    month: str, file: UploadFile = File(...), column_names: list[str] | None = Form(None),
):
    check_month(month)
    filename = (file.filename or "").replace("\\", "/").split("/")[-1][:200]
    payments = []
    error = ""
    try:
        if not filename.lower().endswith(".csv"):
            raise ValueError("CSVファイルを選択してください。")
        headers = CSV_COLUMNS if column_names is None else tuple(name.strip() for name in column_names)
        if any(not name or len(name) > 100 for name in headers):
            raise ValueError("列名は1〜100文字で指定してください。")
        payments = parse_payments_csv(await file.read(2_000_001), headers)
        if not payments:
            raise ValueError("CSVに取引がありません。")
        if any(payment.date[:7] != month for payment in payments):
            raise ValueError("対象月以外の取引を含んでいます。対象月ごとにCSVを分けてください。")
    except csv.Error:
        error = "CSVの構造または項目の長さが無効です。"
    except ValueError as exc:
        error = str(exc)

    status, detail = await run_in_threadpool(storage.record_import, month, filename, payments, error)
    if status != "accepted":
        raise HTTPException(400 if error else 409, detail)
    return await run_in_threadpool(storage.snapshot, month)


@app.get("/api/months/{month}/statements.{extension}")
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


class DemoAction(BaseModel):
    actor: Literal["demo-accounting", "demo-reviewer"]


class StatementAction(DemoAction):
    action: Literal["submit", "approve", "finalize"]
    revisions: dict[str, str] = Field(min_length=1, max_length=100)


class ContactAction(DemoAction):
    contacted: bool


@app.post("/api/months/{month}/statement-actions")
def statement_action(month: str, body: StatementAction):
    check_month(month)
    try:
        return storage.change_statements(month, body.action, body.actor, body.revisions)
    except workflow.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/months/{month}/contacts/{unit_id}")
def contact_action(month: str, unit_id: str, body: ContactAction):
    check_month(month)
    try:
        return storage.record_contact(month, unit_id, body.actor, body.contacted)
    except workflow.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
