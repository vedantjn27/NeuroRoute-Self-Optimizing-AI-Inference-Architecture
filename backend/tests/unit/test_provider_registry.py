"""Registry safeguards with mocked persistence, independent of real credentials."""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.config import Settings
from app.db.repo_models import ModelRepository
from app.providers.base import Capability, GenRequest, GenResult, ProviderError
from app.providers.registry import Registry
from app.utils.time import utcnow


@pytest.fixture
async def registry():
    settings = Settings(
        _env_file=None,
        mongodb_uri="mongodb://localhost",
        groq_api_key="test",
        gemini_api_key="test",
        openrouter_api_key="test",
        admin_api_key="test" * 16,
    )
    async with httpx.AsyncClient() as client:
        registry = Registry(settings, client, MagicMock())
        registry.providers = {name: MagicMock() for name in ("groq", "openrouter")}
        registry.persist = AsyncMock()
        registry.db.provider_health.insert_one = AsyncMock()
        registry.models_repo.unavailable = AsyncMock()
        for name in registry.providers:
            registry.status[name] = {
                "status": "available",
                "last_success": utcnow(),
                "reason": None,
            }
            registry.models[(name, "fixture")] = {
                "provider": name,
                "model_id": "fixture",
                "enabled": True,
                "available": True,
                "capabilities": ["text"],
                "limits": {},
            }
        yield registry


def req():
    return GenRequest(
        model_id="fixture", messages=[{"role": "user", "content": "test"}], max_tokens=5
    )


async def test_openrouter_is_not_a_primary(registry):
    with pytest.raises(ProviderError, match="fallback_context_required"):
        await registry.generate("openrouter", req())
    with pytest.raises(ProviderError, match="primary_providers_not_exhausted"):
        await registry.generate_with_fallback([("openrouter", req())])


async def test_primary_failure_permits_openrouter_and_records_reason(registry):
    registry.providers["groq"].generate = AsyncMock(
        side_effect=ProviderError("groq", "http_error", 429)
    )
    registry.providers["openrouter"].generate = AsyncMock(
        return_value=GenResult(text="result", tokens_in=3, tokens_out=2, latency_ms=12)
    )
    provider, result, attempts = await registry.generate_with_fallback(
        [("groq", req()), ("openrouter", req())]
    )
    assert provider == "openrouter"
    assert result.tokens_out == 2
    assert attempts == [
        {"provider": "groq", "model_id": "fixture", "code": "http_error", "status": 429}
    ]
    assert registry.stats["openrouter|fixture"]["ok"] == 1
    registry.persist.assert_awaited()
    assert registry.quotas["openrouter|fixture"].snapshot()["measured_tokens_last_minute"] == 5


async def test_successful_generation_records_output_length_for_cost_ranking(registry):
    registry.providers["groq"].generate = AsyncMock(
        side_effect=[
            GenResult(text="short", tokens_in=3, tokens_out=4, latency_ms=12),
            GenResult(text="longer", tokens_in=3, tokens_out=8, latency_ms=14),
            GenResult(text="{}", tokens_in=3, tokens_out=100, latency_ms=10),
        ]
    )
    await registry.generate("groq", req())
    await registry.generate("groq", req())
    stats = registry.stats["groq|fixture"]
    assert stats["output_tokens_samples"] == 2
    assert 4 < stats["output_tokens_ewma"] < 8

    await registry.generate(
        "groq", GenRequest(model_id="fixture", messages=req().messages,
                           max_tokens=5, json_mode=True)
    )
    assert stats["output_tokens_samples"] == 2


def test_generation_forecast_uses_similar_lengths_and_ignores_distant_outlier(registry):
    model = "fixture"
    for tokens_in, tokens_out, latency_ms in [
        (80, 90, 450), (82, 100, 470), (85, 105, 480),
        (100, 300, 900), (105, 320, 950), (110, 340, 1000),
        (110, 900, 8000),
    ]:
        registry.observe_generation("groq", model, tokens_in, tokens_out, latency_ms)
    short_output, measured = registry.expected_output_tokens("groq", model, 82, 512)
    assert measured is True
    assert short_output < 320
    short_latency, measured = registry.expected_generation_latency(
        "groq", model, 82, 100, 5000
    )
    long_latency, _ = registry.expected_generation_latency(
        "groq", model, 105, 320, 5000
    )
    assert measured is True
    assert short_latency < long_latency
    assert short_latency < 1000


async def test_404_disables_model_and_does_not_leak_body(registry):
    registry.providers["groq"].generate = AsyncMock(
        side_effect=ProviderError("groq", "http_error", 404)
    )
    with pytest.raises(ProviderError):
        await registry.generate("groq", req())
    assert not registry.models[("groq", "fixture")]["available"]
    registry.models_repo.unavailable.assert_awaited_once_with("groq", "fixture")


async def test_stale_disabled_and_quota_exhausted_models_are_ineligible(registry):
    assert registry.eligible("groq", "fixture", Capability.TEXT)
    registry.status["groq"]["last_success"] = utcnow() - timedelta(days=1)
    assert not registry.eligible("groq", "fixture", Capability.TEXT)


async def test_billing_failure_disables_provider(registry):
    registry.providers["groq"].generate = AsyncMock(
        side_effect=ProviderError("groq", "http_error", 402)
    )
    with pytest.raises(ProviderError):
        await registry.generate("groq", req())
    assert registry.status["groq"]["reason"] == "billing_required"
    assert registry.stats["groq|__provider__"]["blocked_status"] == 402
    assert "groq" not in registry.live()
    registry.status["groq"]["last_success"] = utcnow()
    registry.models[("groq", "fixture")]["enabled"] = False
    assert not registry.eligible("groq", "fixture", Capability.TEXT)


def test_discovery_metadata_cannot_overwrite_admin_values():
    result = ModelRepository.public(
        {
            "id": "id",
            "available": True,
            "discovered": {
                "provider": "test",
                "model_id": "fixture",
                "capabilities": ["text"],
                "fallback_only": True,
                "price_in_per_mtok": 0,
            },
            "overrides": {"enabled": False, "tier": "large", "price_in_per_mtok": 1},
        }
    )
    assert result["enabled"] is False
    assert result["tier"] == "large"
    assert result["price_in_per_mtok"] == 1
    assert result["fallback_only"] is True
