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


settings = Settings()
