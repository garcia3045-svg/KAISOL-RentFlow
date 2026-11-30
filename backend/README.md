# Demo backend

```bash
cd backend
python -m pip install -r requirements.txt
python -m pip install python-multipart
uvicorn app.main:app --reload
```

Run tests with `PYTHONPATH=. pytest -q` from `backend/`.

API: `GET /api/demo`, `GET /api/demo/delinquents.csv`, `POST /api/reconcile-csv` (multipart CSV with columns `id,date,payer,amount`). All tenant and owner records are fabricated and held in memory. The uploaded CSV is not stored.

**Limitations:** Prototype only. Uploaded files are matched against demo tenants, there is no authentication, persistent database, accounting approval, production tenancy isolation, or transfer execution. Do not upload real bank or tenant data.

The demo assigns uniquely matched payments to the calendar month of the
tenant's due date. Payments after the reporting date, payments outside the
tenant's month, and ambiguous or unknown names appear in the review queue.
Amounts above the rent due appear separately as unapplied amounts. Only applied
rent enters the illustrative owner statement and fee calculation.
