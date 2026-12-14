from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_SECRET_KEY = "dev-only-change-in-env-secret-key-32chars"
_DEFAULT_API_KEY = "dev-only-change-in-env-api-key"
_DEFAULT_ADMIN_PASSWORD = "ChangeMe@12345"


class Settings(BaseSettings):
    environment: Literal["development", "production", "test"] = "development"
    database_url: str = "sqlite+aiosqlite:///./orders_local.db"
    secret_key: str = _DEFAULT_SECRET_KEY
    api_key: str = _DEFAULT_API_KEY
    openai_api_key: str = ""
    log_level: str = "INFO"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173", "http://127.0.0.1:8000"]
    admin_email: str = "admin@demo.com"
    admin_password: str = _DEFAULT_ADMIN_PASSWORD

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        if self.environment == "production":
            weak_fields: list[str] = []
            if self.secret_key == _DEFAULT_SECRET_KEY or len(self.secret_key) < 32:
                weak_fields.append("SECRET_KEY (>= 32 ký tự và khác giá trị mặc định)")
            if self.api_key == _DEFAULT_API_KEY or len(self.api_key) < 16:
                weak_fields.append("API_KEY (>= 16 ký tự và khác giá trị mặc định)")
            if self.admin_password == _DEFAULT_ADMIN_PASSWORD or len(self.admin_password) < 10:
                weak_fields.append("ADMIN_PASSWORD (>= 10 ký tự và khác giá trị mặc định)")
            if weak_fields:
                raise ValueError(
                    "Cấu hình bảo mật không đạt chuẩn production cho: " + ", ".join(weak_fields)
                )
        return self


settings = Settings()
