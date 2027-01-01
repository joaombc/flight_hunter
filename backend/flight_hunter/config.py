from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ignav_api_key: str = ""
    serpapi_api_key: str = ""
    duffel_access_token: str = ""
    travelpayouts_token: str = ""

    ignav_base_url: str = "https://ignav.com/api"
    serpapi_base_url: str = "https://serpapi.com"
    duffel_base_url: str = "https://api.duffel.com"
    travelpayouts_base_url: str = "https://api.travelpayouts.com"
    fx_base_url: str = "https://api.frankfurter.dev/v1"

    max_requests_per_search: int = 40
    serpapi_max_requests_per_search: int = 6
    max_requests_per_month: int = 2000
    serpapi_max_requests_per_month: int = 240

    max_tracking_requests_per_month: int = 200

    # Price alerts by email. Off until SMTP_HOST and EMAIL_TO are set.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_to: str = ""
    email_from: str = ""

    # Claude suggests hubs and airports. Billed by Anthropic, so it has to be turned on.
    llm_planner: bool = False
    anthropic_api_key: str = ""
    llm_model: str = "claude-opus-5-6"
    max_planner_calls_per_month: int = 100

    cache_ttl_seconds: int = 1800
    database_path: str = "flight_hunter.db"

    # Any extension may call the API unless you pin yours: chrome-extension://<id>
    allowed_origin_regex: str = r"chrome-extension://[a-p]{32}|http://(localhost|127\.0\.0\.1):5173"

    min_self_transfer_minutes: int = 240
    max_self_transfer_minutes: int = 36 * 60

    def search_cap(self, provider: str) -> int:
        return self.serpapi_max_requests_per_search if provider == "serpapi" else self.max_requests_per_search

    def month_cap(self, provider: str) -> int:
        return self.serpapi_max_requests_per_month if provider == "serpapi" else self.max_requests_per_month
