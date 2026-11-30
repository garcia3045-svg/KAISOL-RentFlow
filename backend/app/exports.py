"""Offline PDF and Excel exports for the monthly remittance preview."""
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import SimpleDocTemplate, Spacer, Table, TableStyle

HEADERS = ("オーナー", "物件", "回収額（円）", "手数料（円）", "送金予定額（円）")
KEYS = ("owner", "property_name", "collected", "fee", "net")
NAVY = "142B40"
EMERALD = "087E70"
JP_FONT = "HeiseiKakuGo-W5"
pdfmetrics.registerFont(UnicodeCIDFont(JP_FONT))


def statement_rows(statements):
    return [tuple(statement[key] for key in KEYS) for statement in statements]


def excel(month, statements):
    output = BytesIO()
    book = Workbook()
    sheet = book.active
    sheet.title = "送金明細"
    sheet.append([f"オーナー送金明細  {month}"])
    sheet.merge_cells("A1:E1")
    sheet["A1"].font = Font(size=16, bold=True, color=NAVY)
    sheet.append(["架空データ / 確定済み送金予定額"])
    sheet.append(HEADERS)
    for row in statement_rows(statements):
        sheet.append(row)
        for column in (1, 2):
            # openpyxl infers formula cells from strings beginning with "=".
            sheet.cell(sheet.max_row, column).data_type = "s"
    for cell in sheet[3]:
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.font = Font(color="FFFFFF", bold=True)
    for row in sheet.iter_rows(min_row=4, min_col=3, max_col=5):
        for cell in row:
            cell.number_format = '#,##0'
            cell.alignment = Alignment(horizontal="right")
    for column, width in zip("ABCDE", (28, 30, 18, 18, 22)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "C4"
    sheet.auto_filter.ref = sheet.dimensions.replace("A1", "A3")
    book.save(output)
    return output.getvalue()


def pdf(month, statements):
    output = BytesIO()
    title = Table([[f"オーナー送金明細   {month}"], ["架空データ / 確定済み送金予定額"]], colWidths=[480])
    title.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), JP_FONT),
        ("FONTSIZE", (0, 0), (0, 0), 18),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.white),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(f"#{NAVY}")),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    table = Table([HEADERS, *[
        (owner, property_name, f"{gross:,}", f"{fee:,}", f"{net:,}")
        for owner, property_name, gross, fee, net in statement_rows(statements)
    ]], colWidths=[110, 110, 80, 80, 100], repeatRows=1)
    table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), JP_FONT),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{EMERALD}")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F0F5F8")]),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    SimpleDocTemplate(output, pagesize=A4, title=f"RentFlow {month}", author="KAISOL RentFlow").build(
        [title, Spacer(1, 16), table]
    )
    return output.getvalue()
