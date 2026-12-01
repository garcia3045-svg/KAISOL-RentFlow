"""Measure real requests in the optional Aoba workspace."""
from . import legal

SCHEMA = """
CREATE TABLE IF NOT EXISTS demo_timings (
    id INTEGER PRIMARY KEY, section TEXT NOT NULL, route TEXT NOT NULL, elapsed_ms REAL NOT NULL,
    outcome INTEGER NOT NULL, units INTEGER NOT NULL DEFAULT 0
);
"""


def section(path, method):
    if path.startswith("/api/master/") and method == "POST":
        return "master"
    if path.endswith(("/imports", "/import-preview", "/payment-review", "/paper-entries")):
        return "bank"
    if path.startswith("/api/collect/") and (method == "POST" or path.endswith("/preview")):
        return "collect"
    if "/statements." in path or path.endswith(("/statement-actions", "/document-rules")) or (
            "/owner-documents/" in path and path.endswith((".pdf", ".xlsx", ".zip"))):
        return "owner"
    if path.startswith("/api/legal/") and (
            method == "POST" or "/versions/" in path or path.endswith(("/diff", "/diff.pdf"))):
        return "legal"
    return None


def record(db, group, path, outcome, elapsed_ms, units):
    db.execute("INSERT INTO demo_timings(section,route,elapsed_ms,outcome,units) VALUES (?,?,?,?,?)",
               (group, path, elapsed_ms, outcome, units if outcome < 400 else 0))


def summarize(db, month, snapshot):
    timings = [dict(row) for row in db.execute("""
        SELECT section, COUNT(*) AS requests, ROUND(SUM(elapsed_ms), 2) AS total_ms,
               SUM(CASE WHEN outcome >= 400 THEN 1 ELSE 0 END) AS failures
        FROM demo_timings GROUP BY section
    """)]
    findings = 0
    versions = db.execute("""
        SELECT * FROM legal_versions
        WHERE id IN (SELECT MAX(id) FROM legal_versions GROUP BY case_id, kind)
    """).fetchall()
    for version in versions:
        findings += len(legal.checks(db, version["case_id"], dict(version)))
    def count(sql, *args):
        return db.execute(sql, args).fetchone()[0]

    bank_ids = {row[0] for row in db.execute("""
        SELECT p.id FROM payments p JOIN import_operators o ON o.import_id=p.import_id
        WHERE substr(p.date,1,7)=? AND o.source IN ('csv','xlsx')
    """, (month,))}
    return {"month": month, "timings": timings, "counts": {
        "master_rows": count("SELECT COALESCE(SUM(count),0) FROM master_runs WHERE cancelled_at IS NULL"),
        "bank_rows": count("SELECT COALESCE(SUM(row_count),0) FROM import_log WHERE month=? AND status='accepted' AND id IN (SELECT import_id FROM import_operators WHERE source IN ('csv','xlsx'))", month),
        "auto_matches": sum(row["status"] == "automatic" and row["id"] in bank_ids for row in snapshot["review_cases"]),
        "pending": snapshot["review_pending"],
        "paper_entries": count("SELECT COUNT(*) FROM import_log i JOIN import_operators o ON o.import_id=i.id WHERE i.month=? AND i.status='accepted' AND o.source='paper'", month),
        "manual_corrections": count("SELECT COUNT(*) FROM payment_review WHERE month=? AND disposition='matched'", month),
        "letters": count("SELECT COUNT(*) FROM collect_history WHERE month=? AND action='generated'", month),
        "owner_documents": count("SELECT COALESCE(SUM(units),0) FROM demo_timings WHERE section='owner'"),
        "legal_findings": findings,
        "legal_repairs": count("SELECT COUNT(*) FROM legal_events WHERE action='finding_adopt'"),
    }}
