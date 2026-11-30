"""Canonical, offline exports; adapters for vendor-specific imports belong at this boundary."""
import csv
from io import BytesIO, StringIO

from openpyxl import Workbook

from .spreadsheet import csv_cell

SCHEMAS = {
    "properties": (("property_id", "name", "owner_id"),
                   "SELECT id,name,owner_id FROM properties ORDER BY id"),
    "units": (("unit_id", "property_id", "room", "tenant_name", "phone"),
              "SELECT id,property_id,room,name,phone FROM units ORDER BY id"),
    "owners": (("owner_id", "name"), "SELECT id,name FROM owners ORDER BY id"),
    "receivables": (("month", "unit_id", "due_date", "expected_yen"),
                    "SELECT month,unit_id,due_date,amount FROM receivables ORDER BY month,unit_id"),
}


def export(db, dataset, extension):
    headers, query = SCHEMAS[dataset]
    if extension == "csv":
        target = StringIO(newline="")
        writer = csv.writer(target)
        writer.writerow(headers)
        writer.writerows(map(csv_cell, row) for row in db.execute(query))
        return ("\ufeff" + target.getvalue()).encode()
    book = Workbook()
    sheet = book.active
    sheet.title = dataset
    sheet.append(headers)
    for row in db.execute(query):
        sheet.append(list(row))
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()
