import os


class Settings:
    def __init__(self) -> None:
        self.database_url = os.getenv("DATABASE_URL", "sqlite:///./project360.db")
        self.jwt_secret = os.getenv("JWT_SECRET", "dev-only-change-me")
        self.jwt_hours = int(os.getenv("JWT_HOURS", "12"))
        self.reporting_currency = os.getenv("REPORTING_CURRENCY", "GBP")
        self.hours_per_day = float(os.getenv("HOURS_PER_DAY", "8"))
        self.cors_origins = os.getenv("CORS_ORIGINS", "*").split(",")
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


settings = Settings()
