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
    assert client.get(month + "/statements.xlsx").status_code == 409
    for action in ("submit", "approve", "finalize"):
        response = client.post(month + "/statement-actions", json={
            "actor": "demo-reviewer", "action": action,
            "revisions": {row["property_id"]: row["revision"] for row in statement},
        })
        assert response.status_code == 200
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


def change(client, action, *ids, actor="demo-reviewer", revisions=None):
    path = "/api/months/2026-11"
    if revisions is None:
        revisions = {row["property_id"]: row["revision"] for row in client.get(path).json()["statements"]
                     if row["property_id"] in ids}
    return client.post(path + "/statement-actions", json={
        "action": action, "actor": actor, "revisions": revisions,
    })


def test_individual_and_atomic_batch_approval(client):
    assert change(client, "approve", "A").status_code == 409
    assert change(client, "submit", "A", actor="demo-accounting").status_code == 200
    assert change(client, "submit", "B").json()["approval_pending"] == 2
    assert change(client, "approve", "A", "B", "D03").status_code == 409
    approved = change(client, "approve", "A", "B").json()
    assert approved["approval_pending"] == 0
    assert [row["status"] for row in approved["statements"][:3]] == ["approved", "approved", "draft"]
    history = approved["statements"][0]["history"]
    assert [(event["previous_status"], event["status"], event["actor"]) for event in history] == [
        ("pending", "approved", "demo-reviewer"), ("draft", "pending", "demo-accounting"),
    ]
    assert all(event["created_at"].endswith("Z") for event in history)
    assert change(client, "finalize", "A", actor="someone").status_code == 422


def test_import_resets_approval_for_affected_property_and_rejects_stale_revision(client):
    draft = change(client, "submit", "A", "B").json()
    stale = draft["statements"][0]["revision"]
    assert change(client, "approve", "A").status_code == 200
    current = upload(client, "supplement,2026-11-30,サトウケンタ,30000").json()
    a, b = current["statements"][:2]
    assert a["status"] == "draft"
    assert b["status"] == "pending"
    assert a["history"][0]["actor"] == "system"
    assert a["history"][0]["reason"] == f"import:{current['imports'][0]['id']}"
    assert change(client, "submit", "A", revisions={"A": stale}).status_code == 409
    assert change(client, "submit", "A").status_code == 200
    assert change(client, "approve", "A").status_code == 200


def test_finalized_amounts_are_frozen_and_protected_from_late_import(client):
    for action in ("submit", "approve", "finalize"):
        result = change(client, action, "A")
        assert result.status_code == 200
    original = result.json()["statements"][0]
    path = "/api/months/2026-11"
    rejected = upload(client, "late,2026-11-30,サトウケンタ,1000\nb,2026-11-30,タカハシミサキ,1234")
    assert rejected.status_code == 409
    current = client.get(path).json()
    assert current["statements"][0] == original
    assert current["imports"][0]["status"] == "rejected"
    assert change(client, "finalize", "A").status_code == 409
    assert upload(client, "b,2026-11-30,タカハシミサキ,1234").status_code == 200

    exported = client.get(path + "/statements.xlsx")
    workbook = load_workbook(BytesIO(exported.content), read_only=True)
    assert list(workbook.active.values)[3:] == [
        (original["owner"], original["property_name"], original["collected"], original["fee"], original["net"])
    ]
    workbook.close()


def test_phone_history_persists_and_is_month_specific(client):
    path = "/api/months/2026-11"
    for contacted in (True, True, False):
        response = client.post(path + "/contacts/t3", json={"actor": "demo-accounting", "contacted": contacted})
        assert response.status_code == 200
    with TestClient(app) as restarted:
        history = restarted.get(path).json()["contacts"]["t3"]
        assert restarted.get("/api/months/2026-10").json()["contacts"] == {}
    assert [event["contacted"] for event in history] == [0, 1]
    assert all(event["actor"] == "demo-accounting" and event["created_at"].endswith("Z") for event in history)
    assert client.post(path + "/contacts/t1", json={"actor": "demo-accounting", "contacted": True}).status_code == 409


def test_daily_graph_reconciles_and_caps_overpayments(client):
    result = upload(client, "excess,2026-11-30,タカハシミサキ,177000").json()
    assert len(result["daily_collected"]) == 30
    assert sum(result["daily_collected"]) == result["summary"]["collected"]
    assert result["daily_collected"][-1] == 75000
    assert result["statements"][1]["unapplied"] == 102000


def test_custom_csv_headers_are_used_and_invalid_mapping_audited(client):
    path = "/api/months/2026-11/imports"
    file = ("custom.csv", "受付番号,振込日,名義,金額\nx1,2026-11-30,架空名義,123\n".encode("cp932"))
    wrong = client.post(path, files={"file": file}, data={"column_names": ["受付番号", "振込日", "名義", "名義"]})
    assert wrong.status_code == 400
    result = client.post(path, files={"file": file}, data={"column_names": ["受付番号", "振込日", "名義", "金額"]})
    assert result.status_code == 200
    assert result.json()["unresolved"][0]["amount"] == 123
    assert [entry["status"] for entry in result.json()["imports"]] == ["accepted", "rejected"]
