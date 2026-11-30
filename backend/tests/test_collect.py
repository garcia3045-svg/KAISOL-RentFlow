from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from zipfile import ZipFile

from docx import Document
from pypdf import PdfReader

from app import collect

PATH = "/api/collect/2026-11"


def contact(client, uid, numbers, address="架空住所 デモ区"):
    assert client.post(f"{PATH}/contacts/{uid}", json={"numbers": numbers, "address": address}).status_code == 200


def test_number_types_and_mobile_precedence(client):
    for number, kind in [
        ("０９０－１２３４－５６７８", "mobile"), ("+81 (0)80 1111 2222", "mobile"),
        ("0081 70-1111-2222", "mobile"), ("+81-3-0000-0001", "landline"), ("050-1111-2222", "other"),
        ("0901234567", "unknown"), ("不明", "unknown"), ("", "missing"), ("+12025550109", "other"),
    ]:
        assert collect.phone(number)["kind"] == kind
    contact(client, "t3", ["03-0000-0003", "+81 90-0000-0003"])
    rows = client.get(PATH).json()["rows"]
    row = next(row for row in rows if row["id"] == "t3")
    assert row["route"] == "sms" and row["mobile"] == "09000000003"


def test_mock_sms_concurrency_paid_revalidation_and_failure(client):
    contact(client, "t3", ["090-0000-0003"])
    contact(client, "t5", ["080-1234-0000"])
    payload = {"stage": "first", "targets": ["t3"]}
    preview = client.post(PATH + "/sms/preview", json=payload).json()
    assert preview["items"][0]["segments"] > 0 and preview["items"][0]["balance"] == 30000
    payload["token"] = preview["token"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: client.post(PATH + "/sms/mock", json=payload).status_code, range(2))) == [200, 409]
    payload = {"stage": "again", "targets": ["t3"]}
    payload["token"] = client.post(PATH + "/sms/preview", json=payload).json()["token"]
    assert client.post("/api/months/2026-11/imports", files={
        "file": ("paid.csv", "id,date,payer,amount\npaid,2026-11-30,サトウケンタ,30000\n".encode()),
    }).status_code == 200
    assert client.post(PATH + "/sms/mock", json=payload).status_code == 409
    payload = {"stage": "first", "targets": ["t5"]}
    payload["token"] = client.post(PATH + "/sms/preview", json=payload).json()["token"]
    assert client.post(PATH + "/sms/mock", json=payload).json()["items"][0]["result"] == "mock_failed"
    rows = {row["id"]: row for row in client.get(PATH).json()["rows"]}
    assert rows["t3"]["status"] == "paid"
    assert rows["t5"]["route"] == "manual"


def test_letters_pdf_word_batch_and_postal_states(client):
    contact(client, "t3", ["03-0000-0003"], "架空住所 さくら通り")
    contact(client, "t5", ["03-0000-0005"], "架空住所 みどり通り")
    assert client.get(PATH + "/letters/t3/preview").status_code == 409
    config = client.get("/api/collect/settings").json()
    assert client.post("/api/collect/settings", json={**config, "deadline_month": "2026-11",
                       "deadline": "2026-12-10", "bank": "架空振込案内 窓口で確認"}).status_code == 200
    preview = client.get(PATH + "/letters/t3/preview").json()
    assert any("当月の未入金額 30,000円" in line for line in preview["lines"])
    assert not any("みどり通り" in line for line in preview["lines"])
    for extension in ("pdf", "docx"):
        response = client.post(f"{PATH}/letters/t3/download.{extension}", params={"token": preview["token"]})
        assert response.status_code == 200
        text = (" ".join(page.extract_text() for page in PdfReader(BytesIO(response.content)).pages) if extension == "pdf"
                else " ".join(p.text for p in Document(BytesIO(response.content)).paragraphs))
        assert "賃料お支払いのお願い" in text and "さくら通り" in text
        assert "みどり通り" not in text and "30,000" in text
        batch = client.post(f"{PATH}/batch/{extension}.zip")
        assert len(ZipFile(BytesIO(batch.content)).namelist()) == 2
    total = client.post(PATH + "/combined.pdf")
    assert len(PdfReader(BytesIO(total.content)).pages) == 2
    assert client.post(PATH + "/letters/t3/state", json={"state": "mailed", "token": preview["token"]}).status_code == 409
    assert client.post(PATH + "/letters/t3/state", json={"state": "printed", "token": preview["token"]}).status_code == 200
    assert client.post(PATH + "/letters/t3/state", json={"state": "mailed", "token": preview["token"]}).status_code == 200
    assert "みどり通り" in client.get(PATH + "/addresses.csv").text
