"""Tool input guards and multipart media execution with provider fixtures."""

import io
import wave
from unittest.mock import AsyncMock

import httpx
import pytest
from PIL import Image
from pydantic import SecretStr

from app.core.media import check_audio, check_image
from app.providers.base import Chunk, GenResult, STTResult
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider
from app.rag.grounding import citations_from_answer
from app.tools.calculator import calculate
from app.tools.settings import ToolSettings
from app.tools.sympy_tool import _compute
from app.tools.url_fetch import fetch
from tests.unit.test_foundation import client as _client
from tests.unit.test_inference import setup

client = _client


def test_calculator_and_symbolic_restrict_expressions():
    cfg = ToolSettings()
    assert calculate("(12 + 3) / 5", cfg) == 3
    with pytest.raises(ValueError):
        calculate("__import__('os')", cfg)
    with pytest.raises(ValueError):
        calculate("2 ** 100", cfg)
    assert _compute("solve", "x*x-4", "x")["solutions"] == ["-2", "2"]
    with pytest.raises(ValueError):
        _compute("simplify", "x.__class__", "x")


async def test_url_fetch_blocks_loopback_before_network():
    mock_client = AsyncMock()
    with pytest.raises(ValueError, match="fetch_private_address_blocked"):
        await fetch(mock_client, "https://127.0.0.1/private", ToolSettings())
    mock_client.stream.assert_not_called()


def test_media_signatures_and_unicode_web_citation():
    cfg = ToolSettings()
    with pytest.raises(ValueError):
        check_image(b"not an image", "image/png", cfg)
    with pytest.raises(ValueError):
        check_audio(b"not audio", "audio/wav", cfg)
    citations, unknown = citations_from_answer(
        "Answer【web:0】",
        [
            {
                "chunk_id": "web:0",
                "doc_id": "https://example.org",
                "score": 0.8,
                "source_url": "https://example.org",
            }
        ],
    )
    assert citations[0]["source_url"] == "https://example.org"
    assert unknown == []


def test_multipart_image_inference_records_vision_node(client):
    session, services = client
    headers, _ = setup(services)
    services.tools.vision_provider = "gemini"
    services.tools.vision_model = "vision-test-model"
    services.registry.models[("gemini", "vision-test-model")] = {}
    services.registry.describe = AsyncMock(
        return_value=GenResult(text="A red rectangle.", tokens_in=12, tokens_out=5, latency_ms=1)
    )
    services.registry.generate_routed.return_value = GenResult(
        text="The rectangle is red.", tokens_in=20, tokens_out=6, latency_ms=1
    )
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buffer, format="PNG")
    response = session.post(
        "/v1/infer",
        headers=headers,
        data={"text": "What color is the rectangle?"},
        files={"image": ("shape.png", buffer.getvalue(), "image/png")},
    )
    assert response.status_code == 200
    assert response.json()["answer"] == "The rectangle is red."
    saved = services.traces.complete.call_args.args[0]
    assert saved["input"]["modalities"] == ["text", "image"]
    assert [node["type"] for node in saved["nodes"]] == ["vision_describe", "generate"]
    assert "vision_describe" in [n["type"] for n in saved["plan_versions"][0]["nodes"]]


