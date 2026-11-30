#!/usr/bin/env bash
set -euo pipefail
test_dir=$(mktemp -d)
api_pid=
cleanup() {
  if [[ -n "$api_pid" ]]; then
    kill "$api_pid" 2>/dev/null || true
    wait "$api_pid" 2>/dev/null || true
  fi
  rm -rf -- "$test_dir"
}
trap cleanup EXIT
trap 'exit 0' INT TERM
RENTFLOW_DATABASE="$test_dir/ledger.sqlite3" \
  ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8001 &
api_pid=$!
wait "$api_pid"
