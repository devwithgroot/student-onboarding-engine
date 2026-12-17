from functools import lru_cache

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_DEFAULTS = {"dev-only-change-me", "whsec_local_demo", "change-me-in-any-shared-environment"}


class Settings(BaseSettings):
    """Process-level configuration from the environment.

    Business policy (reminder interval, quiet hours, retries...) is NOT here: it lives in
    PostgreSQL so admins can change it at runtime. See modules/admin/policy.py.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # "development" (local, Docker Compose, CI) or "production" (any hosted deployment).
    app_env: str = "development"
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

    @field_validator("database_url")
    @classmethod
    def _psycopg_driver(cls, url: str) -> str:
        # Hosting providers hand out postgres:// or postgresql:// URLs; SQLAlchemy needs the driver.
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url.removeprefix(prefix)
        return url

    @model_validator(mode="after")
    def _no_dev_secrets_in_production(self):
        if self.app_env == "production":
            for name in ("secret_key", "razorpay_webhook_secret"):
                value = getattr(self, name)
                if value in INSECURE_DEFAULTS or len(value) < 32:
                    raise ValueError(f"{name.upper()} must be set to a random value of 32+ characters in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
