from io import BytesIO

from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from app import document_render
from app.main import app

ROOT = "/api/legal"
HEADERS = {"X-RentFlow-Request": "1"}
DATA = {
    "title": "架空売買A", "seller": "架空売主", "buyer": "架空買主", "property": "架空物件 302号室",
    "price": 28000000, "deposit": 1000000, "contract_date": "2026-11-20", "settlement_date": "2026-12-10",
    "delivery_date": "2026-12-15", "special": "架空の引渡確認", "assignee": "demo-accounting",
    "examiner": "demo-reviewer", "progress": "準備中",
}


def create(client):
    response = client.post(ROOT + "/cases", json=DATA)
    assert response.status_code == 200
    return f'{ROOT}/cases/{response.json()["id"]}'


def version(client, path, kind, source="generate", **kwargs):
    response = client.post(path + "/versions", json={"kind": kind, "source": source, "reason": "架空の版を保存", **kwargs})
    assert response.status_code == 200, response.text
    return response.json()


def login(client, passwords, username):
    assert client.post("/api/auth/login", json={"username": username, "password": passwords[username]}).status_code == 200


def test_checks_diff_restore_download_and_approval(client, passwords):
    path = create(client)
    disclosure = version(client, path, "disclosure")
    initial = version(client, path, "contract")
    edited = version(client, path, "contract", "edit", expected=initial["id"],
                     content=initial["content"].replace("28000000", "27000000").replace("架空買主", "架空別当事者"))
    assert any(issue["code"] == "cross" and issue["target"] == "売買価格" for issue in edited["issues"])
    assert any(issue["code"] == "mismatch" and issue["target"] == "買主" for issue in edited["issues"])
    diff_query = {"before": initial["id"], "after": edited["id"], "unit": "character"}
    assert any(row["kind"] == "replace" for row in client.get(path + "/diff", params=diff_query).json()["changes"])
    assert "変更差分レポート" in PdfReader(BytesIO(client.get(path + "/diff.pdf", params=diff_query).content)).pages[0].extract_text()
    latest = version(client, path, "contract", "restore", expected=edited["id"], origin=initial["id"])
    assert latest["content"] == initial["content"] and latest["issues"] == []
    action = f'{path}/versions/{latest["id"]}/decision'
    with TestClient(app, headers=HEADERS, base_url="https://testserver") as actor:
        login(actor, passwords, "demo-accounting")
        assert actor.post(action, json={"action": "submit", "reason": "確認依頼"}).status_code == 200
        assert actor.post(action, json={"action": "approve", "reason": "権限外"}).status_code == 403
        login(actor, passwords, "demo-reviewer")
        assert actor.post(action, json={"action": "approve", "reason": "架空資料を確認"}).status_code == 200
        login(actor, passwords, "demo-accounting")
        assert actor.post(action, json={"action": "finalize", "reason": "担当者が内容を確認"}).status_code == 200
    raw = client.get(f'{path}/versions/{latest["id"]}/download.docx').content
    text = "\n".join(p.text for p in Document(BytesIO(raw)).paragraphs)
    assert "架空案件の検証用" in text and "変更・承認履歴" in text and "確定" not in text.splitlines()[1]
    version(client, path, "contract", "edit", expected=latest["id"], content=edited["content"])
    frozen = client.get(f'{path}/versions/{latest["id"]}').json()
    assert frozen["status"] == "finalized" and frozen["content"] == latest["content"]
    assert client.get(f'{path}/versions/{disclosure["id"]}/download.pdf').status_code == 200


def test_originals_company_isolation_and_manual_checks(client, passwords):
    path = create(client)
    raw = document_render.word("架空原本", ["買主：架空買主", "売買価格：100円"])
    uploaded = client.post(path + "/originals", params={"kind": "contract"}, files={"file": ("before.docx", raw)})
    assert uploaded.status_code == 200
    item = uploaded.json()["originals"][0]
    assert item["extraction"] == "テキスト抽出済み"
    assert client.get(f'{path}/originals/{item["id"]}/download').content == raw
    image_buffer = BytesIO()
    pdf = canvas.Canvas(image_buffer)
    pdf.rect(90, 90, 100, 100)
    pdf.showPage()
    pdf.save()
    scanned = client.post(path + "/originals", params={"kind": "contract"}, files={"file": ("image.pdf", image_buffer.getvalue())})
    assert scanned.json()["originals"][0]["version_id"] is None
    plain = document_render.pdf([("架空PDF", ["売主：架空売主"], None)])
    extracted = client.post(path + "/originals", params={"kind": "contract"}, files={"file": ("text.pdf", plain)})
    assert extracted.json()["originals"][0]["version_id"] is not None
    with TestClient(app, headers=HEADERS, base_url="https://testserver") as other:
        login(other, passwords, "demo-other")
        assert other.get(path, headers={"X-Organization": "kaisol"}).status_code == 404
        assert other.get(f'{path}/originals/{item["id"]}/download').status_code == 404
        login(other, passwords, "demo-viewer")
        assert other.post(ROOT + "/templates/contract", json={"body": "{seller}"}).status_code == 403


def test_major_issue_blocks_and_company_rule_provenance(client, passwords):
    path = create(client)
    version(client, path, "disclosure")
    initial = version(client, path, "contract")
    bad = version(client, path, "contract", "edit", expected=initial["id"],
                  content=initial["content"].replace("28000000", "15000"))
    action = f'{path}/versions/{bad["id"]}/decision'
    with TestClient(app, headers=HEADERS, base_url="https://testserver") as actor:
        login(actor, passwords, "demo-accounting")
        assert actor.post(action, json={"action": "submit", "reason": "確認依頼"}).status_code == 200
        login(actor, passwords, "demo-reviewer")
        assert actor.post(action, json={"action": "approve", "reason": "確認"}).status_code == 409
    rule = {"kind": "all", "target": "引渡確認", "text": "架空の追加記載", "reason": "社内確認",
            "candidate": "架空の追加記載", "severity": "expert", "references_law": True}
    assert client.post(ROOT + "/rules", json=rule).status_code == 400
    rule["basis"] = {"reference": "架空の根拠ラベル", "source": "架空の検証出典", "condition": "検証のみ", "verified": "2026-01-01"}
    assert client.post(ROOT + "/rules", json=rule).status_code == 200
    review = client.get(f'{path}/versions/{bad["id"]}').json()["issues"]
    assert next(row for row in review if row["code"] == "company")["basis"]["source"] == "架空の検証出典"


def test_work_queue_uses_latest_document_status_and_company_scope(client, passwords):
    path = create(client)
    first = version(client, path, "contract")
    version(client, path, "disclosure")
    action = f'{path}/versions/{first["id"]}/decision'
    with TestClient(app, headers=HEADERS, base_url="https://testserver") as actor:
        login(actor, passwords, "demo-accounting")
        assert actor.post(action, json={"action": "submit", "reason": "架空の確認依頼"}).status_code == 200
        queue = actor.get(ROOT + "/work-queue").json()
        assert {row["kind"]: row["status"] for row in queue[0]["documents"]} == {
            "contract": "pending", "disclosure": "draft",
        }
        login(actor, passwords, "demo-other")
        assert actor.get(ROOT + "/work-queue").json() == []
        login(actor, passwords, "demo-cs")
        assert actor.get(ROOT + "/work-queue").status_code == 403
    version(client, path, "contract", "edit", expected=first["id"], content=first["content"] + "\n架空の追記")
    queue = client.get(ROOT + "/work-queue").json()
    assert all(document["status"] == "draft" for document in queue[0]["documents"])
