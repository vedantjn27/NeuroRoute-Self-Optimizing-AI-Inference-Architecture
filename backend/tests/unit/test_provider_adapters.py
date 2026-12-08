"""Provider contracts exercised against deterministic HTTP fixtures."""

import json

import httpx
import pytest
from pydantic import SecretStr

from app.providers.base import Capability, GenRequest, ProviderError
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider
from app.providers.mistral import MistralProvider
from app.providers.openai_compatible import OpenAICompatibleProvider
from app.providers.openrouter import OpenRouterProvider


def request():
    return GenRequest(
        model_id="fixture", messages=[{"role": "user", "content": "test"}], max_tokens=10
    )


async def test_gemini_pagination_and_usage():
    calls = []

    async def handle(req):
        calls.append(req)
        assert req.headers["x-goog-api-key"] == "credential"
        assert "credential" not in str(req.url)
        if req.method == "GET":
            if "pageToken" in req.url.params:
                return httpx.Response(
                    200,
                    json={
                        "models": [
                            {
                                "name": "models/embed-fixture",
                                "supportedGenerationMethods": ["embedContent"],
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/fixture",
                            "inputTokenLimit": 100,
                            "supportedGenerationMethods": ["generateContent"],
                        }
                    ],
                    "nextPageToken": "next",
                },
            )
        body = json.loads(req.content)
        assert body["systemInstruction"]["parts"] == [{"text": "instruction"}]
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": "reasoning", "thought": True}, {"text": "answer"}]
                        },
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 4,
                    "candidatesTokenCount": 3,
                    "thoughtsTokenCount": 2,
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        adapter = GeminiProvider("gemini", "https://provider.test", SecretStr("credential"), client)
        models = await adapter.list_models()
        assert len(models) == 2
        assert Capability.EMBED in models[1].capabilities
        req = request()
        req.messages.insert(0, {"role": "system", "content": "instruction"})
        result = await adapter.generate(req)
        assert result.text == "answer"
        assert result.tokens_in == 4 and result.tokens_out == 5
        assert models[0].price_in_per_mtok is None


async def test_gemini_rejects_pagination_cycles():
    async def handle(req):
        return httpx.Response(200, json={"models": [], "nextPageToken": "repeat"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        adapter = GeminiProvider("gemini", "https://provider.test", SecretStr("credential"), client)
        with pytest.raises(ProviderError, match="pagination_cycle"):
            await adapter.list_models()


async def test_stream_preserves_terminal_usage():
    payload = 'data: {"choices":[{"delta":{"content":"part"},"finish_reason":null}]}\n\n'
    payload += 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
    payload += 'data: {"choices":[],"usage":{"prompt_tokens":2,"completion_tokens":1}}\n\n'
    payload += "data: [DONE]\n\n"

    async def handle(req):
        assert json.loads(req.content)["stream_options"]["include_usage"]
        return httpx.Response(200, text=payload, headers={"content-type": "text/event-stream"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        adapter = OpenAICompatibleProvider(
            "test", "https://provider.test", SecretStr("credential"), client
        )
        chunks = [chunk async for chunk in adapter.stream(request())]
        assert "".join(chunk.text for chunk in chunks) == "part"
        assert chunks[-1].tokens_in == 2
        assert chunks[-1].tokens_out == 1


async def test_stream_rejects_early_disconnect():
    async def handle(req):
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"partial"}}]}\n\n')

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        adapter = OpenAICompatibleProvider(
            "test", "https://provider.test", SecretStr("credential"), client
        )
        with pytest.raises(ProviderError, match="truncated_stream"):
            _ = [chunk async for chunk in adapter.stream(request())]


