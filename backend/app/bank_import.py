"""Read bounded bank CSV and plain XLSX files without evaluating formulas."""
import csv
from datetime import date, datetime
from io import BytesIO, StringIO
from pathlib import PurePosixPath
import re
from zipfile import BadZipFile, ZipFile

from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException
from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_to_tuple
from openpyxl.utils.exceptions import InvalidFileException

from .core import parse_payments_csv


def read(filename, raw, headers):
    if filename.lower().endswith(".csv"):
        return parse_payments_csv(raw, headers)
    return parse_payments_csv(tabular_bytes(filename, raw), headers)


def tabular_bytes(filename, raw):
    if filename.lower().endswith(".csv"):
        if len(raw) > 2_000_000:
            raise ValueError("CSVファイルは2 MBまでです。")
        return raw
    if not filename.lower().endswith(".xlsx"):
        raise ValueError("CSVまたはExcel（.xlsx）を選択してください。")
    if len(raw) > 2_000_000:
        raise ValueError("Excelファイルは2 MBまでです。")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            parts = archive.infolist()
            names = [part.filename for part in parts]
            if (len(parts) > 128 or len(set(names)) != len(names)
                    or sum(part.file_size for part in parts) > 12_000_000):
                raise ValueError("Excelファイルの展開サイズまたは構造が上限を超えています。")
            for part in parts:
                name = part.filename.lower()
                path = PurePosixPath(name)
                if (path.is_absolute() or ".." in path.parts or "\\" in name or part.flag_bits & 1
                        or any(marker in name for marker in ("vbaproject", "externallinks", "embeddings", "activex"))):
                    raise ValueError("暗号化、マクロ、外部リンク、埋め込みを含むExcelは取り込めません。")
                if name.endswith((".rels", ".xml")):
                    validate_part(archive.read(part), relationships=name.endswith(".rels"))
        workbook = load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
        try:
            if len(workbook.worksheets) != 1:
                raise ValueError("明細シート1枚のExcelファイルを使用してください。")
            sheet = workbook.worksheets[0]
            sheet.reset_dimensions()
            output = StringIO()
            writer = csv.writer(output)
            for index, row in enumerate(sheet.rows):
                if index > 10000 or len(row) > 48:
                    raise ValueError("Excelの行数または列数が上限を超えています。")
                if any(cell.data_type in {"f", "e"} for cell in row):
                    raise ValueError("数式やエラーセルを含むExcelは取り込めません。値に変換してください。")
                values = [cell.value for cell in row]
                if not any(value is not None for value in values):
                    continue
                writer.writerow([value.date().isoformat() if isinstance(value, datetime)
                                 else value.isoformat() if isinstance(value, date) else value for value in values])
            return output.getvalue().encode()
        finally:
            workbook.close()
    except (BadZipFile, DefusedXmlException, InvalidFileException, KeyError, TypeError, SyntaxError, OSError, OverflowError, IndexError) as exc:
        raise ValueError("Excelファイルを読み取れません。") from exc


def validate_part(content, *, relationships):
    root = fromstring(content, forbid_dtd=True)
    if relationships:
        if any(element.attrib.get("TargetMode", "").casefold() == "external" for element in root):
            raise ValueError("外部リンクを含むExcelは取り込めません。")
        return
    if root.tag.rsplit("}", 1)[-1] != "worksheet":
        return
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag == "f":
            raise ValueError("数式を含むExcelは取り込めません。値に変換してください。")
        if tag == "row" and not re.fullmatch(r"[0-9]{1,5}", element.attrib.get("r", "1")):
            raise ValueError("Excelの行番号が上限を超えています。")
        if tag == "row" and int(element.attrib.get("r", "1")) > 10001:
            raise ValueError("Excelの行番号が上限を超えています。")
        if tag == "c":
            coordinate = element.attrib.get("r", "")
            if not re.fullmatch(r"[A-Z]{1,3}[0-9]{1,5}", coordinate):
                raise ValueError("Excelのセル範囲を確認してください。")
            row, column = coordinate_to_tuple(coordinate)
            if row > 10001 or column > 48:
                raise ValueError("Excelのセル範囲が上限を超えています。")
