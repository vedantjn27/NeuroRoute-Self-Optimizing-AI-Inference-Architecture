"""Provider boundary checks with synthetic HTTP responses confined to tests."""

import httpx
import pytest
from pydantic import SecretStr

from app.providers.base import GenRequest, ProviderError
from app.providers.circuit_breaker import CircuitBreaker
from app.providers.groq import GroqProvider
from app.providers.openai_compatible import OpenAICompatibleProvider
from app.providers.quota import rate_limit_headers


async def test_missing_usage_stays_unknown():
    async def handle(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "answer"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        provider = OpenAICompatibleProvider(
            "test", "https://provider.test", SecretStr("test"), client
        )
        result = await provider.generate(
            GenRequest(model_id="test-model", messages=[], max_tokens=5)
        )
        assert result.tokens_in is None
        assert result.tokens_out is None
        assert result.latency_ms >= 0


async def test_provider_error_does_not_include_response_secrets():
    async def handle(request):
        return httpx.Response(429, text="private-provider-detail")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        provider = OpenAICompatibleProvider(
            "test", "https://provider.test", SecretStr("test"), client
        )
        with pytest.raises(ProviderError) as error:
            await provider.generate(GenRequest(model_id="test-model", messages=[], max_tokens=5))
        assert error.value.status == 429
        assert "private-provider-detail" not in str(error.value)


def test_circuit_allows_one_probe_and_recovers(monkeypatch):
    now = [0.0]
    monkeypatch.setattr("app.providers.circuit_breaker.time.monotonic", lambda: now[0])
    breaker = CircuitBreaker(2, 10)
    breaker.fail()
    assert breaker.acquire()
    breaker.fail()
    assert not breaker.acquire()
    now[0] = 11
    assert breaker.acquire()
    assert not breaker.acquire()
    breaker.succeed()
    assert breaker.state == "closed"
    assert breaker.acquire()


def test_quota_headers_exclude_credentials():
    assert rate_limit_headers({"Authorization": "private", "Retry-After": "10"}) == {
        "retry-after": "10"
    }


@pytest.mark.asyncio
async def test_groq_low_reasoning_is_sent_only_for_supported_models():
    async with httpx.AsyncClient() as client:
        provider = GroqProvider("groq", "https://provider.test", SecretStr("test"), client)
        request = GenRequest(
            model_id="openai/gpt-oss-20b", messages=[], max_tokens=128,
            reasoning_effort="low",
        )
        assert provider.payload(request)["reasoning_effort"] == "low"
        with pytest.raises(ProviderError) as error:
            provider.payload(request.model_copy(update={"model_id": "other-model"}))
        assert error.value.code == "reasoning_effort_unsupported"
