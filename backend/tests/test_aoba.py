"""Exercise the real delivery files through the same API used by the browser."""
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

from fastapi.testclient import TestClient
from pypdf import PdfReader
import pytest

from app import legal, realistic
from app.main import app

TRUTH = json.loads((Path(__file__).parent / "fixtures" / "aoba-truth.json").read_text(encoding="utf-8"))
MONTH = realistic.MONTH
PATH = f"/api/months/{MONTH}"


def login(client, passwords, username):
    assert client.post("/api/auth/login", json={"username": username, "password": passwords[username]}).status_code == 200


@pytest.fixture(params=["empty", "loaded"])
def aoba(request, monkeypatch, tmp_path, passwords):
    monkeypatch.setenv("RENTFLOW_REALISTIC_DEMO", request.param)
    monkeypatch.setenv("RENTFLOW_SALES_DATE", realistic.AS_OF)
    monkeypatch.setenv("RENTFLOW_DATABASE", str(tmp_path / "aoba.sqlite3"))
    monkeypatch.setenv("RENTFLOW_DEMO_PASSWORDS", json.dumps(passwords))
    with TestClient(app, headers={"X-RentFlow-Request": "1"}, base_url="https://testserver") as client:
        login(client, passwords, "demo-admin")
        yield client, request.param, passwords


def upload(client, url, path, data=None):
    return client.post(url, files={"file": (path.name, path.read_bytes())}, data=data)


