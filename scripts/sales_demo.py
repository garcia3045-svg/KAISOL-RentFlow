"""Run and maintain the isolated KAISOL RentFlow sales demo."""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import venv
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".sales-demo"
ACCOUNTS = ("demo-admin", "demo-accounting", "demo-reviewer", "demo-viewer", "demo-cs", "demo-other")
HOST, PORT = "127.0.0.1", 8765
JST = timezone(timedelta(hours=9))


def check_tools():
    if sys.version_info < (3, 12):
        raise ValueError("Python 3.12 以上をインストールしてください。")
    node = shutil.which("node")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not node or not npm:
        raise ValueError("Node.js 22 LTS 以上と npm をインストールしてください。")
    version = subprocess.check_output([node, "-p", "process.versions.node"], text=True).strip()
    if int(version.split(".")[0]) < 22:
        raise ValueError("Node.js 22 LTS 以上が必要です。")
    return npm


def setup(work):
    npm = check_tools()
    python = work / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        venv.EnvBuilder(with_pip=True).create(work / "venv")

    requirements = ROOT / "backend/requirements.txt"
    lockfile = ROOT / "frontend/package-lock.json"
    installs = [
        (requirements, work / "python.sha256", python, [python, "-m", "pip", "install", "-r", requirements], ROOT),
        (lockfile, work / "npm.sha256", ROOT / "frontend/node_modules/.package-lock.json",
         [npm, "ci", "--no-audit", "--no-fund"], ROOT / "frontend"),
    ]
    for source, stamp, installed, command, cwd in installs:
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        if not installed.exists() or not stamp.exists() or stamp.read_text() != digest:
            subprocess.run(command, cwd=cwd, check=True)
            stamp.write_text(digest)
    subprocess.run([npm, "run", "build"], cwd=ROOT / "frontend", check=True)
    return python


def prepare_data(data):
    data.mkdir(parents=True, exist_ok=True)
    credentials = data / "accounts.local.json"
    if not credentials.exists():
        accounts = {name: secrets.token_urlsafe(18) for name in ACCOUNTS}
        fd = os.open(credentials, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(accounts, stream, indent=2)
    return credentials


def archive_name(work, prefix):
    return work / (prefix + "-" + datetime.now(JST).strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2))


