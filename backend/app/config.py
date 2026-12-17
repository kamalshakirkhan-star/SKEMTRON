import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIRECTORY = PROJECT_ROOT / "data"


class Settings(BaseSettings):
    app_name: str = "SKEMTRON Pharmacy Management System"
    environment: str = "local"
    database_url: str = f"sqlite:///{(DEFAULT_DATA_DIRECTORY / 'skemtron.db').as_posix()}"
    data_directory: Path = DEFAULT_DATA_DIRECTORY
    postgres_backup_confirmed: bool = False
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
        env_file=PROJECT_ROOT / ".env",
        extra="ignore",
    )


settings = Settings()
settings.data_directory = settings.data_directory.expanduser().resolve()

if settings.environment != "local" and settings.auth_secret == "change-this-local-development-secret":
    raise RuntimeError("SKEMTRON_AUTH_SECRET must be set outside local environment")
