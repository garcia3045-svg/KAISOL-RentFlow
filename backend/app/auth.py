"""Password and server-side session management for private fictional workspaces."""
from contextlib import contextmanager
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time

COOKIE = "rentflow_session"
SESSION_SECONDS = 8 * 3600
ACCOUNTS = {
    "demo-admin": ("kaisol", "admin"),
    "demo-accounting": ("kaisol", "accountant"),
    "demo-reviewer": ("kaisol", "approver"),
    "demo-viewer": ("kaisol", "viewer"),
    "demo-cs": ("kaisol", "support"),
    "demo-other": ("other", "admin"),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY, organization TEXT NOT NULL, role TEXT NOT NULL,
    salt BLOB NOT NULL, digest BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY, username TEXT NOT NULL REFERENCES users, expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY, username TEXT, organization TEXT, operation TEXT NOT NULL,
    outcome INTEGER NOT NULL, created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS activity_login_idx ON activity(operation, username, created);
"""


@contextmanager
def connect():
    from .storage import base_path
    path = base_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path.with_name(path.name + ".auth"), timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def derive(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=3, maxmem=64 * 1024**2, dklen=32)


def initialize():
    passwords = json.loads(os.environ.get("RENTFLOW_DEMO_PASSWORDS", "{}"))
    if not isinstance(passwords, dict) or any(
        username not in ACCOUNTS or not isinstance(password, str) or not 12 <= len(password) <= 256
        for username, password in passwords.items()
    ) or len(set(passwords.values())) != len(passwords):
        raise ValueError("Configure unique passwords of 12–256 characters for the selected demo accounts.")
    with connect() as db:
        db.executescript(SCHEMA)
        existing = {row["username"] for row in db.execute("SELECT username FROM users")}
        for username, password in passwords.items():
            if username in existing:
                continue
            salt = secrets.token_bytes(16)
            db.execute("INSERT OR IGNORE INTO users VALUES (?, ?, ?, ?, ?)",
                       (username, *ACCOUNTS[username], salt, derive(password, salt)))


def activity(username, organization, operation, outcome, db=None):
    if db is None:
        with connect() as connection:
            activity(username, organization, operation, outcome, connection)
        return
    db.execute("INSERT INTO activity (username, organization, operation, outcome, created) VALUES (?, ?, ?, ?, ?)",
               (username, organization, operation, outcome, int(time.time())))


def login(username, password):
    now = int(time.time())
    # Account names scoped to predefined demos. Unknown names share one limiter.
    key = username if username in ACCOUNTS else "unknown"
    with connect() as db:
        if limited(db, key, now):
            activity(key, ACCOUNTS.get(key, (None,))[0], "login", 429, db)
            return 429, None, None
        row = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        candidate = derive(password, row["salt"] if row else bytes(16))
        db.execute("BEGIN IMMEDIATE")
        if limited(db, key, now):
            activity(key, ACCOUNTS.get(key, (None,))[0], "login", 429, db)
            return 429, None, None
        if row is None or not hmac.compare_digest(candidate, row["digest"]):
            activity(key, ACCOUNTS.get(key, (None,))[0], "login", 401, db)
            return 401, None, None
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
        db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (token_hash(token), username, now + SESSION_SECONDS))
        activity(username, row["organization"], "login", 200, db)
        return 200, user_info(row), token


def limited(db, key, now):
    return db.execute("""
        SELECT COUNT(*) FROM activity WHERE operation = 'login' AND username = ?
            AND outcome = 401 AND created > ?
    """, (key, now - 300)).fetchone()[0] >= 5


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def user_info(row):
    return {key: row[key] for key in ("username", "organization", "role")}


def session(token):
    if not token or len(token) > 128:
        return None
    with connect() as db:
        row = db.execute("""
            SELECT u.* FROM sessions s JOIN users u ON u.username = s.username
            WHERE s.token = ? AND s.expires > ?
        """, (token_hash(token), int(time.time()))).fetchone()
        return user_info(row) if row else None


def revoke(token):
    if token:
        with connect() as db:
            db.execute("DELETE FROM sessions WHERE token = ?", (token_hash(token),))


def history(organization):
    with connect() as db:
        return [dict(row) for row in db.execute("""
            SELECT username, operation, outcome, created FROM activity
            WHERE organization = ? ORDER BY id DESC LIMIT 100
        """, (organization,))]
