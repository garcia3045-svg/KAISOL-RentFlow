"""Preserve text as data in spreadsheet-compatible exports."""
from unicodedata import normalize

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


def csv_cell(value):
    if isinstance(value, str) and (
        value.startswith(FORMULA_PREFIXES) or normalize("NFKC", value).lstrip().startswith(FORMULA_PREFIXES)
    ):
        return "'" + value
    return value
