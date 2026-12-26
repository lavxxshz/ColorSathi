from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Paint App"
    debug: bool = True
    secret_key: str = "change-me"
    database_url: str = "sqlite:///./dev.db"

    # Login codes
    otp_ttl_minutes: int = 5
    otp_max_attempts: int = 5
    otp_max_requests_per_10_min: int = 5

    # Sessions
    session_days: int = 30
    cookie_secure: bool = False  # set COOKIE_SECURE=true once the site runs on https

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
