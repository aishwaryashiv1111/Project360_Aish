# Project 360

Sandhata's commercial and PMO control layer. It sits in the existing Zoho estate (target architecture agreed with the SLT): Closed-Won deals come in from **Zoho CRM**, timesheets from **Zoho People**, invoices go out to **Zoho Books (India) / Xero (UK)**, and reporting feeds **Zoho Analytics**. Project 360 automates everything in between: SOWs, POs, forecasts, month-end reconciliation, exceptions and approvals. Zoho CRM is the source of truth for accounts, contacts and deals: Project 360 keeps a read-only mirror (synced every 15 minutes and on Closed-Won by webhook). It can run its own CRM instead with `CRM_SOURCE=project360`.

```
Zoho CRM ──deals──▶ ┌──────────── Project 360 ────────────┐ ──invoices──▶ Zoho Books / Xero
Zoho People ─hours─▶ │ SOW & PO control · PMO inbox & forecast│ ◀──payments──
                     │ timesheet reconciliation · exceptions   │ ──reporting──▶ Zoho Analytics
                     │ approvals · validated billing queue     │
                     └─────────────────────────────────────────┘
```

```
CRM deal ─▶ Closed-Won ─▶ PMO inbox ─▶ SOW (from template) ─▶ review ─▶ signed
   ─▶ PO requested & chased ─▶ PO received ─▶ resource forecast (mandays × rate)
   ─▶ Zoho People / Analytics timesheets ─▶ month-end reconciliation (SOW Lead → PMO Lead → PMO Head)
   ─▶ invoice (milestone or month-end T&M) ─▶ Fieldglass GRN ─▶ Ariba ─▶ paid
   ─▶ Revenue · Cost · P&L · Pipeline · Receivables  ─▶ Zoho Analytics
```

| Module | What it does |
|---|---|
| **CRM** | Accounts, contacts, deals (board + list), activity log, Zoho CRM CSV migration |
| **PMO inbox** | Every Closed-Won deal creates an intake and a project automatically; PMO accepts and assigns a PM |
| **SOW templates** | Sandhata and client-specific templates with `{{merge_fields}}` from CRM/project data |
| **SOWs** | New and extension SOWs, Draft → In Review → Approved → Sent → Signed, versioning, locking, print/PDF |
| **Resource forecast** | Rate card, people, monthly mandays, revenue / cost / margin per month, variance to SOW value |
| **Purchase orders** | Auto-raised on signature, chase log with follow-up dates, overdue flags, PO balance tracking |
| **Timesheets & recon** | Zoho People / Zoho Analytics CTR sync or CSV upload, job-code → SOW mapping, account roster, holidays & leave, defaulters, forecast vs actual, invoiceable value, 3-level sign-off |
| **Invoicing** | Milestone and month-end T&M invoices, PO checks, tax per billing entity, Fieldglass / GRN / Ariba status, numbering |
| **Reports** | Management dashboard, P&L by project / account / entity, revenue vs cost by month, pipeline, receivables, CSV export, push to Zoho Analytics |
| **My day** | Phone-first daily list: overdue / today / upcoming follow-ups with one-tap Call, WhatsApp, Done, Snooze; installable on phones |
| **1-click dialer + recording** | Call from any contact, deal or follow-up via Exotel (rings you, then the client); recording, outcome and next follow-up logged on the deal; per-contact "do not record" |
| **WhatsApp** | Meta WhatsApp Cloud API: send from the deal/contact, incoming replies synced to the contact and deal, 24-hour rule and opt-in enforced, approved templates |
| **Follow-ups** | One-off, recurring (custom cadence), from call outcomes, or automatic stage rules (e.g. "chase proposal every 7 days"); auto-stop when the deal closes |
| **Leaderboard** | Live ranking of Account Heads by revenue won and activity points (calls, WhatsApp, meetings, follow-ups), by week / month / quarter / year |
| **Executive reports** | Company P&L to EBITDA by entity and month (ledger from Zoho Books / Xero, staff split by employee CTC into billable, bench and support), revenue & margin by account / service line / project, 12-month forecast and run-rate, cash & people; a PDF + Excel pack is emailed to Management on working day 3 of each month |
| **Zoho CRM in** | Accounts, contacts and the whole deal pipeline are mirrored read-only from Zoho CRM (every 15 minutes, and instantly on Closed-Won by webhook); Closed-Won deals go straight to the PMO inbox. Only Project 360 fields are editable: billing entity, procurement system, and contact consent for calls and WhatsApp |
| **Accounting out** | Validated invoices posted to Zoho Books or Xero per billing entity (legal number from the accounting system); payment status synced back; DSO |
| **Exceptions** | One list of what needs attention (missing/unapproved time, unmapped job codes, no PO, PO low or expiring, SOW expiring or overrun, below-rate-card prices, overdue invoices, invoice vs forecast, onboarding gaps); daily email digest per team |
| **Approvals** | Maker-checker: prices below the rate card, changes to a received PO, invoice write-offs |
| **Onboarding** | Per-project checklist from deal to "ready for billing"; data-driven steps tick themselves |
| **Management reporting** | P&L by project, account, entity and service line; cost by UK / India and employee / contractor; utilisation; budget vs actual; DSO |
| **Integrations** | Zoho CRM, Zoho People, Zoho Analytics, Zoho Books, Xero, Exotel, WhatsApp, event log, HMAC-signed webhooks, REST API (`/api/docs`) |

