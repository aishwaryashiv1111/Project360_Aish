# Project 360: Requirements Analysis

Version 0.1 · December 2026 · Owner: Finance (CFO) · Prepared for Sandhata Technologies

## 1. Why we are building this

Today a deal is tracked in Zoho CRM. When it reaches **Closed-Won**, the Account Head contacts the PMO by email or chat. From that point everything is manual:

| Step | Today | Problem |
|---|---|---|
| Handoff from sales to PMO | Email / call | No record, no SLA, details re-keyed |
| SOW creation | Word documents copied from old SOWs | Inconsistent terms, no version control, slow |
| PO request and chasing | Email threads, personal reminders | POs missed, work starts without PO, revenue leakage |
| Resource and cost planning | Spreadsheets | No link between plan, SOW value and margin |
| Timesheets | Zoho People | Not connected to billing |
| Invoicing | Finance builds from SOW + timesheets by hand | Late invoices, missed milestones |
| Management reporting | Manual consolidation | No live view of revenue, cost and P&L |

**Goal:** one platform, *Project 360*, that runs the full **Lead-to-Cash** cycle: CRM → PMO handoff → SOW → PO → delivery forecast → timesheets → invoice → P&L, and replaces Zoho CRM.

## 1a. Current process from the CFO's "Automation" document (Vodafone example)

