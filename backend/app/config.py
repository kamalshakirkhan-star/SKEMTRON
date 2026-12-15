import os
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "SKEMTRON Pharmacy Management System"
    environment: str = "local"
    database_url: str = "sqlite:///./data/skemtron.db"
    cors_origins: list[str] = ["http://localhost:5173"]
    auth_secret: str = os.getenv(
        "SKEMTRON_AUTH_SECRET",
        "change-this-local-development-secret",
    )
    auth_token_minutes: int = 480
    sms_gateway_url: str = ""
    sms_gateway_api_key: str = ""
    cloud_sync_url: str = ""
    cloud_sync_api_key: str = ""

    model_config = SettingsConfigDict(
        env_prefix="SKEMTRON_",
        env_file=".env",
        extra="ignore",
    )


settings = Settings()

if settings.environment != "local" and settings.auth_secret == "change-this-local-development-secret":
    raise RuntimeError("SKEMTRON_AUTH_SECRET must be set outside local environment")
