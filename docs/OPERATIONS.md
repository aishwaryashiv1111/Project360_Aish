# Project 360: Operations runbook

Owner (business): PMO Head · Owner (technical): Sandhata automation practice

## 1. Hosting

Project 360 is two containers plus PostgreSQL 16:

- `backend/Dockerfile`: the FastAPI API on port 8000 (non-root, health check on `/api/health`).
- `frontend/Dockerfile`: nginx (non-root) on port 8080, serving the built React UI and proxying `/api/` to the
  backend at `http://backend:8000`. It sets the Content-Security-Policy and other security headers for the UI.

`docker-compose.yml` wires them together. Put HTTPS in front of the frontend container (load balancer or
reverse proxy); the API sends `Strict-Transport-Security` when `ENVIRONMENT=production`.

| Option | App | Database |
|---|---|---|
| Azure (recommended if Sandhata is on Microsoft 365) | Azure Container Apps, 1 replica, min 1 | Azure Database for PostgreSQL Flexible Server, zone-redundant, PITR 35 days |
| AWS | ECS Fargate or App Runner | RDS for PostgreSQL, automated backups 35 days |

Run a single app replica, or set `SCHEDULER=off` on all but one replica: the scheduler (CRM sync, payment sync, daily digest) runs inside the app process.

Health check: `GET /api/health` returns 200 with the integration modes.

## 2. Production settings

Set `ENVIRONMENT=production`. The app refuses to start if any of these are unsafe:

| Setting | Rule |
|---|---|
| `JWT_SECRET` | random, at least 32 characters (`openssl rand -hex 32`) |
| `SEED_DEMO` | `false` (demo users have a published password) |
| `CORS_ORIGINS` | the app's own address, e.g. `https://project360.sandhata.com` (never `*`) |
| `DATABASE_URL` | PostgreSQL, e.g. `postgresql+psycopg://user:pass@host:5432/project360?sslmode=require` |

First start on an empty database: set `ADMIN_EMAIL` and `ADMIN_PASSWORD`; that admin then adds users and roles (Admin → Users). Remove `ADMIN_PASSWORD` afterwards.

Keep every secret (JWT, Zoho, Xero, Exotel, WhatsApp, OIDC, SMTP) in the platform's secret store (Azure Key Vault / AWS Secrets Manager), never in the repository.

## 3. Single sign-on (Microsoft Entra ID)

1. Entra admin centre → App registrations → New registration, name "Project 360", single tenant.
2. Redirect URI (Web): `https://<app address>/api/auth/sso/callback`.
3. Certificates & secrets → new client secret.
4. Set `OIDC_DISCOVERY_URL=https://login.microsoftonline.com/<tenant-id>/v2.0/.well-known/openid-configuration`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `SSO_LABEL=Microsoft`, `SSO_ALLOWED_DOMAINS=sandhata.com`, `PUBLIC_BASE_URL`.
5. When everyone can sign in, set `SSO_ONLY=true`: passwords then work only for admin accounts (break-glass).

Google Workspace works the same way with `https://accounts.google.com/.well-known/openid-configuration`. A person must already exist in Project 360 with the same email; SSO never creates users or grants roles.

## 4. Backups and restore

- Managed database backups (PITR) are the primary protection. Turn them on with 35-day retention.
- `scripts/backup.sh` adds a logical dump (custom format, verified after writing, old dumps pruned after `RETAIN_DAYS`). Schedule it nightly and copy `BACKUP_DIR` to separate storage (another region or account).
- Restore drill, quarterly: restore the latest dump into a scratch database and open the app against it.

```bash
DATABASE_URL=... BACKUP_DIR=/backups RETAIN_DAYS=30 scripts/backup.sh
pg_restore --clean --if-exists --no-owner --dbname="postgresql://user:pass@host/project360_restore" /backups/project360_<timestamp>.dump
```

## 5. Integrations: switching to live

Each integration runs in `mock` until switched to `live`. Switch one at a time and watch **Integrations → Recent runs**.

| Integration | Settings | Check after switching |
|---|---|---|
| Zoho CRM (deals in) | `CRM_SOURCE=zoho_crm`, `ZOHO_CRM_MODE=live`, Zoho OAuth (scope `ZohoCRM.modules.READ`), `ZOHO_CRM_WEBHOOK_TOKEN` | Deals → "Sync from Zoho CRM" shows real deals; Closed-Won ones appear in the PMO inbox |
| Zoho Books (India invoices) | `ACCOUNTING_MODE=live`, `ZOHO_BOOKS_ORG_ID`, Zoho OAuth scope `ZohoBooks.fullaccess.all`, Admin → Billing entities: IN = zoho_books + GST tax id | Post one invoice; it appears as a draft in Books |
| Xero (UK invoices) | `XERO_AUTH=custom_connection` + `XERO_CLIENT_ID/SECRET`, or `XERO_AUTH=oauth` + first `XERO_REFRESH_TOKEN` + `XERO_TENANT_ID`; UK = xero + tax type (e.g. OUTPUT2) | Post one invoice; it appears as a draft in Xero |
| Zoho People / Analytics | see README | Timesheets → Sync shows real hours |
| Exotel / WhatsApp | see README | a test call / template message |
| Email digest | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `APP_URL`, `DIGEST_HOUR` | Exceptions → "Send digest now" |

Zoho CRM webhook: in Zoho CRM create a workflow rule on Deals, "Stage is Closed Won", action Webhook → `POST https://<app>/api/webhooks/zoho-crm?token=<ZOHO_CRM_WEBHOOK_TOKEN>` with parameter `deal_id = ${Deals.Deal Id}`. The scheduled sync (every `CRM_SYNC_MINUTES`) catches anything the webhook misses.

Xero rotates its refresh token on every refresh. In `oauth` mode the current token is kept in the `oauth_tokens` table; never restore an old database copy over a live one without reconnecting Xero.

## 6. Security checklist

Done in the application:

- Passwords hashed with bcrypt; JWT sessions expire after `JWT_HOURS` (default 12).
- Role-based access on every endpoint; management is read-only; maker-checker on write-offs, PO value changes and below-rate-card prices.
- Sign-in throttling (5 failures per 15 minutes per address and account); SSO with issuer, audience, signature and nonce checks.
- Security headers: Content-Security-Policy, X-Frame-Options DENY, nosniff, HSTS in production.
- Webhooks: Meta signature (HMAC-SHA256), Exotel and Zoho CRM shared tokens; outbound webhooks signed.
- Call recordings and provider URLs never exposed to the browser; playback audited.
- Every write recorded in the audit log.

Still to do before go-live (not code):

- Independent penetration test of the deployed app.
- Data protection impact assessment for call recording and WhatsApp (UK GDPR, India DPDP Act 2023).
- Access review: who has which role, reviewed quarterly.
- Monitoring and alerts on the health check, error rate and failed integration runs.

## 7. Routine operations

| When | What |
|---|---|
| Daily, `DIGEST_HOUR` | Exceptions digest emailed to PMO, Finance and Sales |
| Every `CRM_SYNC_MINUTES` | Zoho CRM sync (if `CRM_SOURCE=zoho_crm`) |
| Every `PAYMENT_SYNC_MINUTES` | Payment status from Zoho Books / Xero |
| Month end | Sync timesheets → build reconciliation → SOW Lead / PMO Lead / PMO Head sign-off → invoices → post to accounting |
| Monthly | Update FX rates (Admin → FX rates) |
| Quarterly | Restore drill, access review |
