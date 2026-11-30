import csv
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
SAMPLE = Path(__file__).resolve().parents[1] / "sample_payments.csv"


def test_demo_can_be_reproduced_by_uploading_sample_csv():
    demo = client.get("/api/demo")
    imported = client.post(
        "/api/reconcile-csv", files={"file": ("sample.csv", SAMPLE.read_bytes(), "text/csv")}
    )

    assert client.get("/api/health").json() == {"status": "ok", "mode": "fictional-demo"}
    assert demo.status_code == imported.status_code == 200
    assert imported.json() == demo.json()
    assert demo.json()["summary"]["collected"] == 297000


@pytest.mark.parametrize(
    ("filename", "content", "detail"),
    [
        ("sample.txt", b"", "Only CSV"),
        ("sample.csv", b"id,date,payer\n", "CSV columns required"),
        ("sample.csv", b"x" * 2_000_001, "CSV exceeds 2 MB"),
        ("sample.csv", b"id,date,payer,amount\na,2026-11-28," + b"x" * 150_000, "Invalid CSV"),
    ],
)
def test_invalid_csv_returns_client_error(filename, content, detail):
    response = client.post("/api/reconcile-csv", files={"file": (filename, content, "text/csv")})
    assert response.status_code == 400
    assert detail in response.json()["detail"]


def test_delinquency_csv_exports_only_overdue_balances():
    response = client.get("/api/demo/delinquents.csv")

    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="delinquents-demo.csv"'
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert sorted(int(row["未回収額"]) for row in rows) == [30_000, 75_000]
