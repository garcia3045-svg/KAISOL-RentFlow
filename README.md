# KAISOL RentFlow

Rental management automation — **fictional demonstration MVP**.

## Scope

Bank transaction CSV → deterministic payer matching → paid/pending/overdue/unresolved classification → delinquency phone list → owner settlement summary. No bank transfers are executed. A full production release requires controls and an accounting review.

## Run backend

```bash
cd backend
python -m pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/docs` or GET `/api/demo` for a working demo. CSV imports are restricted to fabricated demo tenant records. Sample payments are in `backend/sample_payments.csv`. To run unit tests: `cd backend && PYTHONPATH=. pytest -q`.

## Roadmap

1. Dashboard frontend, file preview and human confirmation of ambiguous matches.
2. Database with organizations, owner/property/contract ledgers and actual period-specific receivables.
3. Overdue follow-ups and owner-statement exports with adjustment/approval workflows.
4. Secure auth, authorization, audit trails, bank-specific import mappings; image extraction with verification.

## Safety & scope

This repo is currently **public**. Never commit real resident information, bank statements, account numbers, credentials, API keys, or documents. All names and phone numbers in the demo are fictional. No production bank transfer or automated payment action is implemented. Fee calculation is illustrative (5% of received rent, floor to integer yen), not a statement of actual contract rules.
