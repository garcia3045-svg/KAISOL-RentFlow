"""Authenticated RentFlow Collect API."""
from base64 import b64decode
import csv
from datetime import date
from io import BytesIO, StringIO
import json
from string import Formatter
from typing import Literal
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from . import collect, document_render, sales, storage
from .spreadsheet import csv_cell

Stage = Literal["first", "again", "manual"]
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class Contact(BaseModel):
    numbers: list[str] = Field(max_length=4)
    address: str = Field(max_length=250)


class Settings(BaseModel):
    deadline_month: str = Field(pattern=r"^\d{4}-\d{2}$")
    deadline: date
    bank: str = Field(min_length=1, max_length=300)
    sms: dict[Stage, str] = Field(min_length=3, max_length=3)
    letter: dict[Stage, str] = Field(min_length=3, max_length=3)


class SMS(BaseModel):
    stage: Stage
    targets: list[str] | None = Field(default=None, min_length=1, max_length=300)
    token: str = Field(default="", max_length=64)


class LetterState(BaseModel):
    state: Literal["printed", "mailed"]
    token: str = Field(min_length=64, max_length=64)


def validate_month(month):
    if month not in sales.months():
        raise HTTPException(404, "対象月が見つかりません。")


def current(db, month):
    return collect.rows(db, month, storage.read_snapshot)


def failure(exc):
    return HTTPException(409, str(exc))


def attachment(body, media, name):
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


def chosen(rows, targets):
    selected = [row for row in rows if row["id"] in targets] if targets is not None else [
        row for row in rows if row["status"] == "overdue" and row["route"] == "letter" and not row["issues"]
    ]
    if not selected or (targets is not None and len(selected) != len(set(targets))):
        raise HTTPException(409, "郵送書類の対象者を確認してください。")
    return selected


