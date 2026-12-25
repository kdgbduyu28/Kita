"""Runtime settings, read from KITA_* environment variables (or backend/.env)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="KITA_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://kita:kita@localhost:5433/kita"
    secret_key: str = "dev-only-change-me"
    cookie_secure: bool = True
    demo_seller_slug: str = "lakbay-bags"
    demo_user_email: str = "demo@kita.local"
    internal_secret: str = ""
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:8b"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    webhook_url: str = ""
    webhook_secret: str = ""
    fernet_key: str = ""
    worker: str = "off"  # "inprocess" runs the job loop inside the API process
    turnstile_secret: str = ""
    xero_client_id: str = ""
    xero_client_secret: str = ""
    xero_redirect_uri: str = "http://localhost:5173/api/v1/xero/callback"
    xero_scopes: str = (
        "openid profile email offline_access accounting.transactions accounting.settings.read"
    )
    # The seller's own TikTok Shop custom app. All three (and fernet_key) or it stays hidden.
    tiktok_app_key: str = ""
    tiktok_app_secret: str = ""
    tiktok_service_id: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
