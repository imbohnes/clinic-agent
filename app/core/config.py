from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


_DEVELOPMENT_SECRET = "local-development-only-change-this-secret"


class Settings(BaseSettings):
    app_name: str = "AI Clinic Management Agent"
    environment: str = "local"
    log_level: str = "INFO"
    database_url: str = (
        "postgresql+psycopg://clinic:ClinicDev2026_Strong@localhost:5432/clinic"
    )

    clinic_timezone: str = "Asia/Tehran"
    patient_token_secret: str = _DEVELOPMENT_SECRET
    patient_token_expire_minutes: int = 60 * 24

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


def validate_security_settings(settings: Settings) -> None:
    """Reject insecure JWT configuration in production."""
    environment = settings.environment.strip().lower()

    if environment not in {"production", "prod"}:
        return

    secret = settings.patient_token_secret

    if secret == _DEVELOPMENT_SECRET:
        raise RuntimeError(
            "PATIENT_TOKEN_SECRET must not use the development secret in production"
        )

    if len(secret.encode("utf-8")) < 32:
        raise RuntimeError(
            "PATIENT_TOKEN_SECRET must be at least 32 bytes in production"
        )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()