def maintain(work, action, source=None):
    data = work / "data"
    if action == "reset":
        if data.exists():
            destination = archive_name(work, "reset")
            data.rename(destination)
            return destination
        return None
    if action == "backup":
        if not data.is_dir():
            raise ValueError("先にデモを起動してデータを作成してください。")
        return Path(shutil.copytree(data, archive_name(work, "backup")))
    source = source.resolve()
    if source.parent != work.resolve() or not source.name.startswith(("backup-", "reset-")):
        raise ValueError(".sales-demo 内の backup- または reset- ディレクトリを指定してください。")
    if not {"accounts.local.json", "ledger.sqlite3", "ledger.sqlite3.auth", "ledger.sqlite3.other"}.issubset(
        file.name for file in source.iterdir() if file.is_file()
    ):
        raise ValueError("バックアップに必要なファイルがありません。")
    for name in ("ledger.sqlite3", "ledger.sqlite3.auth", "ledger.sqlite3.other"):
        with closing(sqlite3.connect((source / name).as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError(f"バックアップの整合性を確認できません: {name}")
    staging = archive_name(work, "restore-staging")
    shutil.copytree(source, staging)
    # Recovered accounts keep their password hashes but old browser sessions are revoked.
    with closing(sqlite3.connect(staging / "ledger.sqlite3.auth")) as db, db:
        db.execute("DELETE FROM sessions")
    previous = maintain(work, "reset")
    try:
        staging.rename(data)
    except OSError:
        if previous:
            previous.rename(data)
        raise
    return data


@contextmanager
def exclusive_port(port):
    with socket.socket() as lock:
        if os.name == "nt":
            lock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            lock.bind((HOST, port + 1))
            lock.listen(1)
        except OSError as exc:
            raise ValueError("別のデモ起動・保守処理が動作中です。先に終了してください。") from exc
        # Detect an orphaned server before touching data.
        with socket.socket() as probe:
            probe.settimeout(.3)
            if probe.connect_ex((HOST, port)) == 0:
                raise ValueError("デモ用ポートを使用中のため、先に既存のサービスを停止してください。")
        yield


def smoke_check(url, credentials, aoba=None):
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    with opener.open(url, timeout=5) as response:
        if response.status != 200 or not response.headers.get("Content-Security-Policy"):
            raise ValueError("ダッシュボードを確認できません。")
    payload = json.dumps({
        "username": "demo-accounting",
        "password": json.loads(credentials.read_text(encoding="utf-8"))["demo-accounting"],
    }).encode()
    request = urllib.request.Request(url + "/api/auth/login", data=payload, headers={
        "Content-Type": "application/json", "X-RentFlow-Request": "1",
    })
    with opener.open(request, timeout=5) as response:
        if json.load(response)["role"] != "accountant":
            raise ValueError("架空アカウントを確認できません。")
    with opener.open(url + "/api/months", timeout=5) as response:
        month = json.load(response)["months"][0]
    with opener.open(url + "/api/months/" + month, timeout=5) as response:
        expected = {"units": 0, "owners": 0} if aoba == "empty" else {"units": 300, "owners": 30}
        if json.load(response)["portfolio"] != expected:
            raise ValueError("営業デモの架空データを確認できません。")
    print(f"起動確認完了: ログイン・台帳 {expected['units']}戸／{expected['owners']}名", flush=True)


def serve(work, port, open_browser, smoke=False, aoba=None):
    python = setup(work)
    data = work / "data"
    credentials = prepare_data(data)
    today = datetime.now(JST).date()
    environ = {
        **os.environ, "RENTFLOW_DATABASE": str(data / "ledger.sqlite3"),
        "RENTFLOW_DEMO_PASSWORDS": credentials.read_text(encoding="utf-8"),
        "RENTFLOW_INSECURE_LOCAL": "1", "RENTFLOW_SALES_DATE": today.isoformat(),
        "RENTFLOW_STATIC_DIR": str(ROOT / "frontend/dist"),
    }
    if aoba:
        environ.update(RENTFLOW_REALISTIC_DEMO=aoba, RENTFLOW_SALES_DATE="2026-11-30")
        print(f"青葉営業デモ（{aoba}） 入力ファイル: {ROOT / 'demo' / 'aoba'}", flush=True)
    else:
        environ.pop("RENTFLOW_REALISTIC_DEMO", None)
    url = f"http://{HOST}:{port}"
    print(f"KAISOL RentFlow: {url}\nログイン情報: {credentials}\n終了: Ctrl+C", flush=True)
    server = subprocess.Popen([python, "-m", "uvicorn", "app.main:app", "--host", HOST, "--port", str(port)],
                              cwd=ROOT / "backend", env=environ)
    try:
        for _ in range(150):
            if server.poll() is not None:
                raise ValueError("デモが起動できませんでした。上のログを確認してください。")
            try:
                with urllib.request.urlopen(url + "/api/health", timeout=.5) as response:
                    if response.status == 200:
                        break
            except (OSError, urllib.error.URLError):
                time.sleep(.2)
        else:
            raise ValueError("デモの起動がタイムアウトしました。")
        if smoke:
            smoke_check(url, credentials, aoba)
            return 0
        if open_browser:
            webbrowser.open(url)
        return server.wait()
    except KeyboardInterrupt:
        return 0
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("start", "reset", "backup", "restore"), default="start", nargs="?")
    parser.add_argument("source", type=Path, nargs="?")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--aoba", choices=("empty", "loaded"), help="独立した青葉営業デモ A / B")
    args = parser.parse_args()
    work = ROOT / f".sales-demo-aoba-{args.aoba}" if args.aoba else WORK
    port = {"empty": 8766, "loaded": 8767}.get(args.aoba, PORT)
    if (args.action == "restore") != bool(args.source):
        parser.error("restore にはバックアップディレクトリを1つ指定してください。")
    if args.smoke and args.action != "start":
        parser.error("--smoke は start でのみ使用できます。")
    try:
        work.mkdir(exist_ok=True)
        with exclusive_port(port):
            if args.action == "start":
                return serve(work, port, not args.no_browser, args.smoke, args.aoba)
            result = maintain(work, args.action, args.source)
            print(f"完了: {result}" if result else "初期化対象のデモデータはありません。")
    except (OSError, ValueError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        print(f"KAISOL RentFlow: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
