from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import app
from app import storage


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("RENTFLOW_DATABASE", str(tmp_path / "ledger.sqlite3"))
    with TestClient(app) as test_client:
        yield test_client


def upload(client, rows, month="2026-11", name="synthetic.csv"):
    return client.post(f"/api/months/{month}/imports", files={
        "file": (name, f"id,date,payer,amount\n{rows}\n".encode(), "text/csv"),
    })


def test_portfolio_and_monthly_breakdown(client):
    assert client.get("/api/months").json()["months"] == ["2026-11", "2026-10", "2026-09"]
    november = client.get("/api/months/2026-11").json()
    october = client.get("/api/months/2026-10").json()
    assert november["portfolio"] == {"units": 300, "owners": 30}
    assert len({row["owner"] for row in november["statements"]}) == 30
    assert len({row["id"] for row in november["ledger"]}) == 300
    assert october["as_of"] == "2026-10-31"
    assert november["as_of"] == "2026-11-30"
    assert october["summary"]["collected"] != november["summary"]["collected"]
    assert client.get("/api/months/2026-12").status_code == 404


def test_storage_survives_reinitializing_and_re_import_is_audited(client):
    path = "/api/months/2026-11"
    before = client.get(path).json()
    first = upload(client, "new,2026-11-30,タカハシミサキ,76000")
    assert first.status_code == 200
    current = first.json()
    assert current["summary"]["collected"] - before["summary"]["collected"] == 75_000
    assert current["summary"]["unapplied_amount"] == 1_000
    assert current["imports"][0]["status"] == "accepted"

    repeated = upload(client, "new,20261130,タカハシミサキ,76000", name="renamed.csv")
    assert repeated.status_code == 409
    storage.initialize()
    with TestClient(app) as restarted:
        saved = restarted.get(path).json()
    assert saved["summary"] == current["summary"]
    assert [item["status"] for item in saved["imports"]] == ["duplicate", "accepted"]
    assert saved["imports"][0]["filename"] == "renamed.csv"
    assert all(item["created_at"].endswith("Z") for item in saved["imports"])


def test_conflict_rolls_back_batch_and_wrong_month_is_audited(client):
    path = "/api/months/2026-11"
    before = client.get(path).json()
    response = upload(client, "tx001,2026-11-25,ヤマダタロウ,42\nunique,2026-11-30,架空名義,100")
    assert response.status_code == 409
    assert upload(client, "wrong,2026-10-31,架空名義,123").status_code == 400
    assert upload(client, "same,2026-11-30,架空名義,100\nsame,2026-11-30,架空名義,100").status_code == 400
    result = client.get(path).json()
    assert result["summary"] == before["summary"]
    assert [event["status"] for event in result["imports"]] == ["rejected"] * 3
    assert upload(client, "unique,2026-11-30,架空名義,100").status_code == 200
    assert client.get("/api/months/2026-10").json()["imports"] == []


def test_concurrent_import_has_one_success(client):
    def submit(_):
        return upload(client, "parallel,2026-11-30,架空名義,333").status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, range(2))) == [200, 409]
    result = client.get("/api/months/2026-11").json()
    assert result["summary"]["unresolved_amount"] == 333


def test_pdf_and_excel_use_monthly_statement_totals(client):
    month = "/api/months/2026-10"
    assert upload(client, "export,2026-10-30,架空名義,123", month="2026-10").status_code == 200
    statement = client.get(month).json()["statements"]
    excel = client.get(month + "/statements.xlsx")
    assert excel.status_code == 200
    assert "owner-statements-2026-10.xlsx" in excel.headers["content-disposition"]
    workbook = load_workbook(BytesIO(excel.content), read_only=True)
    sheet = workbook["送金明細"]
    values = list(sheet.values)
    assert "2026-10" in values[0][0]
    assert [row[2:] for row in values[3:]] == [
        (row["collected"], row["fee"], row["net"]) for row in statement
    ]
    workbook.close()
    pdf = client.get(month + "/statements.pdf")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert "owner-statements-2026-10.pdf" in pdf.headers["content-disposition"]
    assert pdf.content.startswith(b"%PDF-")
    assert b"HeiseiKakuGo-W5" in pdf.content
    assert client.get(month + "/statements.zip").status_code == 404
