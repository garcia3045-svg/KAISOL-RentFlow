# Demo backend

From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
(cd backend && ../.venv/bin/python -m uvicorn app.main:app --reload)
(cd backend && PYTHONPATH=. ../.venv/bin/python -m pytest -q)
```

The server initializes `backend/instance/rentflow.sqlite3` at startup. Set
`RENTFLOW_DATABASE` to an absolute pathname to use a separate SQLite file.
A fresh file includes 300 fictional rental units and 30 fictional owners with
receivables and payments for September through November 2026.

- `GET /api/months` lists available reporting months.
- `GET /api/months/{month}` returns the end-of-month ledger, statements and the
  latest 100 import events for that month. All events remain in SQLite.
- `POST /api/months/{month}/imports` registers a UTF-8 or CP932 CSV as a single
  transaction. Required columns are `id,date,payer,amount`. Use a stable bank
  transaction ID per fictional payment. Every row must belong to the selected
  month. A duplicate ID or validation error prevents the entire batch from being
  registered. Successful, duplicate and rejected attempts are recorded with
  timestamps, filenames and outcomes. The original file is discarded.
- `GET /api/months/{month}/statements.pdf` and `.../statements.xlsx` download
  the same illustrative owner statement shown in the dashboard. PDF viewers
  need Japanese CID font support to display the Japanese text.

The original read-only fixtures remain available from `GET /api/demo`,
`GET /api/demo/delinquents.csv`, and `POST /api/reconcile-csv`.
Only applied rent enters the illustrative statement and fee calculation.
Overpayment stays unapplied, and ambiguous or unknown payers go to review.

Use fabricated data only. The local demo has no authentication, operator
identity, organization isolation, approval controls, or transfer execution.
