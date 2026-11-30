import importlib.util
from io import BytesIO
from pathlib import Path
import sqlite3

from openpyxl import load_workbook
import pytest

from app import exports, sales, storage
from app.spreadsheet import csv_cell


def test_rolling_calendar_year_boundary_and_repeatable_seeding(monkeypatch, tmp_path):
    monkeypatch.setenv("RENTFLOW_DATABASE", str(tmp_path / "ledger.sqlite3"))
    monkeypatch.setenv("RENTFLOW_SALES_DATE", "2027-01-02")
    storage.initialize()
    assert sales.months() == ("2027-01", "2026-12", "2026-11")
    current = storage.snapshot("2027-01")
    assert current["portfolio"] == {"units": 300, "owners": 30}
    assert current["as_of"] == "2027-01-02"
    assert len(current["daily_collected"]) == 2
    assert current["unresolved"] == []
    assert storage.snapshot("2026-12")["summary"]["overdue_count"] > 0
    assert "\ufeffid,date,payer,amount" in sales.sample_csv("2027-01")
    assert "2027-01-02" in sales.sample_csv("2027-01")

    monkeypatch.setenv("RENTFLOW_SALES_DATE", "2027-02-01")
    storage.initialize()
    assert storage.snapshot("2027-01")["as_of"] == "2027-01-31"
    assert storage.snapshot("2027-02")["portfolio"]["units"] == 300


def test_offline_backup_reset_and_restore(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parents[2] / "scripts" / "sales_demo.py"
    spec = importlib.util.spec_from_file_location("sales_launcher", path)
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    data = tmp_path / "data"
    credentials = launcher.prepare_data(data)
    original = credentials.read_bytes()
    monkeypatch.setenv("RENTFLOW_DATABASE", str(data / "ledger.sqlite3"))
    for filename in ("ledger.sqlite3", "ledger.sqlite3.auth", "ledger.sqlite3.other"):
        with sqlite3.connect(data / filename) as db:
            db.execute("CREATE TABLE fixture (value INTEGER)")
            db.execute("INSERT INTO fixture VALUES (300)")
            if filename.endswith(".auth"):
                db.execute("CREATE TABLE sessions (token TEXT)")
                db.execute("INSERT INTO sessions VALUES ('fake-session')")
        db.close()

    archive = launcher.maintain(tmp_path, "backup")
    reset = launcher.maintain(tmp_path, "reset")
    assert not data.exists()
    assert reset.is_dir()
    assert launcher.prepare_data(data).read_bytes() != original
    assert launcher.maintain(tmp_path, "restore", archive) == data
    assert credentials.read_bytes() == original
    for filename in ("ledger.sqlite3", "ledger.sqlite3.auth", "ledger.sqlite3.other"):
        with sqlite3.connect(data / filename) as db:
            assert db.execute("SELECT value FROM fixture").fetchone()[0] == 300
            if filename.endswith(".auth"):
                assert db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
        db.close()
    with pytest.raises(ValueError):
        launcher.maintain(tmp_path, "restore", data)


def test_spreadsheet_text_types_and_csrf(client):
    assert csv_cell(" =1+1") == "' =1+1"
    assert csv_cell("＝1+1") == "'＝1+1"
    assert csv_cell(-100) == -100
    sheet = load_workbook(BytesIO(exports.excel("2026-11", [{
        "owner": "=1+1", "property_name": "+架空物件", "collected": 200, "fee": 10, "net": 190,
    }])))
    assert sheet.active["A4"].data_type == sheet.active["B4"].data_type == "s"
    assert sheet.active["C4"].data_type == "n"
    assert client.post("/api/auth/logout", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get("/api/auth/me").status_code == 200