def import_master(client, dataset, filename):
    path = f"/api/master/{dataset}"
    preview = upload(client, path + "/preview", filename)
    assert preview.status_code == 200 and preview.json()["can_import"], preview.text
    response = upload(client, path + "/commit", filename, {"token": preview.json()["token"]})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def test_rental_file_workflow_and_measured_results(aoba, tmp_path):
    client, mode, passwords = aoba
    rental = realistic.ROOT / "rental"
    if mode == "empty":
        assert client.get(PATH).json()["portfolio"] == {"units": 0, "owners": 0}
        custom = tmp_path / "custom.csv"
        custom.write_text("会社コード,名称\nZZ,架空の取消確認\n", encoding="utf-8")
        mapping = '{"id":"会社コード","name":"名称"}'
        url = "/api/master/owners"
        preview = upload(client, url + "/preview", custom, {"mapping": mapping})
        response = upload(client, url + "/commit", custom, {"mapping": mapping, "token": preview.json()["token"]})
        assert response.status_code == 200, response.text
        batch = response.json()["id"]
        assert client.post(f"/api/master/history/{batch}/cancel").status_code == 200
        for dataset in ("owners", "properties", "units"):
            import_master(client, dataset, rental / f"{dataset}.xlsx")
            assert not upload(client, f"/api/master/{dataset}/preview", rental / f"{dataset}.xlsx").json()["can_import"]
        for month in (realistic.OLDER, realistic.PRIOR, MONTH):
            path = f"/api/months/{month}"
            file = rental / f"bank-{month}.csv"
            proposal = upload(client, path + "/import-preview", file)
            assert proposal.status_code == 200, proposal.text
            response = upload(client, path + "/imports", file, {"preview_token": proposal.json()["token"]})
            assert response.status_code == 200, response.text
        config = client.get("/api/collect/settings").json()
        letter_url = f"/api/collect/{MONTH}/letters/AU011"
        assert client.get(letter_url + "/preview").status_code == 409
        assert client.post("/api/collect/settings", json={**config, "deadline_month": MONTH, "deadline": "2026-12-08",
                                                         "bank": "架空の振込案内"}).status_code == 200

    snapshot = client.get(PATH).json()
    assert snapshot["portfolio"] == {"units": TRUTH["unit_count"], "owners": TRUTH["registered_owners"]}
    assert len(snapshot["statements"]) == TRUTH["property_count"]
    rows = {row["id"]: row for row in snapshot["ledger"]}
    assert rows["AU001"]["balance"] == 0 and rows["AU003"]["balance"] == 15000
    assert rows["AU004"]["unapplied"] == 12000 and rows["AU005"]["unapplied"] == 0
    assert {row["id"] for row in snapshot["delinquents"]} == set(TRUTH["overdue_units"])
    assert {row["id"]: row["reason"] for row in snapshot["review_cases"] if row["status"] == "pending"} == TRUTH["pending"]
    assert sum(row["status"] == "automatic" for row in snapshot["review_cases"]) == TRUTH["automatically_assigned"]
    assert upload(client, PATH + "/import-preview", rental / "bank-reimport.csv").json()["counts"]["duplicate"] == 1
    old = client.get(f"/api/collect/{MONTH}").json()["rows"]
    assert next(row for row in old if row["id"] == "AU011")["past"] > 0
    assert next(row for row in old if row["id"] == "AU013")["issues"]
    correction = client.post(PATH + "/payment-review", json={"payment_id": "AB-2026-11-002", "version": 0,
        "action": "matched", "unit_id": "AU002", "reason": "架空の振込控えを照合"})
    assert correction.status_code == 200 and correction.json()["review_pending"] == 4
    cash = PdfReader(rental / "cash-ledger.pdf").pages[0].extract_text()
    assert all(field in cash for field in ("AOBA-CASH-011", "AU011", "10,000円"))
    paper = client.post(PATH + "/paper-entries", json={"reference": "AOBA-CASH-011",
        "received": "2026-11-25", "unit_id": "AU011", "amount": 10000})
    assert paper.status_code == 200, paper.text

    collect = f"/api/collect/{MONTH}"
    body = {"stage": "first", "targets": None}
    preview = client.post(collect + "/sms/preview", json=body)
    assert preview.status_code == 200 and "AU010" in {row["id"] for row in preview.json()["items"]}
    sent = client.post(collect + "/sms/mock", json={**body, "token": preview.json()["token"]})
    assert sent.status_code == 200 and sent.json()["provider"] == "mock"
    letter = client.get(collect + "/letters/AU011/preview")
    assert letter.status_code == 200, letter.text
    result = client.post(collect + "/letters/AU011/download.pdf", params={"token": letter.json()["token"]})
    assert "賃料お支払いのお願い" in PdfReader(BytesIO(result.content)).pages[0].extract_text()

    if mode == "empty":
        change = client.post(PATH + "/document-rules", json={"scope": "property", "target": "AP01", **realistic.finance()})
        assert change.status_code == 200, change.text
    ledger = client.get(PATH).json()
    first = next(row for row in ledger["statements"] if row["property_id"] == "AP01")
    assert first["net"] == first["collected"] - 18000 - 18500 - 7200 + 3600
    for action, name in (("submit", "demo-accounting"), ("approve", "demo-reviewer"), ("finalize", "demo-reviewer")):
        login(client, passwords, name)
        rows = client.get(PATH).json()["statements"]
        response = client.post(PATH + "/statement-actions", json={"action": action,
            "revisions": {row["property_id"]: row["revision"] for row in rows},
            "versions": {row["property_id"]: row["history"][0]["id"] if row["history"] else 0 for row in rows}})
        assert response.status_code == 200, response.text
    for extension in ("pdf", "xlsx"):
        exported = client.get(PATH + f"/owner-documents/batch/{extension}.zip")
        assert exported.status_code == 200, exported.text
        with ZipFile(BytesIO(exported.content)) as archive:
            assert len(archive.namelist()) == TRUTH["owners_with_properties"]
    report = client.get(f"/api/aoba/report/{MONTH}").json()
    assert report["counts"]["bank_rows"] == TRUTH["bank_rows"]
    assert report["counts"]["auto_matches"] == TRUTH["automatically_assigned"]
    assert report["counts"]["paper_entries"] == 1
    assert report["counts"]["manual_corrections"] == report["counts"]["letters"] == 1
    assert report["counts"]["owner_documents"] == 48
    print("AOBA_RESULT", mode, json.dumps(report, ensure_ascii=False))
    assert all(row["total_ms"] > 0 for row in report["timings"])
    login(client, passwords, "demo-other")
    assert client.get(PATH).json()["portfolio"] == {"units": 0, "owners": 0}
    assert client.get("/api/master").json()["history"] == []
    login(client, passwords, "demo-viewer")
    assert client.get("/api/master").status_code == 403


