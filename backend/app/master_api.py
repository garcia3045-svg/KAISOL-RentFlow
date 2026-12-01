"""Authenticated CSV/XLSX master staging endpoints."""
import csv
import json
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from . import master_import as master, storage

Dataset = Literal["owners", "properties", "units"]


def routes(admin):
    router = APIRouter(prefix="/api/master", dependencies=[Depends(admin)])

    @router.get("")
    def catalog():
        with storage.connect() as db:
            return {"columns": master.COLUMNS, "history": master.history(db), "optional": sorted(master.OPTIONAL)}

    async def file_rows(dataset, file, mapping):
        name = (file.filename or "").replace("\\", "/").split("/")[-1][:200]
        raw = await file.read(2_000_001)
        try:
            return name, await run_in_threadpool(master.parse, dataset, name, raw, json.loads(mapping))
        except (ValueError, csv.Error) as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.post("/{dataset}/preview")
    async def preview(dataset: Dataset, file: UploadFile = File(...), mapping: str = Form("{}")):
        name, rows = await file_rows(dataset, file, mapping)
        with storage.connect() as db:
            db.execute("BEGIN")
            return master.inspect(db, dataset, name, rows)

    @router.post("/{dataset}/commit")
    async def commit(dataset: Dataset, file: UploadFile = File(...), mapping: str = Form("{}"),
                     token: str = Form(..., max_length=64), account=Depends(admin)):
        name, rows = await file_rows(dataset, file, mapping)
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                return {"id": master.commit(db, dataset, name, rows, account["username"], token)}
            except (ValueError, sqlite3.IntegrityError) as exc:
                raise HTTPException(409, str(exc)) from exc

    @router.post("/history/{batch}/cancel")
    def cancel(batch: int, account=Depends(admin)):
        with storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                master.cancel(db, batch, account["username"])
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "参照元となるデータが残っています。取り込み順の逆に取り消してください。") from exc
            return {"history": master.history(db)}

    return router