1. **SOW request:** the client Account Manager (VF: Gopi) raises a new SOW or an extension SOW.
2. **SOW drafting:** PMO (Kavitha) writes the SOW on the **client's own Word template**. A separate Excel **forecast file** per SOW/extension holds forecast mandays × agreed day rate per role (same template, new file each time).
3. **Client procurement:** the SOW is uploaded by the client into **SAP Fieldglass**; after the client's internal approvals the **PO is released in SAP Ariba**, which commits Sandhata to deliver and the client to pay.
4. **Timesheets:** delivery staff log time in **Zoho People**. At month end PMO chases **timesheet defaulters**.
5. **CTR:** data reaches **Zoho Analytics** (about 4 hours lag). PMO downloads the **Consolidated Timesheet Report** (staff, job code, project description, approving manager, hours per day).
6. **Manual mapping:** PMO adds **SOW number and team name** to every CTR line using the forecast files.
7. **Checks:** (a) every staff member on the **VF contact list** (account roster kept in Excel, updated on on/off-boarding) appears in the CTR; (b) a **forecast vs actual mandays** tab per staff per project, accounting for **leave and public holidays**.
8. **Review:** SOW Lead → PMO Lead → PMO Head.
9. **Invoiceable value:** PMO Head applies forecast-file rates to actual working days per job code/project.
10. **Billing:** a **milestone is submitted in Fieldglass** for **Goods Received Note (GRN)** approval; once approved the **invoice is submitted in SAP Ariba**.
11. **Management accounts:** to be defined (TBD in the CFO's document).

**What Project 360 automates from this:** client SOW templates and extension SOWs linked to the parent; the forecast file becomes a forecast inside each SOW; an account roster replaces the contact-list Excel; job-code → SOW/team mapping is kept once and applied automatically; the CTR is pulled from Zoho Analytics/Zoho People (or uploaded as CSV); defaulters, missing staff, unmapped job codes, leave/holiday-adjusted forecast-vs-actual and invoiceable value are computed; the 3-level review is a tracked workflow; Fieldglass/Ariba references and GRN status are recorded on each SOW, PO and invoice.

## 2. Scope

### 2.1 In scope (MVP, this release)

1. **CRM suite** (replaces Zoho CRM)
   - Accounts, contacts, deals (pipeline stages, value, currency, probability, owner, Account Head, expected close)
   - Activities/notes on deals
   - Zoho CRM data migration via CSV import (accounts, contacts, deals)
2. **Deal → PMO handoff (automated)**
   - Moving a deal to Closed-Won creates a **PMO intake request** and a **project shell** automatically, and notifies the PMO
   - PMO accepts and assigns a Project Manager
3. **SOW management**
   - SOW template library with merge fields (`{{client_name}}`, `{{deal_value}}`, ...), billing model (Time & Material, Fixed Price, Milestone, Retainer)
   - Create SOW from template + deal data; editable sections; versioning
   - Workflow: Draft → Internal Review → Approved → Sent to Client → Signed
   - Milestones with amount, due date and status
4. **Purchase Order tracking and chasing**
   - PO request linked to SOW; status: Requested → Awaiting Client Approval → Received → Closed/Rejected
   - Chase log (each follow-up with date, channel, notes), next-follow-up date, overdue flags
   - PO value consumption (invoiced vs PO balance) with over-billing guard
5. **Resource forecast (resource loading with cost)**
   - Rate card per role (bill rate and cost rate by currency)
   - Resource plan lines: role/person, location, bill rate, cost rate, monthly FTE allocation
   - Computes monthly revenue, cost, margin and margin %; compares to SOW value
6. **Timesheets** from **Zoho People** (actual hours per employee per project per day)
7. **Invoicing**
   - Milestone invoice when a milestone is marked complete (Fixed Price / Milestone SOWs)
   - Month-end invoice for T&M SOWs from approved timesheet hours × bill rate (falls back to forecast if no timesheets)
   - Tax by billing entity (UK VAT 20%, India GST 18%, UAE VAT 5%, US 0% by default; configurable)
   - Status: Draft → Issued → Paid / Cancelled
8. **Management reporting and analytics**
   - Revenue (invoiced and forecast) by month, account, project
   - Cost (forecast and actual from timesheets) by month and project
   - P&L per project and portfolio: revenue, cost, gross margin, margin %
   - Pipeline analytics (weighted pipeline, win rate, stage funnel)
   - PO and invoice aging (receivables)
9. **Month-end timesheet reconciliation** (replaces the CTR spreadsheet work)
   - Account roster (staff per client/SOW/team with onboard/offboard dates)
   - Job code → SOW + team mapping
   - Holiday calendar per location, leave records
   - Per account and month: defaulters, rostered staff missing from CTR, CTR staff not on roster, unmapped job codes, forecast vs actual mandays, invoiceable value
   - Review workflow: SOW Lead → PMO Lead → PMO Head approval, then invoice generated from the approved figures
10. **Client procurement tracking:** Fieldglass SOW ID, Fieldglass milestone / GRN status, Ariba PO number, Ariba invoice reference
11. **Integrations**
   - Zoho People (timesheets pull, employees)
   - Zoho Analytics (push deals, projects, invoices, P&L datasets)
   - Internal event bus + outbound webhooks so every module and outside system can subscribe (`deal.closed_won`, `sow.signed`, `po.received`, `invoice.issued`, ...)
   - Mock mode for Zoho until OAuth credentials are provided
12. **Security**: login, role-based access (Admin, Sales/Account Head, PMO, Finance, Management), audit trail

### 2.1a Sales productivity (added Dec 2026, inspired by telecrm's feature list)

| Feature | How Project 360 does it |
|---|---|
| WhatsApp chat sync | Meta WhatsApp Cloud API (official). Outbound from deal/contact; inbound via signed webhook, matched to the contact by number and logged on the open deal. 24-hour customer-service window and opt-in enforced; approved templates outside the window. Personal WhatsApp accounts are not synced (against WhatsApp terms). |
| 1-click dialer | Exotel "Connect Two Numbers": rings the salesperson's phone, then the client, ExoPhone as caller ID. Call, duration and outcome logged on the deal. |
| Call recording | Exotel recording, played through Project 360 (caller, management, admin only; playback audited). Per-contact "do not record"; recording notice on the ExoPhone greeting for UK GDPR / India. |
| Simple, mobile-first | "My day" screen designed for phones, bottom tab bar, one-tap actions, installable to the home screen. |
| Real-time leaderboard | Revenue won and activity points (call 2, WhatsApp 1, meeting 3, follow-up 1) by week / month / quarter / year, refreshing every 30 seconds. |
| Custom follow-ups | One-off, recurring cadence, from call outcomes, and stage rules (e.g. Proposal → chase every 7 days); auto-closed when the deal closes. |

### 2.2 Out of scope for MVP (next phases)

- E-signature (DocuSign/Zoho Sign) for SOW and PDF rendering with company letterhead
- Accounting system sync (Zoho Books / Tally / Xero), payment reconciliation
- Email sending of PO reminders (the chase log and due dates are in; sending needs an SMTP/Zoho Mail decision)
- SSO (Azure AD / Google Workspace), multi-tenant
- Revenue recognition rules (IFRS 15) beyond invoice-based revenue

## 3. Users and roles

| Role | What they do |
|---|---|
| Sales / Account Head | Manage accounts and deals, close deals, see their account's projects |
| PMO | Accept handoffs, create SOWs, manage POs and chasing, forecasts, milestones |
| Finance | Approve SOWs commercially, raise and track invoices, tax, receivables |
| Management (CFO/CEO) | Read-only dashboards: revenue, cost, P&L, pipeline |
| Admin | Users, rate cards, tax rules, integrations |

## 4. End-to-end process (target state)

```
Lead/Deal (CRM) ──stage changes──▶ Closed-Won
      │ event: deal.closed_won
      ▼
PMO Intake (auto) ──accept/assign PM──▶ Project (Initiated)
      ▼
SOW from template ─▶ Internal Review ─▶ Approved ─▶ Sent ─▶ Signed
      │ event: sow.signed                         (milestones, rate card)
      ▼
PO Request ─▶ Awaiting client approval ─(chase log, reminders)─▶ PO Received
      │ event: po.received   → Project becomes Active
      ▼
Resource forecast (FTE × rate × months)  ◀── Zoho People timesheets (actuals)
      ▼
Invoice: milestone complete  OR  month-end T&M  ─▶ Issued ─▶ Paid
      ▼
Reports: Revenue · Cost · P&L · Pipeline · Aging  ──▶ Zoho Analytics
```

## 5. Business rules

- BR-01 A deal can only move to Closed-Won if it has an account, value, currency and Account Head.
- BR-02 Closed-Won creates exactly one PMO intake and one project per deal (idempotent).
- BR-03 A SOW can be Sent only after Approved; Signed SOWs are locked (changes need a new version / change request).
- BR-04 Invoices cannot be issued on a project without a Received PO, unless Finance overrides with a reason (logged).
- BR-05 Invoice total (excluding tax) cannot exceed remaining PO balance.
- BR-06 Month-end T&M invoice uses the **approved reconciliation** for the month: actual mandays (hours ÷ 8, configurable) × day rate from the SOW forecast line for that role.
- BR-06a Reconciliation must pass SOW Lead → PMO Lead → PMO Head review before invoicing.
- BR-06b Invoice status follows the client flow: Draft → Milestone submitted (Fieldglass) → GRN approved → Submitted (Ariba) → Paid.
- BR-07 A milestone can be invoiced once.
- BR-08 PO chase: a follow-up becomes overdue when `next_follow_up` is in the past and the PO isn't received.
- BR-09 Margin % = (Revenue − Cost) / Revenue.
- BR-10 All amounts are stored in the transaction currency; reports convert to the reporting currency (GBP default) using the FX table.

## 6. Multi-entity and currency

Sandhata operates in the UK (London, Reading), USA, UAE and India (Chennai, Hyderabad, Pune, Bengaluru). Project 360 supports:

- Billing entity per SOW (UK, US, UAE, India) → drives invoice numbering prefix and tax
- Currencies: GBP, USD, INR, AED, EUR, with an FX rate table maintained by Finance
- Offshore/onshore resource locations on forecast lines (cost rates differ)

## 7. Integration requirements

| System | Direction | Data | Mechanism |
|---|---|---|---|
| Zoho People | Inbound | Employees, timesheets (hours by project/day) | REST API v1 with OAuth2 refresh token; scheduled + on-demand sync; mapping of Zoho project/job to Project 360 project code |
| Zoho Analytics | Inbound | Consolidated Timesheet Report (CTR) | Export API (view → CSV/JSON); or CSV upload in the UI |
| Zoho Analytics | Outbound | Deals, projects, invoices, P&L tables | Zoho Analytics Bulk Import API (OAuth2), on demand + nightly |
| Zoho CRM | Inbound (one-time) | Accounts, contacts, deals | CSV export from Zoho → Project 360 import |
| Any system | Outbound | Domain events | Webhooks (HMAC-signed JSON POST) |
| Any system | Inbound | All entities | REST API (OpenAPI docs at `/docs`) |

Credentials are held as environment secrets (GitHub Codespaces secrets in dev, a vault in production), never in code.

## 8. Non-functional requirements

- Web app, responsive; works in GitHub Codespaces for development
- PostgreSQL database; every change audited (who, when, what)
- API-first: the UI uses the same REST API that integrations use
- Response time < 1 s for normal screens at 500 users
- Containerised; deployable to Azure/AWS later without code change

## 9. Open questions for the CFO

1. **Management accounts** are TBD in the CFO's document: confirm the P&L layout (by account, by SOW, by entity?) and cost basis (CTC day cost per employee?).
2. Approval matrix for SOWs: who approves above what value?
3. Reporting currency: GBP for group reporting? Monthly FX source?
4. Invoice numbering format per entity (e.g. `SUK-2026-0001`)?
5. Payment terms default (30 days?) and whether late-payment interest applies.
6. Should revenue be recognised on invoice or on effort (accrual) for T&M?
7. Which Zoho People module holds timesheets (Timesheet vs Time Tracker) and how are projects coded there?
8. Which Zoho Analytics workspace and tables should we write to?
9. Cut-over plan from Zoho CRM: date, and keep Zoho read-only for how long?

## 10. Roadmap

| Phase | Content |
|---|---|
| 1 (this build) | CRM, handoff, SOW templates, SOW, PO chasing, forecast, invoicing, reports, Zoho connectors (mock + live-ready), Codespaces |
| 2 | SOW PDF + e-signature, email reminders for PO chasing, SSO, Zoho Books sync |
| 3 | Revenue recognition, change requests, resource capacity planning across projects, AI assistant for SOW drafting |