Requirements and design: [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

---

## Run it in GitHub Codespaces

1. Push this folder to a GitHub repository (see *Push to GitHub* below).
2. On the repository page: **Code → Codespaces → Create codespace on main**.
3. Wait for setup (about 3–4 minutes the first time). It installs Python and Node packages, starts PostgreSQL, and starts the app.
4. The **PORTS** tab opens *Project 360 (UI)* on port 5173. If it doesn't open, click the globe icon next to port 5173.
5. Sign in as `cfo@sandhata.com` with the `DEMO_PASSWORD` you set in `.env` (other demo users are on the login page).

Useful commands inside the Codespace terminal:

```bash
bash scripts/start-dev.sh          # (re)start API on :8000 and UI on :5173
tail -f /tmp/p360-api.log /tmp/p360-ui.log
cd backend && pytest -q            # run the business-flow tests
```

The demo data (Vodafone T&M programme, a Northbridge fixed-price SOW waiting on its PO, a new Helios deal in the PMO inbox, three months of timesheets and reconciliations) loads automatically on first start. To start with an empty system set `SEED_DEMO=false` before first start; an admin can then create users.

### Demo users (password: `DEMO_PASSWORD` from `.env`)

| Email | Role | Title (drives sign-off) |
|---|---|---|
| cfo@sandhata.com | management | CFO |
| accounthead@sandhata.com | sales | Account Head |
| sowlead@sandhata.com | pmo | SOW Lead |
| pmolead@sandhata.com | pmo | PMO Lead |
| pmohead@sandhata.com | pmo | PMO Head |
| finance@sandhata.com | finance | Finance Manager |
| admin@sandhata.com | admin | Administrator |

Change these passwords (Admin → Users) before anyone outside the project team uses the system.

## Connect Zoho (People + Analytics)

The app runs in **mock mode** until Zoho credentials are supplied, so every screen works on day one.

1. In the [Zoho API Console](https://api-console.zoho.in) (use your data centre: `.in`, `.com`, `.eu`) create a **Self Client**.
2. Generate a grant code with the scopes
   `ZOHOPEOPLE.timetracker.READ,ZOHOPEOPLE.forms.READ,ZohoAnalytics.data.ALL,ZohoAnalytics.metadata.READ`
   and exchange it for a **refresh token**.
3. In GitHub: **Repository → Settings → Secrets and variables → Codespaces**, add
   `ZOHO_CLIENT_ID`, `ZOHO_CLIENT_SECRET`, `ZOHO_REFRESH_TOKEN`, `ZOHO_ANALYTICS_ORG_ID`, `ZOHO_ANALYTICS_WORKSPACE_ID`, `ZOHO_ANALYTICS_CTR_VIEW_ID`.
4. Restart the Codespace (or run `bash scripts/start-dev.sh`). When the three OAuth secrets are present the app switches to **live** mode automatically. Integrations → Zoho shows the mode.
5. If your Zoho account is not on the India data centre, also set `ZOHO_ACCOUNTS_URL`, `ZOHO_PEOPLE_URL`, `ZOHO_ANALYTICS_URL` (see `.env.example`).

Then: **Timesheets & recon → Timesheets (CTR) → Sync from Zoho People** (or *Pull CTR from Zoho Analytics*), map any new job codes once under *Job code mapping*, and build the month's reconciliation.

No credentials yet? Export the CTR from Zoho Analytics as CSV and use **Upload CTR (CSV)**. Both long and wide (one column per day) layouts work; see `samples/`.

## Connect Exotel (dialer + recording) and WhatsApp

Both run in **simulated mode** until credentials are added, so every screen can be tried today. Step-by-step instructions are in the app under **Integrations → Calls & WhatsApp**. In short:

- **Exotel:** add Codespaces secrets `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_SID`, `EXOTEL_CALLER_ID` (your ExoPhone), `EXOTEL_SUBDOMAIN` (`api.in.exotel.com` or `api.exotel.com`) and a random `EXOTEL_WEBHOOK_TOKEN`. Each salesperson adds their own phone number (click your name, top right). Add a "this call may be recorded" notice to the ExoPhone greeting.
- **WhatsApp:** verify Sandhata's business number in Meta, then add `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET` and a random `WHATSAPP_VERIFY_TOKEN`. Point the Meta webhook to `PUBLIC_BASE_URL/api/webhooks/whatsapp`. Create templates in WhatsApp Manager and add them under **Admin → WhatsApp templates**.
- **Callbacks:** set `PUBLIC_BASE_URL` to a public HTTPS address of the API (in Codespaces: make port 8000 public and use its address). Without it, calls still complete because the app polls Exotel, but incoming WhatsApp messages need the webhook.

When the credentials are present, `scripts/start-dev.sh` switches that integration to live mode automatically.

## Run it in production

See [docs/OPERATIONS.md](docs/OPERATIONS.md): hosting, production settings (the app refuses unsafe ones when `ENVIRONMENT=production`), Microsoft / Google single sign-on, backups and restore (`scripts/backup.sh`), switching each integration to live, and the security checklist.

## Migrate from Zoho CRM

Zoho CRM → *Setup → Data Administration → Export* → Accounts, Contacts, Deals as CSV.
In Project 360: **Accounts → Import from Zoho CRM**, import Accounts, then Contacts, then Deals. Zoho stages map to Project 360 stages; historic Closed-Won deals don't flood the PMO inbox unless you tick the option. Re-importing updates records by Zoho Record Id, so you can run it again at cut-over.

## Run locally / in production

```bash
cp .env.example .env               # set JWT_SECRET
docker compose up --build          # http://localhost:8000 (nginx serves the UI and proxies /api to the API)
```

To run it for a test team on an office machine (one copy per team, each on its own port), see
[docs/TEAM_TEST_MACHINE.md](docs/TEAM_TEST_MACHINE.md).

Without Docker: Python 3.12 and Node 22, then `bash scripts/setup.sh && bash scripts/start-dev.sh` (uses SQLite if `DATABASE_URL` isn't set).

## Push to GitHub

```bash
cd project-360
git init -b main && git add . && git commit -m "Project 360 initial build"
git remote add origin https://github.com/<org>/<repo>.git
git push -u origin main
```

GitHub Actions on every push and pull request:

- `.github/workflows/ci.yml`: the company VibeChecker pipeline (code review, then lint, type check, tests with coverage
  and build for `backend/` and `frontend/`). Copied from the company template: do not edit it.
- `.github/workflows/approval.yml`: a pull request into `main` needs an approval from an approver (company template).
- `.github/workflows/tests.yml`: Project 360's own tests (backend on PostgreSQL, UI build).
- `.github/workflows/security-scan.yml`: dependency audits (pip-audit, npm audit), secret scan (gitleaks) and
  Trivy file-system and configuration scan; also weekly.

Run the same checks locally:

```bash
cd backend && ruff check . && python -m pytest -q
cd frontend && npm run lint && npm run typecheck && npm test && npm run build
```

## Project layout

```
backend/app/
  models.py            data model (CRM, PMO, SOW, PO, forecast, timesheets, recon, invoices, events, audit)
  services/            business rules: crm, sow, recon, invoice, report, events
  integrations/zoho.py Zoho OAuth, People, Analytics, CTR parsing
  routers/             REST API
  seed.py              demo data
backend/tests/         end-to-end business-flow tests
backend/Dockerfile     API image (non-root); backend/pyproject.toml holds the Ruff and coverage settings
frontend/src/pages/    React screens
frontend/tests/        unit tests (Vitest)
frontend/Dockerfile    UI image: Vite build served by nginx (frontend/nginx.conf: /api proxy, security headers)
docker-compose.yml     db + backend + frontend for a production-like run
AGENTS.md              company rules for AI coding assistants (CLAUDE.md imports it)
.devcontainer/         Codespaces: Python 3.12 + Node 22 + PostgreSQL 16
docs/                  requirements analysis and architecture
samples/               example CTR and Zoho CRM CSV files
```

## Business rules enforced

- A deal can only be Closed-Won with account, value, currency and Account Head; it creates exactly one PMO intake and project.
- SOWs move Draft → In Review → Approved → Sent to Client → Signed; signed SOWs are locked (changes go in an extension SOW); sending back to Draft bumps the version.
- Signing a SOW raises a PO request automatically. A received PO needs the client PO number.
- No invoice without a received PO, unless Finance overrides with a recorded reason. Invoices can't exceed the remaining PO balance.
- Month-end T&M invoices need that month's reconciliation approved by SOW Lead → PMO Lead → PMO Head (checked against each user's title).
- A milestone is invoiced once. Invoice numbers are assigned per billing entity when submitted.
- WhatsApp: free text only within 24 hours of the client's last message; otherwise an approved template, and only to contacts who opted in. Incoming webhooks are signature-checked and de-duplicated.
- Calls are recorded unless the contact is marked "do not record"; recordings play only for the caller, management and admin, and every playback is audited.
- Follow-ups on a deal stop automatically when it is closed; stage rules create the next ones.
- Every change is written to the audit log and every business event to the event log / webhooks.
