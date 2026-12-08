"""Security-sensitive configuration validation without network or local secrets."""

import secrets
from collections.abc import Iterator

import pytest
from pydantic import ValidationError

from app.config import Settings


@pytest.fixture(autouse=True)
def isolate_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    yield


def credentials() -> dict[str, object]:
    return {
        "mongodb_uri": "mongodb://localhost:27017",
        "groq_api_key": secrets.token_urlsafe(32),
        "gemini_api_key": secrets.token_urlsafe(32),
        "admin_api_key": secrets.token_urlsafe(48),
    }


def test_optional_blank_keys_are_disabled_and_secrets_are_redacted() -> None:
    values = credentials()
    settings = Settings.model_validate({**values, "mistral_api_key": ""})
    assert settings.mistral_api_key is None
    assert settings.cors_origins == []
    for key in ("admin_api_key", "groq_api_key", "gemini_api_key"):
        assert str(values[key]) not in repr(settings)
        assert str(values[key]) not in settings.model_dump_json()


def test_invalid_uri_is_not_exposed_in_validation_message() -> None:
    sensitive_uri = "invalid://user:private-password@host"
    with pytest.raises(ValidationError) as error:
        Settings.model_validate({**credentials(), "mongodb_uri": sensitive_uri})
    assert sensitive_uri not in str(error.value)
    assert "private-password" not in str(error.value)


@pytest.mark.parametrize("name", ["mongodb_uri", "groq_api_key", "gemini_api_key", "admin_api_key"])
def test_required_credentials_reject_blank_values(name: str) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({**credentials(), name: " "})


@pytest.mark.parametrize(
    "origin",
    [
        "https://*.example.com",
        "https://site.test/path",
        "https://user:pass@site.test",
        "file:///tmp",
        "https://a:99999",
    ],
)
def test_cors_rejects_unsafe_origins(origin: str) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({**credentials(), "cors_origins": [origin]})


def test_environment_overrides_dotenv(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("MONGODB_DB=from_file\n", encoding="utf-8")
    monkeypatch.setitem(Settings.model_config, "env_file", env_file)
    monkeypatch.setenv("MONGODB_DB", "from_environment")
    settings = Settings.model_validate(credentials())
    assert settings.mongodb_db == "from_environment"


def test_cors_accepts_explicit_origin_and_removes_duplicates() -> None:
    settings = Settings.model_validate(
        {
            **credentials(),
            "cors_origins": [
                "http://localhost:5173",
                "http://localhost:5173",
                "https://app.example.com",
            ],
        }
    )
    assert settings.cors_origins == ["http://localhost:5173", "https://app.example.com"]


def test_cors_accepts_all_origins() -> None:
    settings = Settings.model_validate({**credentials(), "cors_origins": ["*"]})
    assert settings.cors_origins == ["*"]


def test_cors_rejects_mixed_wildcard_and_explicit_origins() -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({**credentials(), "cors_origins": ["*", "https://site.test"]})
