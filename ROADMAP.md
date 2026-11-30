# RentFlow development queue
- [ ] Verify current frontend build and backend tests; fix failures.
- [ ] Add API integration tests and browser smoke tests using synthetic data.
- [ ] Correct period allocation, future-dated payments, overpayment handling and ambiguous matching; test reconciliation invariants.
- [ ] Add local persistent database and import audit trail; synthetic data only.
- [ ] Add owner statement PDF and Excel export, delinquency list export and approval preview.
- [ ] Polish premium dashboard, empty/error states, mobile layout and accessibility.
- [ ] Add configurable CSV mappings and manual paper-entry workflow.
- [ ] Add authentication, organization isolation and authorization before real data.
- [ ] Evaluate image extraction and email integrations only after explicit approval of cost and privacy.
Each task requires tests and a reviewable PR. No automatic bank transfers or deployment.
