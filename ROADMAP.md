# RentFlow development queue
- [x] Verify current frontend build and backend tests; fix failures.
- [x] Add API integration tests and browser smoke tests using synthetic data.
- [x] Correct period allocation, future-dated payments, overpayment handling and ambiguous matching; test reconciliation invariants.
- [x] Add local persistent database and import audit trail; synthetic data only.
- [x] Seed 300 fictional units and 30 owners, with monthly ledgers and duplicate import checks.
- [x] Add owner statement PDF and Excel export and delinquency list export.
- [x] Add an approval workflow for illustrative owner statements.
- [x] Polish premium dashboard, empty/error states, mobile layout and accessibility.
- [x] Add configurable CSV mappings.
- [x] Add manual paper-entry workflow with review, matching and audit.
- [x] Add demo account authentication, organization isolation and role enforcement.
- [x] Add product-keyed support, CEO approvals and local development handoff.
- [x] Package the fictional sales demo with Windows startup, rolling data, backups and a browser-verified walkthrough.
- [x] Add a task-oriented workbench and preview-first CSV/XLSX bank imports.
- [x] Add dedicated operations pages, batch remittance decisions, manual reconciliation, and contextual support conversations.
- [ ] Harden for production identity, credential lifecycle, organization administration and security review.
- [ ] Connect additional product catalogs and approved GitHub/QA/notification adapters.
- [ ] Evaluate image extraction and email integrations only after explicit approval of cost and privacy.
Each task requires tests and a reviewable PR. No automatic bank transfers or deployment.