def routes(reader, writer, admin):
    router = APIRouter(prefix="/api/collect", tags=["Collect"])

    @router.get("/settings", dependencies=[Depends(admin)])
    def get_settings():
        with storage.connect() as db:
            return collect.settings(db)

    @router.post("/settings")
    def set_settings(body: Settings, account=Depends(admin)):
        validate_month(body.deadline_month)
        try:
            for template in body.sms.values():
                if not template.strip() or len(template) > 350 or any(
                    field is not None and (field not in {"name", "month", "balance"} or spec or conversion)
                    for _, field, spec, conversion in Formatter().parse(template)
                ):
                    raise ValueError
            if not body.bank.strip() or any(not value.strip() or len(value) > 500 for value in body.letter.values()):
                raise ValueError
        except ValueError as exc:
            raise HTTPException(400, "テンプレート・振込先を確認してください。SMSの差込項目は name, month, balance です。") from exc
        data = body.model_dump(mode="json")
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO collect_settings VALUES(1,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                       (json.dumps(data, ensure_ascii=False),))
            collect.log(db, body.deadline_month, None, account["username"], "settings")
        return data

    @router.get("/{month}", dependencies=[Depends(reader)])
    def summary(month: str):
        validate_month(month)
        with storage.connect() as db:
            db.execute("BEGIN")
            rows, as_of = current(db, month)
            return {"as_of": as_of, "rows": rows, "provider": "mock", "stages": collect.STAGES,
                    "history": [dict(row) for row in db.execute(
                        "SELECT * FROM collect_history WHERE month=? ORDER BY id DESC LIMIT 100", (month,))]}

    @router.post("/{month}/contacts/{unit}")
    def contact(month: str, unit: str, body: Contact, account=Depends(writer)):
        validate_month(month)
        if any(len(number) > 40 for number in body.numbers):
            raise HTTPException(400, "電話番号は40文字以内です。")
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM receivables WHERE month=? AND unit_id=?", (month, unit)).fetchone():
                raise HTTPException(404, "契約がありません。")
            db.execute("""
                INSERT INTO collect_contacts VALUES (?,?,?)
                ON CONFLICT(unit_id) DO UPDATE SET numbers=excluded.numbers,address=excluded.address
            """, (unit, json.dumps(body.numbers, ensure_ascii=False), body.address.strip()))
            collect.log(db, month, unit, account["username"], "contact")
        return {"saved": True}

    @router.post("/{month}/sms/preview", dependencies=[Depends(writer)])
    def preview_sms(month: str, body: SMS):
        validate_month(month)
        with storage.connect() as db:
            db.execute("BEGIN")
            try:
                return collect.sms_preview(db, month, body.stage, body.targets, current(db, month)[0])
            except collect.Conflict as exc:
                raise failure(exc) from exc

    @router.post("/{month}/sms/mock")
    def mock_sms(month: str, body: SMS, account=Depends(writer)):
        validate_month(month)
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                return {"items": collect.send(db, month, body.stage, body.targets, body.token, current(db, month)[0],
                                             account["username"], collect.MockSMSProvider()), "provider": "mock"}
            except collect.Conflict as exc:
                raise failure(exc) from exc

    @router.get("/{month}/letters/{unit}/preview", dependencies=[Depends(writer)])
    def preview_letter(month: str, unit: str, stage: Stage = "first"):
        validate_month(month)
        with storage.connect() as db:
            db.execute("BEGIN")
            try:
                row = chosen(current(db, month)[0], [unit])[0]
                result = collect.letter(db, month, row, stage)
            except collect.Conflict as exc:
                raise failure(exc) from exc
        return result

    def export_letters(month, stage, targets, extension, actor, mode, expected=None):
        validate_month(month)
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                selected = chosen(current(db, month)[0], targets)
                documents = [collect.letter(db, month, row, stage) for row in selected]
                if expected is not None and (len(documents) != 1 or expected != documents[0]["token"]):
                    raise collect.Conflict("対象内容が変わりました。再プレビューしてください。")
            except collect.Conflict as exc:
                raise failure(exc) from exc
            if mode == "zip":
                buffer = BytesIO()
                with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
                    for item in documents:
                        archive.writestr(f'collect-{month}-{collect.token(item["id"])[:20]}.{extension}',
                                         collect.render_letter(item, extension))
                body, media, name = buffer.getvalue(), "application/zip", f"collect-{month}-{extension}.zip"
            elif mode == "combined":
                body = document_render.pdf([(item["title"], item["lines"], b64decode(item["logo"]) if item["logo"] else None)
                                            for item in documents])
                media, name = "application/pdf", f"collect-{month}-combined.pdf"
            else:
                item = documents[0]
                body = collect.render_letter(item, extension)
                media = "application/pdf" if extension == "pdf" else WORD
                name = f'collect-{month}-{collect.token(item["id"])[:20]}.{extension}'
            for item in documents:
                db.execute("""
                    INSERT INTO collect_letters VALUES(?,?,?,?,'generated')
                    ON CONFLICT(month,unit_id) DO UPDATE SET
                    state=CASE WHEN generated_token=excluded.generated_token THEN state ELSE 'generated' END,
                    generated_token=excluded.generated_token,stage=excluded.stage
                """, (month, item["id"], item["token"], stage))
                collect.log(db, month, item["id"], actor, "generated", stage)
        return attachment(body, media, name)

    @router.post("/{month}/letters/{unit}/download.{extension}")
    def download(month: str, unit: str, extension: Literal["pdf", "docx"], token: str,
                 stage: Stage = "first", account=Depends(writer)):
        return export_letters(month, stage, [unit], extension, account["username"], "single", token)

    @router.post("/{month}/batch/{extension}.zip")
    def batch(month: str, extension: Literal["pdf", "docx"], unit: list[str] | None = Query(None),
              stage: Stage = "first", account=Depends(writer)):
        return export_letters(month, stage, unit, extension, account["username"], "zip")

    @router.post("/{month}/combined.pdf")
    def combined(month: str, stage: Stage = "first", account=Depends(writer)):
        return export_letters(month, stage, None, "pdf", account["username"], "combined")

    @router.get("/{month}/addresses.csv", dependencies=[Depends(writer)])
    def addresses(month: str):
        validate_month(month)
        with storage.connect() as db:
            db.execute("BEGIN")
            rows = chosen(current(db, month)[0], None)
        output = StringIO(newline="")
        writer_csv = csv.writer(output)
        writer_csv.writerow(("氏名", "郵送先", "物件", "部屋"))
        for row in rows:
            writer_csv.writerow(map(csv_cell, (row["name"], row["address"], row["property_name"], row["room"])))
        return attachment("\ufeff" + output.getvalue(), "text/csv; charset=utf-8", f"collect-{month}-addresses.csv")

    @router.post("/{month}/letters/{unit}/state")
    def update_state(month: str, unit: str, body: LetterState, account=Depends(writer)):
        validate_month(month)
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT * FROM collect_letters WHERE month=? AND unit_id=?", (month, unit)).fetchone()
            needed = "generated" if body.state == "printed" else "printed"
            if not previous or previous["state"] != needed or previous["generated_token"] != body.token:
                raise HTTPException(409, "書類の作成・印刷状況を確認してください。")
            try:
                row = chosen(current(db, month)[0], [unit])[0]
                if collect.letter(db, month, row, previous["stage"])["token"] != body.token:
                    raise collect.Conflict("督促内容が変更されています。書類を再作成してください。")
            except collect.Conflict as exc:
                raise failure(exc) from exc
            db.execute("UPDATE collect_letters SET state=? WHERE month=? AND unit_id=?", (body.state, month, unit))
            collect.log(db, month, unit, account["username"], body.state, "担当者が実施を記録")
        return {"saved": True}

    return router