def test_multipart_audio_inference_records_stt_node(client):
    session, services = client
    headers, _ = setup(services)
    services.tools.stt_provider = "groq"
    services.tools.stt_model = "stt-test-model"
    services.registry.models[("groq", "stt-test-model")] = {}
    services.registry.transcribe = AsyncMock(
        return_value=STTResult(text="Turn left.", duration_seconds=1, latency_ms=1)
    )
    services.registry.generate_routed.return_value = GenResult(
        text="Turn left.", tokens_in=10, tokens_out=3, latency_ms=1
    )
    sound = io.BytesIO()
    with wave.open(sound, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(16000)
        file.writeframes(b"\x00\x00" * 160)
    response = session.post(
        "/v1/infer",
        headers=headers,
        files={"audio": ("speech.wav", sound.getvalue(), "audio/wav")},
    )
    assert response.status_code == 200
    assert response.json()["answer"] == "Turn left."
    saved = services.traces.complete.call_args.args[0]
    assert saved["input"]["modalities"] == ["text", "audio"]
    assert saved["nodes"][0]["type"] == "stt"


def test_calculator_result_is_a_plan_node_and_generation_context(client):
    session, services = client
    headers, body = setup(services)
    body["tool"] = {"name": "calculator", "expression": "(12 + 3) / 5"}

    async def generate(provider, request, *args):
        assert request.messages[0]["role"] == "system"
        assert "3.0" not in request.messages[0]["content"]
        assert "3.0" in request.messages[1]["content"]
        assert "(12 + 3) / 5" in request.messages[1]["content"]
        return GenResult(text="3", tokens_in=12, tokens_out=2, latency_ms=1)

    services.registry.generate_routed.side_effect = generate
    response = session.post("/v1/infer", headers=headers, json=body)
    assert response.status_code == 200
    assert response.json()["answer"] == "3"
    saved = services.traces.complete.call_args.args[0]
    assert [node["type"] for node in saved["nodes"]] == ["tool_calc", "generate"]
    assert [node["type"] for node in saved["plan_versions"][0]["nodes"]] == [
        "tool_calc",
        "generate",
    ]


def test_symbolic_endpoint_runs_in_guarded_process(client):
    session, services = client
    headers, _ = setup(services)
    response = session.post(
        "/v1/tools/symbolic",
        headers=headers,
        json={"action": "solve", "expression": "x*x-4"},
    )
    assert response.status_code == 200
    assert response.json() == {"solutions": ["-2", "2"], "verified": True}


async def test_groq_audio_filename_and_gemini_inline_image_payload():
    async with httpx.AsyncClient() as client:
        groq = GroqProvider("groq", "https://example.org", SecretStr("test"), client)
        groq.json = AsyncMock(return_value=({"text": "spoken"}, {}))
        assert (await groq.transcribe("discovered-stt", b"audio", "audio/wav")).text == "spoken"
        assert groq.json.await_args.kwargs["files"]["file"][0] == "audio.wav"

        gemini = GeminiProvider("gemini", "https://example.org", SecretStr("test"), client)
        gemini.json = AsyncMock(
            return_value=(
                {"candidates": [{"content": {"parts": [{"text": "red"}]}}], "usageMetadata": {}},
                {},
            )
        )
        assert (
            await gemini.describe("discovered-vision", b"png", "image/png", "Color?", 32)
        ).text == "red"
        payload = gemini.json.await_args.kwargs["json"]
        assert payload["contents"][0]["parts"][1]["inlineData"] == {
            "mimeType": "image/png",
            "data": "cG5n",
        }


def test_multipart_vision_stream_finishes_with_persisted_answer(client):
    session, services = client
    headers, _ = setup(services)
    services.tools.vision_provider = "gemini"
    services.tools.vision_model = "vision-test-model"
    services.registry.models[("gemini", "vision-test-model")] = {}
    services.registry.describe = AsyncMock(
        return_value=GenResult(text="A red square.", tokens_in=10, tokens_out=4, latency_ms=1)
    )

    async def chunks(*args):
        yield Chunk(text="It is ")
        yield Chunk(text="red.", tokens_in=20, tokens_out=4, finish_reason="stop")

    services.registry.stream_routed = chunks
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buffer, format="PNG")
    response = session.post(
        "/v1/infer/stream",
        headers=headers,
        data={"text": "What color?"},
        files={"image": ("square.png", buffer.getvalue(), "image/png")},
    )
    assert response.status_code == 200
    assert "event: done" in response.text
    saved = services.traces.complete.call_args.args[0]
    assert saved["output"]["text"] == "It is red."
    assert saved["nodes"][0]["type"] == "vision_describe"
