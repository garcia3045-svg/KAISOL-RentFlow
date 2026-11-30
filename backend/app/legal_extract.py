"""Bounded, offline text extraction from legal originals."""
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from defusedxml.ElementTree import fromstring
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader


def extract(raw, extension):
    if extension == "docx":
        try:
            with ZipFile(BytesIO(raw)) as archive:
                contents = archive.infolist()
                if (len(contents) > 150 or len({item.filename for item in contents}) != len(contents)
                        or sum(item.file_size for item in contents) > 10_000_000):
                    return "", "展開サイズまたは構造が上限を超えます。"
                for info in contents:
                    name = info.filename.lower()
                    if (info.flag_bits & 1 or ".." in name.split("/") or "\\" in name or name.startswith("/")
                            or any(fragment in name for fragment in ("vbaproject", "activex", "embeddings"))):
                        return "", "暗号化・埋め込み・マクロが含まれます。"
                    if name.endswith((".xml", ".rels")):
                        root = fromstring(archive.read(info), forbid_dtd=True)
                        if name.endswith(".rels") and any(node.attrib.get("TargetMode", "").lower() == "external" for node in root):
                            return "", "外部リンクは取り込めません。"
            document = Document(BytesIO(raw))
            lines = []
            for item in document.iter_inner_content():
                if isinstance(item, Paragraph):
                    lines.append(item.text)
                elif isinstance(item, Table):
                    lines.extend("表｜" + "｜".join(cell.text.replace("\n", " ") for cell in row.cells)
                                 for row in item.rows)
            text = "\n".join(lines)
        except (BadZipFile, ValueError, KeyError, OSError, SyntaxError):
            return "", "Wordの原本を確認してください。"
    else:
        try:
            reader = PdfReader(BytesIO(raw))
            if reader.is_encrypted or len(reader.pages) > 30:
                return "", "暗号化PDFまたは30ページを超えるPDFは抽出対象外です。"
            pages = [page.extract_text() or "" for page in reader.pages]
            text = "\n".join(pages)
            if any(not page.strip() for page in pages):
                return "", "画像のみ、または抽出できないページがあります。原本の確認が必要です。"
        except Exception:
            return "", "PDFから安全にテキストを抽出できません。"
    if not text.strip() or len(text) > 50000:
        return "", "本文なし、抽出不能または文字数上限を超えています。"
    return text.strip(), "テキスト抽出済み"
