"""RentFlow's owner-facing PDF, Excel and ZIP formats."""
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .owner_documents import ITEM_NAMES

NAVY = "#142B40"
EMERALD = "#087E70"
FONT = "RentFlowJP"
pdfmetrics.registerFont(TTFont(FONT, str(Path(__file__).parent / "assets" / "NotoSansJP.ttf")))


def file_name(document, extension):
    return f'{document["number"]}.{extension}'


def amounts(document):
    return [(title, sum(item["amount"] for prop in document["properties"]
                        for item in prop["financial"]["items"] if item["kind"] == kind))
            for kind, title in ITEM_NAMES.items()]


def format_fee(fee):
    return f'{fee["value"] / 100:.2f}%' if fee["kind"] == "rate" else f'{fee["value"]:,} 円（定額）'


def excel(document):
    book = Workbook()
    sheet = book.active
    sheet.title = "賃料送金明細書"
    company = document["company"]

    def append(target, values):
        target.append(list(values))
        for cell in target[target.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
                cell.alignment = Alignment(wrap_text=True, vertical="center")
            elif isinstance(cell.value, int):
                cell.number_format = '#,##0;[Red]-#,##0'

    def heading(target):
        for cell in target[target.max_row]:
            cell.fill = PatternFill("solid", fgColor=NAVY[1:])
            cell.font = Font(color="FFFFFF", bold=True)

    append(sheet, ["賃料送金明細書"])
    heading(sheet)
    for values in (
        ("差引送金予定額（円）", document["net"]),
        ("明細書番号", document["number"]), ("対象年月", document["month"]),
        ("発行日", document["issued"]), ("オーナー", document["name"]),
        ("対象物件", "、".join(row["property_name"] for row in document["properties"])),
        ("賃料回収額", document["collected"]), ("管理手数料", document["fee"]),
        *amounts(document),
        ("備考", company["notes"]), ("管理会社", company["name"]), ("住所", company["address"]),
        ("電話", company["phone"]), ("メール", company["email"]), ("Powered by KAISOL RentFlow",),
    ):
        append(sheet, values)
    sheet["B2"].font = Font(size=22, bold=True, color=company["color"][1:])
    sheet.row_dimensions[2].height = 34
    for index in (6, 7, 14, 15, 16, 17, 18):
        sheet.row_dimensions[index].height = 42
    sheet.column_dimensions["A"].width = 26
    sheet.column_dimensions["B"].width = 58
    if company["logo"]:
        logo = ExcelImage(BytesIO(b64decode(company["logo"])))
        scale = min(135 / logo.width, 60 / logo.height, 1)
        logo.width, logo.height = logo.width * scale, logo.height * scale
        sheet.add_image(logo, "D2")

    detail = book.create_sheet("物件別収支")
    append(detail, ["対象物件", "賃料回収額", "手数料区分", "管理手数料", "差引送金予定額"])
    heading(detail)
    for prop in document["properties"]:
        append(detail, [prop["property_name"], prop["collected"], format_fee(prop["financial"]["fee"]), prop["fee"], prop["net"]])
    append(detail, ["対象物件", "収支区分", "項目名", "金額", "理由"])
    heading(detail)
    for prop in document["properties"]:
        for item in prop["financial"]["items"]:
            append(detail, [prop["property_name"], ITEM_NAMES[item["kind"]], item["name"], item["amount"], item["reason"]])
            detail.row_dimensions[detail.max_row].height = 36
    if company["show_rooms"]:
        room_sheet = book.create_sheet("部屋別明細")
        append(room_sheet, ["対象物件", "部屋", "請求額", "入金額", "未収額"])
        heading(room_sheet)
        for prop in document["properties"]:
            for room in prop["rooms"]:
                append(room_sheet, [prop["property_name"], room["room"], room["expected"], room["paid"], room["balance"]])
        room_sheet.auto_filter.ref = room_sheet.dimensions
    for target in book.worksheets[1:]:
        target.freeze_panes = "B2"
        for col, width in zip("ABCDE", (38, 17, 32, 19, 38)):
            target.column_dimensions[col].width = width
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def pdf(document):
    stream = BytesIO()
    company = document["company"]

    def paragraph(value, *, size=9, color=NAVY, right=False):
        text = escape(str(value)).replace("\n", "<br/>")
        style = ParagraphStyle("japanese", fontName=FONT, fontSize=size, leading=size * 1.45,
                               wordWrap="CJK", textColor=colors.HexColor(color))
        if right:
            style.alignment = TA_RIGHT
        return Paragraph(text or " ", style)

    def pair(label, value):
        return [paragraph(label), paragraph(value, right=True)]

    def table(rows, widths, *, header=False):
        result = LongTable(rows, colWidths=widths, repeatRows=1 if header else 0, splitInRow=1, hAlign="LEFT")
        result.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("ROWBACKGROUNDS", (0, int(header)), (-1, -1), [colors.white, colors.HexColor("#F3F7F8")]),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8F1F4") if header else colors.white),
            ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#DCE6EB")),
        ]))
        return result

    def icon():
        if company["logo"]:
            graphic = Image(BytesIO(b64decode(company["logo"])))
            scale = min(48 / graphic.imageWidth, 48 / graphic.imageHeight, 1)
            graphic.drawWidth = graphic.imageWidth * scale
            graphic.drawHeight = graphic.imageHeight * scale
            return graphic
        logo = Table([[paragraph("RF", size=19, color="#FFFFFF")]], colWidths=[40], rowHeights=[40])
        logo.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(company["color"])),
                                  ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        return logo

    def money(value):
        return f"{value:,} 円"

    width = 177 * mm
    story = [
        Table([[icon(), paragraph(company["name"], size=13)]], colWidths=[58, width - 58], hAlign="LEFT",
              style=[("VALIGN", (0, 0), (-1, -1), "MIDDLE")]),
        Spacer(1, 8), paragraph("賃料送金明細書", size=23), Spacer(1, 7),
        paragraph(f'明細書番号 {document["number"]}  /  対象年月 {document["month"]}  /  発行日 {document["issued"]}', size=8),
        Spacer(1, 8), paragraph(f'{document["name"]} 様', size=14),
        Spacer(1, 11),
    ]
    hero = Table([[paragraph("差引送金予定額", color="#FFFFFF"), paragraph(money(document["net"]), size=26, color="#FFFFFF", right=True)]],
                 colWidths=[width * .32, width * .68], hAlign="LEFT")
    hero.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(NAVY)),
                              ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 12),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                              ("TOPPADDING", (0, 0), (-1, -1), 10),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 10)]))
    story.extend([hero, Spacer(1, 8), table([
        pair("賃料回収額", money(document["collected"])), pair("管理手数料", money(document["fee"])),
        *[pair(title, money(value)) for title, value in amounts(document)],
    ], [width * .6, width * .4])])
    for prop in document["properties"]:
        story.extend([
            Spacer(1, 12), paragraph("対象物件  " + prop["property_name"], size=12, color=EMERALD),
            paragraph(f'賃料回収 {money(prop["collected"])}  /  手数料 {money(prop["fee"])}（{format_fee(prop["financial"]["fee"])}）'
                      f'  /  差引 {money(prop["net"])}'),
        ])
        if prop["financial"]["items"]:
            headings = [paragraph(text) for text in ("収支区分・項目", "金額", "理由")]
            rows = [[paragraph(ITEM_NAMES[item["kind"]] + " · " + item["name"]), paragraph(money(item["amount"]), right=True),
                     paragraph(item["reason"])] for item in prop["financial"]["items"]]
            story.extend([Spacer(1, 5), table([headings, *rows], [width * .36, width * .23, width * .41], header=True)])
        if company["show_rooms"] and prop["rooms"]:
            rows = [[paragraph(text) for text in ("部屋", "請求額", "入金額", "未収額")]]
            rows.extend([paragraph(row["room"]), *[paragraph(money(row[key]), right=True) for key in ("expected", "paid", "balance")]]
                        for row in prop["rooms"])
            story.extend([Spacer(1, 6), table(rows, [width / 4] * 4, header=True)])
    story.extend([
        Spacer(1, 12), paragraph("備考", size=11, color=EMERALD), paragraph(company["notes"]),
        Spacer(1, 8), paragraph(company["name"]), paragraph(company["address"]),
        paragraph(f'{company["phone"]}  /  {company["email"]}'),
    ])

    def footer(canvas, layout):
        canvas.setStrokeColor(colors.HexColor(company["color"]))
        canvas.line(16.5 * mm, 15 * mm, A4[0] - 16.5 * mm, 15 * mm)
        canvas.setFillColor(colors.HexColor(NAVY))
        canvas.setFont(FONT, 8)
        canvas.drawString(16.5 * mm, 10 * mm, "Powered by KAISOL RentFlow")
        canvas.drawRightString(A4[0] - 16.5 * mm, 10 * mm, f"{document['number']}   |   {layout.page}")

    layout = SimpleDocTemplate(stream, pagesize=A4, leftMargin=16.5 * mm, rightMargin=16.5 * mm,
                               topMargin=15 * mm, bottomMargin=21 * mm,
                               title="賃料送金明細書 " + document["number"], author="KAISOL RentFlow")
    layout.build(story, onFirstPage=footer, onLaterPages=footer)
    return stream.getvalue()


RENDERS = {"pdf": (pdf, "application/pdf"), "xlsx": (excel, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}


def package(documents, extension):
    stream = BytesIO()
    render, _ = RENDERS[extension]
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        for document in documents:
            archive.writestr(file_name(document, extension), render(document))
    return stream.getvalue()
