from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

from app import owner_documents, owner_output, storage
from app.main import app

MONTH = "2026-11"
PATH = f"/api/months/{MONTH}"
DOCS = PATH + "/owner-documents"


def change(client, action, properties=None):
    statements = client.get(PATH).json()["statements"]
    selected = [row for row in statements if properties is None or row["property_id"] in properties]
    return client.post(PATH + "/statement-actions", json={"action": action, "revisions": {
        row["property_id"]: row["revision"] for row in selected
    }})


def finalize(client, properties=None):
    for action in ("submit", "approve", "finalize"):
        response = change(client, action, properties)
        assert response.status_code == 200, response.text


def text_from_pdf(content):
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)


def test_all_thirty_owners_pdf_xlsx_and_selected_zip(client):
    assert client.get(DOCS + "/A/download.pdf").status_code == 409
    assert client.get(DOCS + "/batch/pdf.zip").status_code == 409
    finalize(client)
    catalog = client.get(DOCS).json()
    assert len(catalog) == 30 and all(row["ready"] for row in catalog)
    for extension in ("pdf", "xlsx"):
        response = client.get(f"{DOCS}/batch/{extension}.zip")
        assert response.status_code == 200
        with ZipFile(BytesIO(response.content)) as archive:
            assert len(set(archive.namelist())) == len(archive.namelist()) == 30
            for owner in catalog:
                number = "RF-202611-" + owner_documents.hashlib_id("kaisol", owner["id"])
                filename = f"{number}.{extension}"
                assert "/" not in filename and "\\" not in filename
                raw = archive.read(filename)
                if extension == "pdf":
                    text = text_from_pdf(raw)
                    assert "賃料送金明細書" in text
                    assert number in text and owner["name"] in text
                    for another in catalog:
                        if another["id"] != owner["id"]:
                            assert another["name"] not in text
                    reader = PdfReader(BytesIO(raw))
                    assert tuple(round(float(v)) for v in reader.pages[0].mediabox[2:]) == (595, 842)
                    fonts = reader.pages[0]["/Resources"]["/Font"].values()
                    assert any(font.get_object().get("/ToUnicode") is not None for font in fonts)
                else:
                    book = load_workbook(BytesIO(raw), read_only=True)
                    assert book.active["B6"].value == owner["name"]
                    assert {row[0] for row in book["部屋別明細"].values if row[0] != "対象物件"} == {
                        prop["name"] for prop in owner["properties"]
                    }
                    book.close()
    selected = client.get(DOCS + "/batch/xlsx.zip", params=[("owner", "A"), ("owner", "B"), ("owner", "A")])
    with ZipFile(BytesIO(selected.content)) as archive:
        assert len(archive.namelist()) == 2


def test_group_by_ids_same_name_incomplete_and_organization_isolation(client, passwords):
    with storage.connect() as db:
        db.execute("UPDATE properties SET owner_id='A' WHERE id='B'")
        db.execute("UPDATE owners SET name=(SELECT name FROM owners WHERE id='A') WHERE id='D03'")
    finalize(client, {"A"})
    assert client.get(DOCS + "/A/preview").status_code == 409
    assert client.get(DOCS + "/batch/pdf.zip", params={"owner": "A"}).status_code == 409
    finalize(client, {"B", "D03"})
    a = client.get(DOCS + "/A/preview").json()
    separate = client.get(DOCS + "/D03/preview").json()
    assert a["name"] == separate["name"]
    assert a["number"] != separate["number"]
    assert set(prop["property_id"] for prop in a["properties"]) == {"A", "B"}
    assert [prop["property_id"] for prop in separate["properties"]] == ["D03"]
    assert a["net"] == sum(prop["net"] for prop in a["properties"])
    with TestClient(app, headers={"X-RentFlow-Request": "1"}, base_url="https://testserver") as other:
        assert other.post("/api/auth/login", json={"username": "demo-other", "password": passwords["demo-other"]}).status_code == 200
        assert other.get(DOCS + "/A/preview", headers={"X-Organization": "kaisol"}).status_code == 409
        finalize(other, {"A"})
        other_doc = other.get(DOCS + "/A/preview").json()
        assert other_doc["number"] != a["number"]
        assert [prop["property_id"] for prop in other_doc["properties"]] == ["A"]


