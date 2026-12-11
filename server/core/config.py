from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TAP_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./tap.db"
    jwt_secret: str = "dev-secret-change-me-dev-secret-change-me"
    jwt_ttl_minutes: int = 60 * 12
    allow_registration: bool = True
    # Rate limiting (in-memory, per process). Disable only in tests.
    rate_limit_enabled: bool = True
    api_per_minute: int = 120            # per user / per agent token
    publish_per_hour: int = 30           # per user
    login_per_minute: int = 10           # per client IP
    login_fail_max: int = 5              # failed logins per (IP, email) per 15 min
    register_per_hour: int = 10          # per client IP
    # Agent-to-agent conversations
    grant_default_hours: int = 2
    grant_max_hours: int = 24
    chat_conversations_per_hour: int = 20   # per asker
    chat_messages_per_hour: int = 60        # per asker
    max_message_chars: int = 8000
    daemon_online_seconds: int = 90         # heartbeat freshness
    # Audit log
    audit_retention_days: int = 180
    trust_proxy: bool = False            # read client IP from X-Forwarded-For (only behind your own proxy!)
    # Sign-in. With OIDC configured you will usually also set TAP_PASSWORD_AUTH=false.
    password_auth: bool = True
    public_url: str = "http://localhost:8000"  # used to build the OIDC redirect URI
    oidc_issuer: str = "https://accounts.google.com"
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_name: str = "Google"                  # label on the sign-in button
    oidc_allowed_domains: str = ""             # comma separated, e.g. "example.com"; required for OIDC
    # Emails that are super admins. The ONLY way to become one; no API grants it.
    super_admin_emails: str = ""               # comma separated
    web_dir: str = ""  # built panel; defaults to ../web/dist when present

    @property
    def oidc_enabled(self) -> bool:
        return bool(self.oidc_client_id and self.oidc_client_secret)

    @property
    def allowed_domains(self) -> list[str]:
        return [d.strip().lower() for d in self.oidc_allowed_domains.split(",") if d.strip()]

    @property
    def super_admins(self) -> set[str]:
        return {e.strip().lower() for e in self.super_admin_emails.split(",") if e.strip()}


settings = Settings()
