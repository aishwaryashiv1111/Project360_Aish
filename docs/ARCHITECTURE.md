# Project 360: Architecture

## Stack

| Layer | Choice |
|---|---|
| Frontend | React 18 + Vite, React Router, Recharts |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Pydantic 2 |
| Database | PostgreSQL 16 (SQLite supported for quick local tests) |
| Auth | JWT bearer tokens, bcrypt passwords, role-based access |
| Integrations | Zoho People, Zoho Analytics (OAuth2 refresh-token flow), outbound webhooks |
| Dev environment | GitHub Codespaces (devcontainer + Docker Compose with Postgres) |
| CI | GitHub Actions: backend tests + frontend build |

## Target architecture (agreed Dec 2026)

Project 360 is the commercial and PMO control layer inside the existing Zoho estate, in place of the Zoho Creator + Zoho Projects build proposed in the SLT deck.

| System | Role | Direction |
|---|---|---|
| Zoho CRM | Deals and accounts (sales source of truth) | in: Closed-Won deals via webhook + 15-minute sync |
| Zoho People | Timesheets, employees | in: time logs / CTR |
| Project 360 | SOW / PO control, PMO inbox, forecast, reconciliation, exceptions, approvals, billing queue | — |
| Zoho Books (India) / Xero (UK) | Legal invoice, receivables, cash | out: invoices; in: payment status |
| Zoho Analytics | Management dashboards | out: deals, projects, invoices, P&L |

## Logical view

```
 ┌──────────────────────── React SPA (frontend/) ────────────────────────┐
 │ CRM │ PMO Inbox │ Projects │ SOW Templates │ SOWs │ POs │ Recon │ Invoices │ Reports │ Integrations │
 └───────────────────────────────┬────────────────────────────────────────┘
                                 │ REST /api (JSON, JWT)
 ┌───────────────────────────── FastAPI (backend/app) ────────────────────┐
 │ routers/  crm · pmo · sow · po · timesheets · invoices · reports · integrations · admin
 │ services/ crm_service · sow_service · forecast · recon · invoicing · reports · events
 │ integrations/ zoho_auth · zoho_people · zoho_analytics · webhooks
 └───────┬──────────────────────────────┬───────────────────────────┬─────┘
         │ SQLAlchemy                    │ events table + webhooks   │ HTTPS
     PostgreSQL                    other systems               Zoho People / Analytics
```

## How the modules talk to each other

Every important state change calls `events.emit(type, payload)`. That

1. writes an `events` row (audit + replay),
2. runs in-process handlers (e.g. `deal.closed_won` → create PMO intake + project),
3. POSTs to subscribed webhooks, signed with HMAC-SHA256 (`X-P360-Signature`).

Event catalogue: `deal.stage_changed`, `deal.closed_won`, `intake.accepted`, `sow.status_changed`, `sow.signed`, `po.requested`, `po.chased`, `po.received`, `milestone.completed`, `recon.approved`, `invoice.created`, `invoice.status_changed`, `timesheets.synced`, `analytics.pushed`.

## Data model (main tables)

```
users ─┐
entities, fx_rates, rate_cards, holidays
accounts ─< contacts
accounts ─< deals ─< activities
deals ─1 pmo_intakes
deals ─1 projects ─< sows ─< milestones
                       sows ─< forecast_lines (mandays per month per role)
                       sows ─< purchase_orders ─< po_chases
                       sows ─< invoices
employees ─< roster_entries >─ accounts/sows
job_code_maps (job code → sow + team)
timesheets (CTR lines) >─ employees, sows
leaves >─ employees
reconciliations (account + month, review trail, snapshot)
events, webhooks, integration_configs, audit_logs
```

## Zoho integration design

- `ZOHO_MODE=mock` (default) produces realistic data so every screen works without credentials.
- `ZOHO_MODE=live` uses `ZOHO_CLIENT_ID`, `ZOHO_CLIENT_SECRET`, `ZOHO_REFRESH_TOKEN`, `ZOHO_ACCOUNTS_URL` (e.g. `https://accounts.zoho.in` for India DC) to get access tokens.
  - Zoho People: `GET {ZOHO_PEOPLE_URL}/people/api/timetracker/gettimelogs?fromDate=..&toDate=..&user=all`
  - Zoho Analytics (inbound CTR): export the CTR view as JSON via `GET {ZOHO_ANALYTICS_URL}/restapi/v2/workspaces/{ws}/views/{view}/data`
  - Zoho Analytics (outbound): `POST .../restapi/v2/workspaces/{ws}/views/{view}/data?CONFIG={importType:truncateadd}`
- CTR CSV upload is always available as a fallback.

## Security

- Roles: `admin`, `sales`, `pmo`, `finance`, `management`. Write permissions are checked per endpoint; management is read-only.
- Secrets only from environment variables. In Codespaces add them under *Repository → Settings → Secrets and variables → Codespaces*.
- Every write is recorded in `audit_logs`.
