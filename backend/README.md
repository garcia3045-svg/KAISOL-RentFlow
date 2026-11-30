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

Use fabricated data only. The local demo uses the workspace controls described
below. Production identity integrations and transfer execution are outside this demo.

## Review and telephone history

A property-month statement moves through draft, pending review, approved and
finalized. Each transition records the authenticated fictional operator,
timestamp and data revision.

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

## Local authenticated workspace

Provision fictional accounts through `RENTFLOW_DEMO_PASSWORDS` at first startup.
Supply a JSON object keyed by any of `demo-admin`, `demo-accounting`,
`demo-reviewer`, `demo-viewer`, `demo-cs`, and `demo-other`. Use a unique
random password of at least 12 characters per account. Keep these values in
local environment settings. The server stores only salted scrypt hashes.
Provisioning adds missing accounts and does not rotate existing credentials.
There is no default password. Use `RENTFLOW_INSECURE_LOCAL=1` only on a loopback
HTTP development session. HTTPS cookies are the default.

`demo-other` has a separate ledger, approval state, telephone history,
support queue, and audit view. The original ledger belongs to `kaisol`.
The server selects databases based on the logged-in account. Ledger readers
can view and export. Accountants can enter payments, submit statements and
record telephone calls. Approvers can approve and finalize. Administrators
can perform financial operations, inspect activity and make CEO decisions.
CS staff can analyze tickets and submit requests for approval. Accounts,
sessions and authentication history are stored in a sibling `.auth` file.
Keep the ledger and its sibling SQLite files in a private directory.

Paper entries use the same transaction-ID constraint and approval invalidation
as CSV imports. Use the same source ID across CSV and paper records. The form
requires explicit selection of an unambiguous tenant and a confirmation step
before posting a typed payload. A future OCR adapter can propose those fields
for review; there is no image reader or upload endpoint.

## Customer success and development handoff

RentFlow uses the shared product-keyed `customer_success` module. The only
current catalog is RentFlow. Additional product adapters must supply approved
FAQ topics and account integration. The chat panel uses curated FAQ answers.
CS classifies cases, links similar cases, records risk and estimates, and
requests CEO approval. Customers see their own cases and portal status.

Approval creates a local task. The staff-only handoff endpoint
`GET /api/support/tickets/{id}/handoff` returns the ticket ID, product, category,
approved catalog scope, and stage. Customer and CS text stay out of this
payload. Intake masks email and phone-like patterns. The demo requires
fictional data because those filters cannot recognize every kind of private
information. External adapters must enforce approved scope and keep an audit
trail. GitHub Issue creation, AI, autonomous development, remote QA,
deployment and external notifications are unconnected. Stage changes are
manual records and completion is visible in the customer portal.
