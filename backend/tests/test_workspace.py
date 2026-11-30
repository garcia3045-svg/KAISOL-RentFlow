from fastapi.testclient import TestClient

from app import auth
from app.main import app

HEADERS = {"X-RentFlow-Request": "1"}
PATH = "/api/months/2026-11"


def login(client, passwords, name):
    response = client.post("/api/auth/login", json={"username": name, "password": passwords[name]})
    assert response.status_code == 200
    assert "HttpOnly" in response.headers["set-cookie"] and "Secure" in response.headers["set-cookie"]
    return response.json()


def test_security_headers_sessions_and_audit(client, passwords):
    with TestClient(app, headers=HEADERS, base_url="https://testserver") as anonymous:
        assert anonymous.get(PATH).status_code == 401
        assert anonymous.get("/api/demo").status_code == 401
        assert anonymous.post("/api/auth/login", headers={"X-RentFlow-Request": ""}, json={
            "username": "demo-viewer", "password": passwords["demo-viewer"],
        }).status_code == 403
        for _ in range(5):
            assert anonymous.post("/api/auth/login", json={
                "username": "demo-viewer", "password": "synthetic-invalid",
            }).status_code == 401
        assert anonymous.post("/api/auth/login", json={
            "username": "demo-viewer", "password": passwords["demo-viewer"],
        }).status_code == 429
        login(anonymous, passwords, "demo-accounting")
        token = anonymous.cookies[auth.COOKIE]
        with auth.connect() as db:
            assert db.execute("SELECT digest FROM users WHERE username='demo-accounting'").fetchone()[0] != passwords["demo-accounting"].encode()
            assert db.execute("SELECT 1 FROM sessions WHERE token=?", (token,)).fetchone() is None
        assert anonymous.post("/api/auth/logout").status_code == 200
        assert anonymous.get(PATH, headers={"Cookie": f"{auth.COOKIE}={token}"}).status_code == 401
        login(anonymous, passwords, "demo-accounting")
        token = anonymous.cookies[auth.COOKIE]
        with auth.connect() as db:
            db.execute("UPDATE sessions SET expires=0 WHERE token=?", (auth.token_hash(token),))
        assert anonymous.get(PATH).status_code == 401
    activity = client.get("/api/auth/activity").json()
    assert any(event["operation"] == "login" and event["outcome"] == 429 for event in activity)
    assert any(event["operation"].endswith("/api/auth/logout") for event in activity)


def test_financial_roles_and_cross_company_access(client, passwords):
    with TestClient(app, headers=HEADERS, base_url="https://testserver") as member:
        assert login(member, passwords, "demo-viewer")["role"] == "viewer"
        row = member.get(PATH).json()["statements"][0]
        revisions = {row["property_id"]: row["revision"]}
        assert member.post(PATH + "/statement-actions", json={
            "action": "submit", "revisions": revisions, "actor": "demo-admin",
        }).status_code == 403
        assert member.get("/api/auth/activity").status_code == 403
        assert member.get(PATH + "/paper-candidates?q=佐藤").status_code == 403

        login(member, passwords, "demo-accounting")
        assert member.post(PATH + "/statement-actions", json={"action": "submit", "revisions": revisions}).status_code == 200
        assert member.post(PATH + "/statement-actions", json={
            "action": "approve", "revisions": revisions, "actor": "demo-reviewer",
        }).status_code == 403
        login(member, passwords, "demo-reviewer")
        assert member.post(PATH + "/statement-actions", json={"action": "approve", "revisions": revisions}).status_code == 200
        assert member.post(PATH + "/paper-entries", json={
            "reference": "SYN", "unit_id": "t3", "received": "2026-11-29", "amount": 1500,
        }).status_code == 403

        login(member, passwords, "demo-other")
        other = member.get(PATH, headers={"X-Organization": "kaisol"}).json()
        assert other["statements"][0]["status"] == "draft"
        assert member.get(PATH + "/statements.xlsx").status_code == 409
        assert not any(event["username"] == "demo-reviewer" for event in member.get("/api/auth/activity").json())
    assert client.get(PATH).json()["statements"][0]["status"] == "approved"


