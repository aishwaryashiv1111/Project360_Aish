@AGENTS.md

# Project 360

Sandhata's lead-to-cash control layer: SOWs, POs, forecasts, timesheet reconciliation, billing and reporting,
between Zoho CRM, Zoho People, Zoho Books / Xero and Zoho Analytics. Delivered in two-week releases
(R1 reconcile from Excel → R2 SOWs/POs → R3 billing → R4 Zoho sync → R5 accounting and analytics).

## Team model

One developer directs the agents (`docs/AGENTIC_DELIVERY.md`); testers test every pull request by hand and approve it
(`docs/TESTING.md`). Every pull request must say how to test it, in steps a tester can follow with the demo data.
Bugs arrive as issues labelled `bug`: fix them like a story, with a test that fails before the fix.

## Stack and commands

- Backend: Python 3.12, FastAPI, SQLAlchemy 2, PostgreSQL (SQLite in tests). Code in `backend/app`.
- Frontend: React 18 + Vite. Code in `frontend/src`.
- Run everything: `bash scripts/start-dev.sh` (API on :8000, UI on :5173, demo data, Zoho and accounting in mock mode).
- Backend tests: `cd backend && python -m pytest -q` (must pass before every commit).
- One test file: `cd backend && python -m pytest -q tests/test_client_outputs.py`.
- Backend lint: `cd backend && ruff check .` (security rules on; settings in `backend/pyproject.toml`).
- Frontend checks: `cd frontend && npm run lint && npm run typecheck && npm test && npm run build`
  (must pass with no errors; unit tests in `frontend/tests/`).
- Production-like run: `docker compose up --build` (db, backend, frontend on :8000; `backend/Dockerfile`, `frontend/Dockerfile`).
- Pipelines: `.github/workflows/ci.yml` and `approval.yml` are the company's (do not edit); Project 360's own are
  `tests.yml` and `security-scan.yml`.

## Where things live

| Module | Backend | Frontend |
| --- | --- | --- |
| Timesheets and reconciliation | `routers/timesheets.py`, `services/recon_service.py`, `integrations/zoho.py` | `pages/Timesheets.jsx` |
| SOWs, POs, controls | `routers/pmo.py`, `services/sow_service.py`, `services/controls.py`, `services/exceptions.py` | `pages/SowDetail.jsx`, `pages/Templates.jsx`, `pages/PurchaseOrders.jsx`, `pages/Controls.jsx` |
| Billing and client outputs | `routers/billing.py`, `routers/exports.py`, `services/invoice_service.py`, `services/client_outputs.py`, `integrations/accounting.py` | `pages/Invoices.jsx`, `components/ClientOutputs.jsx` |
| Reporting | `services/report_service.py`, `routers/platform.py` | `pages/Reports.jsx`, `pages/Dashboard.jsx` |
| CRM (Zoho CRM is the source, read-only here) | `routers/crm.py`, `integrations/zoho_crm.py` | `pages/Deals.jsx`, `pages/Accounts.jsx` |
| Shared (change only with the developer's agreement, in a small PR of its own) | `models.py`, `db.py`, `config.py`, `security.py`, `main.py`, `seed.py` | `App.jsx`, `api.js`, `components/ui.jsx`, `styles.css` |

## Rules

- Work from a story: its acceptance criteria are the spec. Write the tests from the acceptance criteria first, then the code.
- Keep each change small: one story, one branch, one pull request. Never commit to `main`.
- Database changes are additive only: new nullable columns or new tables. `ensure_columns()` adds them to existing
  databases on start-up. Never rename or drop a column without the developer's agreement.
- Zoho CRM owns deals, accounts and contacts: never add create, edit or delete for them.
- Every money figure is rounded with `r2()`; dates are ISO strings in the API; amounts carry their currency.
- Roles are enforced on the server with `require(...)`, not only hidden in the UI.
- Integrations must keep working in mock mode (no credentials) so tests and Codespaces run without secrets.
- Never put secrets, real client data or real employee data in code, tests, fixtures or commits. Use anonymised samples.
- Keep the UI wording plain and short; follow the existing components in `components/ui.jsx`.
