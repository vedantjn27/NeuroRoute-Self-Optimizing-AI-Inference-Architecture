"""Environment configuration; loading settings performs no network operations."""

from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """Bootstrap configuration. Runtime routing settings belong in MongoDB."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="forbid",
        hide_input_in_errors=True,
    )

    mongodb_uri: SecretStr
    mongodb_db: str = Field(default="neuroroute", min_length=1)
    groq_api_key: SecretStr
    gemini_api_key: SecretStr
    admin_api_key: SecretStr
    mistral_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str | None = None
    otel_exporter_otlp_endpoint: str | None = None
    cors_origins: list[str] = Field(default_factory=list)
    app_env: Literal["development", "test", "production"] = "production"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    mongodb_connect_timeout_ms: int = Field(default=5000, gt=0)
    mongodb_max_pool_size: int = Field(default=10, gt=0)
    mongodb_server_selection_timeout_ms: int = Field(default=30000, gt=0)
    mongodb_operation_timeout_ms: int = Field(default=30000, gt=0)
    http_timeout_seconds: float = Field(default=30, gt=0)
    http_max_connections: int = Field(default=10, gt=0)
    inference_max_output_tokens: int = Field(default=4096, gt=0)
    inference_max_total_tokens: int = Field(default=65536, gt=0)
    inference_max_input_characters: int = Field(default=32000, gt=0)
    inference_max_latency_ms: int = Field(default=60000, gt=0)
    trace_preview_characters: int = Field(default=500, ge=0)
    groq_base_url: str = "https://api.groq.com/openai/v1"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    mistral_base_url: str = "https://api.mistral.ai/v1"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    @field_validator("groq_base_url", "gemini_base_url", "mistral_base_url", "openrouter_base_url")
    @classmethod
    def provider_url(cls, value: str) -> str:
        url = urlsplit(value)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise ValueError("Provider base URL must be HTTPS without credentials or query")
        return value.rstrip("/")

    @field_validator(
        "mistral_api_key",
        "openrouter_api_key",
        "tavily_api_key",
        "langfuse_public_key",
        "langfuse_secret_key",
        "langfuse_base_url",
        "otel_exporter_otlp_endpoint",
        mode="before",
    )
    @classmethod
    def blank_optional(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("mongodb_uri", "groq_api_key", "gemini_api_key", "admin_api_key")
    @classmethod
    def require_secret(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("required credential is missing")
        return value

    @field_validator("mongodb_uri")
    @classmethod
    def mongodb_scheme(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith(("mongodb://", "mongodb+srv://")):
            raise ValueError("MongoDB URI must use mongodb:// or mongodb+srv://")
        return value

    @field_validator("admin_api_key")
    @classmethod
    def admin_key_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("admin API key must contain at least 32 characters")
        return value

    @field_validator("mongodb_db")
    @classmethod
    def database_name(cls, value: str) -> str:
        if any(char in value for char in '/\\. "$*<>:|?\x00'):
            raise ValueError("invalid MongoDB database name")
        return value

    @field_validator("cors_origins")
    @classmethod
    def exact_origins(cls, values: list[str]) -> list[str]:
        if values == ["*"]:
            return values
        for value in values:
            parsed = urlsplit(value)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.path
                or parsed.query
                or parsed.fragment
                or "*" in value
            ):
                raise ValueError("CORS entries must be exact HTTP(S) origins without paths")
            try:
                _ = parsed.port
            except ValueError as exc:
                raise ValueError("invalid CORS origin port") from exc
        return list(dict.fromkeys(values))

    @model_validator(mode="after")
    def langfuse_configuration(self) -> "Settings":
        configured = bool(self.langfuse_public_key and self.langfuse_secret_key)
        if bool(self.langfuse_public_key) != bool(self.langfuse_secret_key):
            raise ValueError("Langfuse requires both public and secret keys")
        if configured and not self.langfuse_base_url:
            raise ValueError("Langfuse base URL is required when keys are configured")
        if self.langfuse_base_url:
            parsed = urlsplit(self.langfuse_base_url)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("Langfuse base URL must be an HTTPS origin")
        return self
