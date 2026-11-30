"""Calendar and sample files for the isolated sales presentation workspace."""
import csv
from datetime import date
from io import StringIO
import os

from .demo import TENANTS

FIXTURE_MONTHS = ("2026-11", "2026-10", "2026-09")


def demo_date():
    value = os.environ.get("RENTFLOW_SALES_DATE")
    return date.fromisoformat(value) if value else None


def months():
    today = demo_date()
    if today is None:
        return FIXTURE_MONTHS
    index = today.year * 12 + today.month - 1
    return tuple(f"{offset // 12:04}-{offset % 12 + 1:02}" for offset in range(index, index - 3, -1))


def sample_csv(month):
    today = demo_date()
    day = min(today.day, 29) if today and today.isoformat().startswith(month) else 25
    received = f"{month}-{day:02}"
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("id", "date", "payer", "amount"))
    tenant = TENANTS[4]
    writer.writerow((f"sales-{month}-matched", received, tenant.aliases[0], tenant.expected))
    writer.writerow((f"sales-{month}-review", received, "カクウデモフメイ", 1200))
    return "\ufeff" + output.getvalue()