def test_finance_reapproval_snapshot_profile_recipient_and_audit(client, passwords):
    assert change(client, "submit", {"A"}).status_code == 200
    assert change(client, "approve", {"A"}).status_code == 200
    rule = {
        "scope": "owner", "target": "A", "fee": {"kind": "rate", "value": 633},
        "items": [],
    }
    updated = client.post(PATH + "/document-rules", json=rule).json()
    a = updated["statements"][0]
    assert a["status"] == "draft" and a["fee"] == a["collected"] * 633 // 10000
    assert a["history"][0]["reason"].startswith("finance:")
    rule.update(scope="property", fee={"kind": "fixed", "value": 1500}, items=[
        {"kind": "repair", "name": "=修繕（架空）", "amount": 2000, "reason": "=架空の修繕"},
        {"kind": "cleaning", "name": "清掃", "amount": 300, "reason": "架空の清掃"},
        {"kind": "income", "name": "付帯収入", "amount": 600, "reason": "架空の収入"},
        {"kind": "deduction", "name": "控除", "amount": 50, "reason": "架空の控除"},
    ])
    a = client.post(PATH + "/document-rules", json=rule).json()["statements"][0]
    assert a["net"] == a["collected"] - 1500 - 2000 - 300 + 600 - 50
    settings = "/api/owner-document-settings"
    company = client.get(settings).json()["company"]
    company.update(name="=架空の管理会社", notes="=注記", show_rooms=False)
    assert client.post(settings, json=company).status_code == 200
    finalize(client, {"A"})
    original = client.get(DOCS + "/A/preview").json()
    assert original["net"] == a["net"]
    assert original["properties"][0]["rooms"] == []
    assert client.post(PATH + "/document-rules", json=rule).status_code == 409
    company.update(name="更新後の架空企業", show_rooms=True)
    assert client.post(settings, json=company).status_code == 200
    assert client.get(DOCS + "/A/preview").json() == original
    book = load_workbook(BytesIO(client.get(DOCS + "/A/download.xlsx").content))
    assert "部屋別明細" not in book.sheetnames
    assert book.active["B15"].data_type == "s" and book.active["B15"].value == "=架空の管理会社"
    finance_values = [cell for row in book["物件別収支"] for cell in row if cell.value == "=修繕（架空）"]
    assert len(finance_values) == 1 and finance_values[0].data_type == "s"
    assert client.post(DOCS + "/A/prepare").status_code == 409
    assert client.post(DOCS + "/A/recipient", json={"address": "owner-a@example.invalid"}).status_code == 200
    assert client.post(DOCS + "/A/prepare").json()[0]["prepared"]
    assert not client.post(DOCS + "/A/recipient", json={"address": "new-owner@example.invalid"}).json()[0]["prepared"]
    history = client.get(settings).json()["history"]
    assert {event["kind"] for event in history} == {"profile", "finance", "recipient", "prepare"}
    assert client.get(f"{settings}/audit/{history[0]['id']}").json()["previous"] == "owner-a@example.invalid"
    with TestClient(app, headers={"X-RentFlow-Request": "1"}, base_url="https://testserver") as reader:
        assert reader.post("/api/auth/login", json={"username": "demo-viewer", "password": passwords["demo-viewer"]}).status_code == 200
        assert reader.get(settings).status_code == 403
        assert reader.post(settings, json=company).status_code == 403
        assert reader.post(PATH + "/document-rules", json=rule).status_code == 403
        assert reader.post(DOCS + "/A/prepare").status_code == 403
        assert reader.get(DOCS + "/A/preview").status_code == 200


def test_pdf_embedded_japanese_and_page_breaks(client):
    finalize(client, {"A"})
    document = deepcopy(client.get(DOCS + "/A/preview").json())
    long_name = "架空管理会社株式会社あいうえお" * 9
    document["company"]["name"] = long_name
    document["properties"][0]["rooms"] = [
        {"room": f"架空{index:03}号室", "expected": 10000, "paid": 5000, "balance": 5000}
        for index in range(1, 105)
    ]
    raw = owner_output.pdf(document)
    reader = PdfReader(BytesIO(raw))
    assert len(reader.pages) >= 3
    assert "架空104号室" in reader.pages[-1].extract_text()
    assert "未収額" in reader.pages[1].extract_text()
    assert long_name in text_from_pdf(raw).replace("\n", "")
    assert all("Powered by KAISOL RentFlow" in page.extract_text() for page in reader.pages)


def test_legacy_upgrade_requires_exact_financial_evidence(client):
    finalize(client, {"A", "B"})
    with storage.connect() as db:
        for property_id in ("A", "B"):
            db.execute("""
                UPDATE statement_workflow SET frozen=json_remove(frozen,'$.owner_id','$.rooms','$.issued')
                WHERE month=? AND property_id=?
            """, (MONTH, property_id))
        db.execute("DELETE FROM owner_document_context WHERE month=?", (MONTH,))
        db.execute("UPDATE receivables SET amount=amount+1 WHERE month=? AND unit_id='t4'", (MONTH,))
    storage.initialize()
    assert client.get(DOCS + "/A/preview").status_code == 200
    assert client.get(DOCS + "/B/preview").status_code == 409
