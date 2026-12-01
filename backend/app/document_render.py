"""Shared offline Japanese document rendering."""
from io import BytesIO
from xml.sax.saxutils import escape

from docx import Document
from docx.shared import Mm, Pt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer

from .owner_output import FONT


def pdf(documents):
    stream = BytesIO()
    story = []
    heading = ParagraphStyle("heading", fontName=FONT, fontSize=20, leading=29, wordWrap="CJK",
                             textColor=colors.HexColor("#142B40"), spaceAfter=15)
    body = ParagraphStyle("body", fontName=FONT, fontSize=10, leading=17, wordWrap="CJK",
                          textColor=colors.HexColor("#142B40"), spaceAfter=3)
    for index, (title, lines, logo) in enumerate(documents):
        if index:
            story.append(PageBreak())
        if logo:
            graphic = Image(BytesIO(logo))
            scale = min(48 / graphic.imageWidth, 48 / graphic.imageHeight)
            graphic.drawWidth = graphic.imageWidth * scale
            graphic.drawHeight = graphic.imageHeight * scale
            graphic.hAlign = "LEFT"
            story.extend([graphic, Spacer(1, 8)])
        story.append(Paragraph(escape(title), heading))
        for line in lines:
            safe = escape(str(line)).replace("\n", "<br/>")
            story.append(Paragraph(safe, body) if safe else Spacer(1, 8))
    SimpleDocTemplate(stream, pagesize=A4, leftMargin=48, rightMargin=48,
                      title="KAISOL RentFlow").build(story)
    return stream.getvalue()


def word(title, lines, logo=None, *, paginate=False):
    output = BytesIO()
    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.top_margin = section.bottom_margin = Mm(19)
    section.left_margin = section.right_margin = Mm(19)
    document.styles["Normal"].font.size = Pt(11)
    if logo:
        document.add_picture(BytesIO(logo), width=Mm(18))
    document.add_heading(title, 0)
    pages = lines if paginate else [lines]
    for index, page in enumerate(pages):
        if index:
            document.add_page_break()
        for line in page:
            document.add_paragraph(str(line))
    document.save(output)
    return output.getvalue()
