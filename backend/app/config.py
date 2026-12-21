import os


class Settings:
    def __init__(self) -> None:
        self.database_url = os.getenv("DATABASE_URL", "sqlite:///./project360.db")
        self.jwt_secret = os.getenv("JWT_SECRET", "dev-only-change-me")
        self.jwt_hours = int(os.getenv("JWT_HOURS", "12"))
        self.reporting_currency = os.getenv("REPORTING_CURRENCY", "GBP")
        self.hours_per_day = float(os.getenv("HOURS_PER_DAY", "8"))
        self.cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
        self.seed_demo = os.getenv("SEED_DEMO", "true").lower() == "true"
        # Zoho
        self.zoho_mode = os.getenv("ZOHO_MODE", "mock")  # mock | live
        self.zoho_client_id = os.getenv("ZOHO_CLIENT_ID", "")
        self.zoho_client_secret = os.getenv("ZOHO_CLIENT_SECRET", "")
        self.zoho_refresh_token = os.getenv("ZOHO_REFRESH_TOKEN", "")
        self.zoho_accounts_url = os.getenv("ZOHO_ACCOUNTS_URL", "https://accounts.zoho.in")
        self.zoho_people_url = os.getenv("ZOHO_PEOPLE_URL", "https://people.zoho.in")
        self.zoho_analytics_url = os.getenv("ZOHO_ANALYTICS_URL", "https://analyticsapi.zoho.in")
        self.zoho_analytics_org_id = os.getenv("ZOHO_ANALYTICS_ORG_ID", "")
        self.zoho_analytics_workspace_id = os.getenv("ZOHO_ANALYTICS_WORKSPACE_ID", "")
        self.zoho_analytics_ctr_view_id = os.getenv("ZOHO_ANALYTICS_CTR_VIEW_ID", "")
        self.webhook_timeout = float(os.getenv("WEBHOOK_TIMEOUT", "5"))
        # Public HTTPS address of this API, used for provider callbacks (Exotel status, WhatsApp webhook)
        self.public_base_url = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
        # Telephony (Exotel)
        self.telephony_mode = os.getenv("TELEPHONY_MODE", "mock")  # mock | live
        self.exotel_api_key = os.getenv("EXOTEL_API_KEY", "")
        self.exotel_api_token = os.getenv("EXOTEL_API_TOKEN", "")
        self.exotel_sid = os.getenv("EXOTEL_SID", "")
        self.exotel_subdomain = os.getenv("EXOTEL_SUBDOMAIN", "api.in.exotel.com")  # api.exotel.com (Singapore) or api.in.exotel.com (Mumbai)
        self.exotel_caller_id = os.getenv("EXOTEL_CALLER_ID", "")  # your ExoPhone
        self.exotel_webhook_token = os.getenv("EXOTEL_WEBHOOK_TOKEN", "")
        self.call_recording = os.getenv("CALL_RECORDING", "true").lower() == "true"
        # WhatsApp (Meta Cloud API)
        self.whatsapp_mode = os.getenv("WHATSAPP_MODE", "mock")  # mock | live
        self.whatsapp_token = os.getenv("WHATSAPP_TOKEN", "")
        self.whatsapp_phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
        self.whatsapp_app_secret = os.getenv("WHATSAPP_APP_SECRET", "")
        self.whatsapp_verify_token = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
        self.whatsapp_graph_version = os.getenv("WHATSAPP_GRAPH_VERSION", "v23.0")
        # Runtime
        self.environment = os.getenv("ENVIRONMENT", "development")  # development | production
        self.scheduler = os.getenv("SCHEDULER", "on").lower() == "on"
        self.admin_email = os.getenv("ADMIN_EMAIL", "")
        self.admin_password = os.getenv("ADMIN_PASSWORD", "")
        # CRM source of truth: project360 (built-in CRM) or zoho_crm (deals synced in from Zoho CRM)
        self.crm_source = os.getenv("CRM_SOURCE", "zoho_crm")  # Zoho CRM is Sandhata's source of truth for deals
        # Follow-ups (tasks, cadence rules): off while Zoho CRM owns the CRM, so tasks live in one place only.
        # FOLLOW_UPS=auto (default) | on | off
        self.follow_ups = os.getenv("FOLLOW_UPS", "auto").lower()
        # Conversations (WhatsApp inbox, click-to-call, call log and recordings): hidden for every role unless CONVERSATIONS=on.
        self.conversations = os.getenv("CONVERSATIONS", "off").lower()
        self.zoho_crm_web_url = os.getenv("ZOHO_CRM_WEB_URL", "").rstrip("/")  # e.g. https://crm.zoho.in/crm/org123456 (for "Open in Zoho CRM" links)
        self.zoho_crm_mode = os.getenv("ZOHO_CRM_MODE", "mock")  # mock | live
        self.zoho_crm_url = os.getenv("ZOHO_CRM_URL", "https://www.zohoapis.in").rstrip("/")
        self.zoho_crm_webhook_token = os.getenv("ZOHO_CRM_WEBHOOK_TOKEN", "")
        self.crm_sync_minutes = int(os.getenv("CRM_SYNC_MINUTES", "15"))
        # Accounting: invoices are issued in Zoho Books (India) / Xero (UK)
        self.accounting_mode = os.getenv("ACCOUNTING_MODE", "mock")  # mock | live
        self.zoho_books_url = os.getenv("ZOHO_BOOKS_URL", "https://www.zohoapis.in/books/v3").rstrip("/")
        self.zoho_books_org_id = os.getenv("ZOHO_BOOKS_ORG_ID", "")
        self.xero_auth = os.getenv("XERO_AUTH", "custom_connection")  # custom_connection | oauth
        self.xero_client_id = os.getenv("XERO_CLIENT_ID", "")
        self.xero_client_secret = os.getenv("XERO_CLIENT_SECRET", "")
        self.xero_refresh_token = os.getenv("XERO_REFRESH_TOKEN", "")  # first refresh token only (oauth mode); rotated copies live in the DB
        self.xero_tenant_id = os.getenv("XERO_TENANT_ID", "")
        self.payment_sync_minutes = int(os.getenv("PAYMENT_SYNC_MINUTES", "60"))
        # Exceptions digest (daily) and email
        self.digest_hour = int(os.getenv("DIGEST_HOUR", "8"))  # local server hour
        self.smtp_host = os.getenv("SMTP_HOST", "")
        self.smtp_port = int(os.getenv("SMTP_PORT", "587"))
        self.smtp_user = os.getenv("SMTP_USER", "")
        self.smtp_password = os.getenv("SMTP_PASSWORD", "")
        self.smtp_from = os.getenv("SMTP_FROM", "project360@sandhata.com")
        # E09-S07: working days (Mon-Fri) a sent timesheet pack may wait for the client's reply before it is an exception
        self.confirmation_days = int(os.getenv("CONFIRMATION_DAYS", "5"))
        self.app_url = os.getenv("APP_URL", "").rstrip("/")  # used for links in emails
        # C-suite reporting: nightly P&L pull from Zoho Books / Xero, monthly pack emailed on working day N
        self.ledger_sync_hour = int(os.getenv("LEDGER_SYNC_HOUR", "1"))  # local server hour
        self.pack_working_day = int(os.getenv("PACK_WORKING_DAY", "3"))  # working day of the month the pack goes out
        self.pack_recipients = [x.strip() for x in os.getenv("PACK_RECIPIENTS", "").split(",") if x.strip()]  # added to Management users
        self.pipeline_spread_months = int(os.getenv("PIPELINE_SPREAD_MONTHS", "6"))  # a won deal's value is spread over N months
        self.zoho_people_ctc_field = os.getenv("ZOHO_PEOPLE_CTC_FIELD", "")  # e.g. Monthly_CTC: read on employee sync
        # Single sign-on (OpenID Connect: Microsoft Entra ID, Google Workspace, ...)
        self.oidc_discovery_url = os.getenv("OIDC_DISCOVERY_URL", "")
        self.oidc_client_id = os.getenv("OIDC_CLIENT_ID", "")
        self.oidc_client_secret = os.getenv("OIDC_CLIENT_SECRET", "")
        self.sso_label = os.getenv("SSO_LABEL", "Microsoft")
        self.sso_allowed_domains = [d.strip().lower() for d in os.getenv("SSO_ALLOWED_DOMAINS", "").split(",") if d.strip()]
        self.sso_only = os.getenv("SSO_ONLY", "false").lower() == "true"  # passwords only for admin break-glass

    @property
    def follow_ups_enabled(self) -> bool:
        if self.follow_ups in ("on", "off"):
            return self.follow_ups == "on"
        return self.crm_source != "zoho_crm"

    @property
    def conversations_enabled(self) -> bool:
        return self.conversations == "on"


settings = Settings()