def test_contract_files_findings_correction_and_approval(aoba):
    client, mode, passwords = aoba
    root = "/api/legal"
    files = realistic.ROOT / "legal"
    if mode == "empty":
        for case in realistic.cases():
            assert client.post(root + "/cases", json=case).status_code == 200
    for case_id, kind, name in [(1, "contract", "01-contract.docx"), (1, "disclosure", "01-disclosure.pdf"),
                                (2, "disclosure", "02-disclosure.docx"), (2, "contract", "02-contract.docx"),
                                (3, "disclosure", "03-disclosure.docx"), (3, "contract", "03-contract.docx")]:
        case = f"{root}/cases/{case_id}"
        result = upload(client, case + f"/originals?kind={kind}", files / name)
        assert result.status_code == 200 and result.json()["originals"][0]["version_id"], result.text
    for kind in legal.KINDS:
        assert len(PdfReader(files / f"01-{kind}.pdf").pages) == 3
    good = f"{root}/cases/1"
    detail = client.get(good).json()
    for kind in ("contract", "disclosure"):
        vid = next(row["id"] for row in detail["versions"] if row["kind"] == kind)
        assert client.get(good + f"/versions/{vid}").json()["issues"] == []
    bad = f"{root}/cases/2"
    version_id = next(row["id"] for row in client.get(bad).json()["versions"] if row["kind"] == "contract")
    bad_version = client.get(bad + f"/versions/{version_id}").json()
    actual = {(item["code"], item["target"]) for item in bad_version["issues"]}
    expected = {(code, label) for code, labels in TRUTH["legal_bad_contract"].items() for label in labels}
    assert actual == expected, {"missed": expected - actual, "unexpected": actual - expected}
    candidate = next(item for item in bad_version["issues"] if item["code"] == "remaining")
    corrected = client.post(bad + f"/versions/{version_id}/findings/{candidate['id']}",
                            json={"action": "adopt", "reason": "案件台帳の計算を確認"})
    assert corrected.status_code == 200 and "残代金：31200000" in corrected.json()["content"]
    assert not any(row["code"] == "remaining" for row in corrected.json()["issues"])
    external = f"{root}/cases/3"
    imported = upload(client, external + "/originals?kind=contract", files / "03-contract-returned.docx")
    assert imported.status_code == 200
    documents = [row["id"] for row in imported.json()["versions"] if row["kind"] == "contract"]
    diff = client.get(external + "/diff", params={"before": documents[1], "after": documents[0]})
    assert any(row["kind"] == "replace" for row in diff.json()["changes"])
    path = external + f"/versions/{documents[0]}"
    assert client.get(path).json()["issues"] == []
    for action, name in (("submit", "demo-accounting"), ("approve", "demo-reviewer"), ("finalize", "demo-accounting")):
        login(client, passwords, name)
        result = client.post(path + "/decision", json={"action": action, "reason": "営業デモ確認済"})
        assert result.status_code == 200, result.text
    assert client.get(path + "/download.docx").content.startswith(b"PK")
    assert client.get(path + "/download.pdf").content.startswith(b"%PDF")
    report = client.get(f"/api/aoba/report/{MONTH}").json()
    assert report["counts"]["legal_repairs"] == 1
    print("AOBA_LEGAL", mode, len(actual), json.dumps(report["timings"], ensure_ascii=False))


@pytest.mark.parametrize("aoba", ["loaded"], indirect=True)
def test_later_duplicate_never_displaces_existing_receipt(aoba, tmp_path):
    client, _, _ = aoba
    file = tmp_path / "later-import.csv"
    file.write_text("id,date,payer,amount\n000-earlier-sorting,2026-11-24,アオバ005,67000\n", encoding="utf-8")
    preview = upload(client, PATH + "/import-preview", file)
    assert preview.status_code == 200 and preview.json()["rows"][0]["reason"] == "possible_duplicate"
    result = upload(client, PATH + "/imports", file, {"preview_token": preview.json()["token"]})
    assert result.status_code == 200
    paid = next(row for row in result.json()["ledger"] if row["id"] == "AU005")
    assert paid["payment_ids"] == ["AB-2026-11-005"]
