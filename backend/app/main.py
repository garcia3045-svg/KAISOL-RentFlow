"""Read-only demonstration API. Never initiates bank transfers."""
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from .core import parse_payments_csv, reconcile
from .demo import TENANTS, PAYMENTS, PROPERTIES
import csv
import io

app = FastAPI(title="KAISOL RentFlow Demo API", version="0.1.0")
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
