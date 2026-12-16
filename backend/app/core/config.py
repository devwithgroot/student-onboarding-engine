from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Process-level configuration from the environment.

    Business policy (reminder interval, quiet hours, retries...) is NOT here: it lives in
    PostgreSQL so admins can change it at runtime. See modules/admin/policy.py.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://alcovia:alcovia@localhost:5432/alcovia"
    secret_key: str = "dev-only-change-me"
    razorpay_webhook_secret: str = "whsec_local_demo"
    public_app_url: str = "http://localhost:5173"
    public_api_url: str = "http://localhost:8000"
    demo_mode: bool = True
    log_level: str = "INFO"
    admin_token_ttl_hours: int = 12
    cors_origins: str = "http://localhost:5173"

    # Worker tuning
    worker_poll_seconds: float = 1.0
    worker_batch_size: int = 20
    notification_lease_seconds: int = 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
