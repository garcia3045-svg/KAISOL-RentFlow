# Zero additional API budget workflow
Use Codex with the existing ChatGPT subscription if available within its included usage. Start a task against the repository and instruct it to follow AGENTS.md and ROADMAP.md. GitHub Actions checks code; it does not itself generate code or launch Codex. No API key or paid fallback is configured. Stop at usage limits. Review changes before merge. A continuously running agent is not configured by these files. Do not enable paid GitHub runners or other paid services. Use synthetic data only.

## Development checks

Work in the existing checkout on a feature branch. Review the roadmap, then run
the checks below as a batch. Fix and rerun any failed checks before requesting
review. GitHub Actions repeats the checks on pushes and pull requests using
standard hosted Ubuntu runners. Keep merges and production deployments subject
to owner approval.

From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
(cd backend && PYTHONPATH=. ../.venv/bin/python -m pytest -q)
(cd frontend && npm ci --no-audit --no-fund && npm run build)
(cd frontend && npx playwright install chromium && npm run test:e2e)
```

When Chromium is already available, set `RENTFLOW_CHROMIUM` to its executable
path and run `npm run test:e2e` from `frontend`. Playwright starts the API and
Vite for desktop and mobile checks. Use synthetic data throughout.

The API and browser tests create temporary SQLite databases. The browser
suite runs its own API on port 8001 and Vite on port 5174 so it can run
alongside the normal local demo without changing its database.
