from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import app

PATH = "/api/months/2026-11"


def upload(client, pid, payer, amount=1200):
    return client.post(PATH + "/imports", files={"file": (
        "operations.csv", f"id,date,payer,amount\n{pid},2026-11-27,{payer},{amount}\n".encode(),
    )})


def task(client, pid, action="matched", version=0, unit="t5", register=False):
    return client.post(PATH + "/payment-review", json={
        "payment_id": pid, "action": action, "version": version, "unit_id": unit,
        "reason": "架空の取引を確認", "register_alias": register,
    })


def statement(client, action, ids):
    data = client.get(PATH).json()
    rows = [row for row in data["statements"] if row["property_id"] in ids]
    return client.post(PATH + "/statement-actions", json={
        "action": action, "revisions": {row["property_id"]: row["revision"] for row in rows},
        "versions": {row["property_id"]: row["history"][0]["id"] if row["history"] else 0 for row in rows},
    })


def sign_in(client, passwords, username):
    assert client.post("/api/auth/login", json={"username": username, "password": passwords[username]}).status_code == 200


def test_manual_matching_correction_and_prospective_alias(client, passwords):
    payer = "カクウタカハシカゾク"
    assert upload(client, "original", payer, 4500).status_code == 200
    assert "t5" in client.get(PATH).json()["review_cases"][0]["candidates"]
    assert upload(client, "old", payer, 1000).status_code == 200
    before = client.get(PATH).json()["summary"]["collected"]
    assert statement(client, "submit", {"B"}).status_code == 200
    assert statement(client, "approve", {"B"}).status_code == 200
    first = task(client, "original", register=True)
    assert first.status_code == 200
    saved = first.json()
    assert saved["summary"]["collected"] == before + 4500
    assert saved["statements"][1]["status"] == "draft"
    assert saved["statements"][1]["history"][0]["reason"].startswith("review:")
    cases = {row["id"]: row for row in saved["review_cases"]}
    assert cases["old"]["status"] == "pending"
    assert upload(client, "future-import", payer).json()["summary"]["collected"] == before + 5700

    with TestClient(app, headers={"X-RentFlow-Request": "1"}, base_url="https://testserver") as other:
        sign_in(other, passwords, "demo-other")
        result = upload(other, "other-import", payer).json()
        assert result["review_cases"][0]["status"] == "pending"
        assert task(other, "original", version=cases["original"]["version"]).status_code == 409

    assert task(client, "original", "excluded").status_code == 409
    corrected = task(client, "original", "excluded", version=cases["original"]["version"]).json()
    assert corrected["summary"]["collected"] == before + 1200
    assert corrected["excluded_amount"] == 4500
    assert upload(client, "after-correction", payer).json()["summary"]["collected"] == before + 1200


def test_shared_alias_holds_and_finalized_is_immutable(client):
    assert upload(client, "first", "カクウキョウユウ").status_code == 200
    assert task(client, "first", unit="t5", register=True).status_code == 200
    assert upload(client, "second", "カクウキョウユウ").status_code == 200
    second = task(client, "second", unit="t3", register=True)
    assert second.status_code == 200
    assert upload(client, "ambiguous", "カクウキョウユウ").json()["unresolved"][0]["reason"] == "ambiguous"
    held = task(client, "ambiguous", "held")
    assert held.status_code == 200
    assert held.json()["review_pending"] == 0
    for action in ("submit", "approve", "finalize"):
        assert statement(client, action, {"B"}).status_code == 200
    before = client.get(PATH).json()
    first = next(row for row in before["review_cases"] if row["id"] == "first")
    assert task(client, "first", "excluded", version=first["version"]).status_code == 409
    assert client.get(PATH).json() == before


def test_manual_review_and_bulk_competing_writes(client, passwords):
    assert upload(client, "concurrent", "カクウ競合").status_code == 200
    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(lambda _: task(client, "concurrent").status_code, range(2)))
    assert sorted(answers) == [200, 409]
    assert statement(client, "submit", {"A", "B"}).status_code == 200
    assert statement(client, "approve", {"A", "D03"}).status_code == 409
    with TestClient(app, headers={"X-RentFlow-Request": "1"}, base_url="https://testserver") as accountant:
        sign_in(accountant, passwords, "demo-accounting")
        assert statement(accountant, "approve", {"A", "B"}).status_code == 403
    rows = client.get(PATH).json()["statements"][:2]
    data = {"action": "approve", "revisions": {row["property_id"]: row["revision"] for row in rows},
            "versions": {row["property_id"]: row["history"][0]["id"] for row in rows}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(lambda _: client.post(PATH + "/statement-actions", json=data).status_code, range(2)))
    assert sorted(answers) == [200, 409]
    assert statement(client, "finalize", {"A", "B"}).status_code == 200


def test_contact_note_version_and_faq_clarification(client):
    payload = {"contacted": True, "note": "架空の折返し予定", "next_date": "2026-12-03", "version": 0}
    saved = client.post(PATH + "/contacts/t3", json=payload)
    assert saved.status_code == 200
    history = saved.json()["contacts"]["t3"][0]
    assert (history["note"], history["next_date"], history["contacted"]) == ("架空の折返し予定", "2026-12-03", 1)
    assert client.post(PATH + "/contacts/t3", json=payload).status_code == 409
    ticket = client.post("/api/support/tickets", json={
        "product": "rentflow", "category": "howto", "topic": "import", "description": "テスト",
    }).json()[0]
    assert ticket["faq"] is None and len(ticket["messages"]) == 2
    assert "どの画面" in ticket["messages"][-1]["content"]
    assert "CSV" not in ticket["messages"][-1]["content"]
    path = f"/api/support/tickets/{ticket['id']}/conversation"
    clarified = client.post(path, json={"content": "電話対応の操作を知りたい"}).json()[0]
    assert "滞納者一覧" in clarified["messages"][-1]["content"]
    assert client.post(path, json={"resolved": True}).json()[0]["resolved"]
    assert client.post(path, json={"content": "架空の追伸"}).status_code == 409
    assert not client.post(path, json={"resolved": False}).json()[0]["resolved"]


def test_sales_fixtures_cover_special_payments_and_all_statement_states(monkeypatch, tmp_path):
    from app import sales, storage
    from app.core import parse_payments_csv

    monkeypatch.setenv("RENTFLOW_DATABASE", str(tmp_path / "sales.sqlite3"))
    monkeypatch.setenv("RENTFLOW_SALES_DATE", "2026-11-30")
    storage.initialize()
    month = "2026-10"
    assert {row["status"] for row in storage.snapshot(month)["statements"]} == {
        "draft", "pending", "approved", "finalized",
    }
    payments = parse_payments_csv(sales.operations_csv(month).encode(), headers=None)
    preview = storage.preview_import(month, "operations.csv", payments)
    assert preview["counts"] == {"matched": 1, "mismatch": 2, "duplicate": 0, "unresolved": 3}
    assert preview["can_import"]
    assert next(row for row in preview["rows"] if row["id"].endswith("-shared"))["reason"] == "ambiguous"
    assert storage.record_import(month, "operations.csv", payments)[0] == "accepted"
    assert storage.preview_import(month, "operations.csv", payments)["counts"]["duplicate"] == 6
