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
  the finalized subset of the monthly statement. PDF viewers
  need Japanese CID font support to display the Japanese text.

The original read-only fixtures remain available from `GET /api/demo`,
`GET /api/demo/delinquents.csv`, and `POST /api/reconcile-csv`.
Only applied rent enters the illustrative statement and fee calculation.
Overpayment stays unapplied, and ambiguous or unknown payers go to review.

Use fabricated data only. The local demo has no authentication, operator
identity, organization isolation, production approval controls, or transfer execution.

## Review and telephone history

A property-month statement moves through draft, pending review, approved and
finalized. The dashboard uses fictional operator IDs. The selected operator is
recorded with the timestamp, state transition and data revision. It is a demo
selection and provides no authentication or access control.

Review actions check the displayed revision and process multiple selected
statements atomically. A CSV import resets affected pending or approved
statements to draft, with a link to the import event. A CSV batch affecting a
finalized statement is rejected and audited. Finalized PDF and Excel exports
use saved snapshots and contain only finalized statements for the month.
Unmatched payments, unapplied overpayments and zero collections are shown as
warnings for review.

Telephone status changes are kept per reporting month and contract, together
with the demo operator and timestamp. Toggle the status from the arrears
table and open its history to see prior changes.

For CSVs with alternate headers, open the header mapping in the dashboard,
or supply four repeated multipart `column_names` fields in the order
transaction ID, date, payer and amount. Keep using stable transaction IDs.