async def test_openrouter_free_catalog_and_payload_guard():
    def item(identifier, prices):
        return {
            "id": identifier,
            "pricing": prices,
            "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
        }

    async def handle(req):
        return httpx.Response(
            200,
            json={
                "data": [
                    item("ok:free", {"prompt": "0", "completion": "0"}),
                    item("paid:free", {"prompt": "1", "completion": "0"}),
                    item("missing:free", {"prompt": "0"}),
                    item("other", {"prompt": "0", "completion": "0"}),
                    item("request-fee:free", {"prompt": "0", "completion": "0", "request": "1"}),
                    item("nan:free", {"prompt": "NaN", "completion": "0"}),
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        adapter = OpenRouterProvider(
            "openrouter", "https://provider.test", SecretStr("credential"), client
        )
        with pytest.raises(ProviderError, match="free_model_not_verified"):
            adapter.payload(request())
        models = await adapter.list_models()
        assert [model.model_id for model in models] == ["ok:free"]
        assert models[0].fallback_only is True
        req = request().model_copy(update={"model_id": "ok:free"})
        body = adapter.payload(req)
        assert body["provider"]["max_price"] == {"prompt": 0, "completion": 0}
        assert body["provider"]["allow_fallbacks"] is False
        adapter._catalog_at = 0
        with pytest.raises(ProviderError, match="free_model_not_verified"):
            adapter.payload(req)


async def test_mistral_metadata_and_groq_heuristic_are_distinct():
    async def handle(req):
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "fixture",
                        "owned_by": "Meta",
                        "context_window": 100,
                        "max_context_length": 200,
                        "capabilities": {"completion_chat": True, "vision": True},
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        mistral = MistralProvider(
            "mistral", "https://provider.test", SecretStr("credential"), client
        )
        groq = GroqProvider("groq", "https://provider.test", SecretStr("credential"), client)
        m = (await mistral.list_models())[0]
        g = (await groq.list_models())[0]
        assert m.metadata["capability_source"] == "provider"
        assert Capability.VISION in m.capabilities
        assert g.metadata["capability_source"] == "heuristic"
        assert Capability.VISION not in g.capabilities


async def test_response_size_guard():
    async def handle(req):
        return httpx.Response(200, content=b"x" * 100)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        adapter = OpenAICompatibleProvider(
            "test", "https://provider.test", SecretStr("credential"), client
        )
        adapter.policy = adapter.policy.model_copy(update={"max_response_bytes": 10})
        with pytest.raises(ProviderError, match="response_too_large"):
            await adapter.generate(request())


async def test_gemini_speech_and_image_models_are_not_text_candidates():
    async def handle(req):
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/fixture-tts",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/fixture-image",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/gemini-fixture-flash",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/lyria-3-pro-preview",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/nano-banana-pro-preview",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        adapter = GeminiProvider("gemini", "https://provider.test", SecretStr("credential"), client)
        models = await adapter.list_models()
        assert [model.model_id for model in models if Capability.TEXT in model.capabilities] == [
            "gemini-fixture-flash"
        ]


async def test_embedding_order_and_unknown_gemini_usage():
    async def handle(req):
        if "batchEmbedContents" in req.url.path:
            return httpx.Response(200, json={"embeddings": [{"values": [0.1, 0.2]}]})
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.3, 0.4]},
                    {"index": 0, "embedding": [0.1, 0.2]},
                ],
                "usage": {"prompt_tokens": 4},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        adapter = OpenAICompatibleProvider(
            "mistral", "https://provider.test", SecretStr("credential"), client
        )
        result = await adapter.embed("fixture", ["one", "two"])
        assert result.vectors == [[0.1, 0.2], [0.3, 0.4]]
        assert result.tokens_in == 4
        gemini = GeminiProvider("gemini", "https://provider.test", SecretStr("credential"), client)
        result = await gemini.embed("fixture", ["one"])
        assert result.tokens_in is None
        assert len(result.vectors) == 1


async def test_gemini_single_embedding_uses_provider_token_count():
    async def handle(req):
        if "countTokens" in req.url.path:
            assert req.headers["x-goog-api-key"] == "credential"
            return httpx.Response(200, json={"totalTokens": 7})
        assert "batchEmbedContents" in req.url.path
        return httpx.Response(200, json={"embeddings": [{"values": [0.1, 0.2]}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        adapter = GeminiProvider("gemini", "https://provider.test", SecretStr("credential"), client)
        result = await adapter.embed("fixture", ["count this query"])
        assert result.tokens_in == 7
        assert result.usage_source == "provider_count_tokens"


async def test_groq_transcription_is_multipart_and_measured():
    async def handle(req):
        assert req.headers["content-type"].startswith("multipart/form-data")
        assert b"fixture" in req.content
        return httpx.Response(200, json={"text": "transcribed", "duration": 1.25})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        adapter = GroqProvider("groq", "https://provider.test", SecretStr("credential"), client)
        result = await adapter.transcribe("fixture", b"test-audio", "audio/wav")
        assert result.text == "transcribed"
        assert result.duration_seconds == 1.25
        assert result.latency_ms >= 0