def test_paper_payment_uses_existing_audit_and_approval(client):
    candidates = client.get(PATH + "/paper-candidates", params={"q": "サトウケンタ"}).json()
    assert [row["id"] for row in candidates] == ["t3"]
    before = client.get(PATH).json()
    row = before["statements"][0]
    for action in ("submit", "approve"):
        assert client.post(PATH + "/statement-actions", json={
            "action": action, "revisions": {row["property_id"]: row["revision"]},
        }).status_code == 200
    payment = {"reference": "PAPER-A", "unit_id": "t3", "received": "2026-11-30", "amount": 12345}
    saved = client.post(PATH + "/paper-entries", json=payment).json()
    assert saved["summary"]["collected"] == before["summary"]["collected"] + 12345
    assert saved["statements"][0]["status"] == "draft"
    assert saved["imports"][0]["source"] == "paper"
    assert saved["imports"][0]["username"] == "demo-admin"
    assert client.post(PATH + "/paper-entries", json=payment).status_code == 409
    assert client.post(PATH + "/imports", files={
        "file": ("paper.csv", "id,date,payer,amount\nPAPER-A,2026-11-30,サトウケンタ,12345\n".encode()),
    }).status_code == 409


def test_support_isolation_and_approved_handoff(client, passwords):
    route = "/api/support/tickets"
    with TestClient(app, headers=HEADERS, base_url="https://testserver") as visitor:
        login(visitor, passwords, "demo-viewer")
        opened = visitor.post(route, json={
            "product": "rentflow", "topic": "import", "category": "bug",
            "description": "架空課題 demo@example.invalid 090-0000-1234. Free text stays local.",
        })
        assert opened.status_code == 201
        ticket = opened.json()[0]
        assert "example.invalid" not in ticket["description"]
        assert "090-" not in ticket["description"]
        path = f"{route}/{ticket['id']}"
        assert visitor.post(path + "/decision", json={"action": "approve"}).status_code == 403

        login(visitor, passwords, "demo-other")
        assert visitor.get(route).json() == []
        assert visitor.get(path + "/handoff").status_code == 404
        assert visitor.post(path + "/decision", json={"action": "approve"}).status_code == 404

        login(visitor, passwords, "demo-cs")
        assert visitor.get(PATH).status_code == 403
        assert visitor.get(path + "/handoff").status_code == 404
        analysis = {"category": "bug", "topic": "import", "resolution": "development", "priority": "high",
                    "impact": "multiple", "proposal": "架空の改善案。", "risk": "low", "effort": 3}
        assert visitor.post(path + "/analysis", json=analysis).json()[0]["status"] == "pending"
        assert visitor.post(path + "/decision", json={"action": "approve"}).status_code == 403

        assert client.post(path + "/decision", json={"action": "completed"}).status_code == 409
        for action in (
            "hold", "approve", "development", "qa", "qa_failed", "qa", "release_review",
            "release_held", "reconsider_release", "release_approved", "completed",
        ):
            assert client.post(path + "/decision", json={"action": action}).status_code == 200
        task = client.get(path + "/handoff").json()
        assert task == {"ticket_id": ticket["id"], "product": "rentflow", "category": "bug",
                        "scope": "import", "stage": "completed", "github": "unconnected",
                        "automation": "unconnected", "release": "manual_only", "notification": "portal_only"}
        login(visitor, passwords, "demo-viewer")
        visible = visitor.get(route).json()[0]
        assert visible["status"] == "completed"
        assert "proposal" not in visible and "actor" not in visible["history"][0]


def test_faq_resolution_and_grouping_use_product_topic_and_category(client, passwords):
    route = "/api/support/tickets"
    def create(topic):
        return client.post(route, json={
            "product": "rentflow", "topic": topic, "category": "howto", "description": "架空の操作質問",
        }).json()[0]["id"]
    first, duplicate, unrelated = create("import"), create("import"), create("contact")
    with TestClient(app, headers=HEADERS, base_url="https://testserver") as staff:
        login(staff, passwords, "demo-cs")
        analysis = {"category": "howto", "topic": "import", "resolution": "existing", "priority": "medium",
                    "impact": "single", "proposal": "", "risk": "low", "effort": 1}
        assert staff.post(f"{route}/{first}/analysis", json=analysis).status_code == 200
        path = f"{route}/{duplicate}/analysis"
        assert staff.post(path, json={**analysis, "parent": unrelated}).status_code == 400
        grouped = staff.post(path, json={**analysis, "parent": first})
        assert grouped.status_code == 200
        result = {ticket["id"]: ticket for ticket in grouped.json()}
        assert result[first]["status"] == "answered"
        assert "CSV" in result[first]["faq"]
        assert result[duplicate]["status"] == "grouped"
        assert result[duplicate]["parent_status"] == "answered"
