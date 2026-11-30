from datetime import date
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook

PATH = "/api/months/2026-11"


def workbook_file(*rows):
    book = Workbook()
    sheet = book.active
    sheet.append(["取引番号", "入金日", "振込名義", "振込金額"])
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return ("bank.xlsx", buffer.getvalue())


def test_excel_preview_confirm_and_duplicate(client):
    file = workbook_file(
        ("matched", date(2026, 11, 27), "タカハシミサキ", 75000),
        ("partial", date(2026, 11, 27), "サトウケンタ", 10000),
        ("unmatched", date(2026, 11, 27), "架空の振込", 1234),
    )
    original = client.get(PATH).json()
    preview = client.post(PATH + "/import-preview", files={"file": file}).json()
    assert preview["counts"] == {"matched": 1, "duplicate": 0, "unresolved": 1, "mismatch": 1}
    assert preview["can_import"]
    assert client.get(PATH).json() == original
    confirmed = client.post(PATH + "/imports", files={"file": file}, data={"preview_token": preview["token"]})
    assert confirmed.status_code == 200
    assert confirmed.json()["imports"][0]["source"] == "xlsx"
    repeated = client.post(PATH + "/import-preview", files={"file": file}).json()
    assert repeated["counts"]["duplicate"] == 3
    assert not repeated["can_import"]


def test_japanese_csv_and_stale_preview(client):
    file = ("bank.csv", ("取引番号,振込日,お預り金額,振込人\n"
            "unused,2026/11/27,1200,テスト\n").encode("cp932"))
    preview = client.post(PATH + "/import-preview", files={"file": file}).json()
    assert preview["counts"]["unresolved"] == 1
    other = workbook_file(("another", date(2026, 11, 27), "サトウケンタ", 2000))
    assert client.post(PATH + "/imports", files={"file": other}).status_code == 200
    result = client.post(PATH + "/imports", files={"file": file}, data={"preview_token": preview["token"]})
    assert result.status_code == 409
    assert "再プレビュー" in result.json()["detail"]


def test_excel_rejects_formulas_and_oversized_archive(client):
    formula = workbook_file(("formula", date(2026, 11, 27), "架空の振込", "=1+1"))
    response = client.post(PATH + "/import-preview", files={"file": formula})
    assert response.status_code == 400
    assert "数式" in response.json()["detail"]
    archive = BytesIO()
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as zip_file:
        zip_file.writestr("xl/worksheet.xml", b" " * 12_000_001)
    response = client.post(PATH + "/import-preview", files={"file": ("oversize.xlsx", archive.getvalue())})
    assert response.status_code == 400
    assert client.get(PATH).json()["imports"] == []


def test_excel_external_links_and_out_of_range_columns_are_rejected(client):
    for kind in ("link", "sparse"):
        book = Workbook()
        sheet = book.active
        sheet.append(["取引番号", "入金日", "振込名義", "振込金額"])
        sheet.append(["fixture", date(2026, 11, 26), "架空名義", 100])
        if kind == "link":
            sheet["C2"].hyperlink = "https://example.invalid/fictional"
        else:
            sheet["AX2"] = "範囲外"
            sheet["AY2"] = "範囲外"
        buffer = BytesIO()
        book.save(buffer)
        response = client.post(PATH + "/import-preview", files={"file": ("bank.xlsx", buffer.getvalue())})
        assert response.status_code == 400
        assert ("外部リンク" if kind == "link" else "上限") in response.json()["detail"]
