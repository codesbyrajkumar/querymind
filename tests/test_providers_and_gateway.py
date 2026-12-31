import json

import httpx
import pytest
from pydantic import BaseModel

from backend.app.providers.base import ProviderConfigError, ProviderError
from backend.app.providers.gateway import AIGateway, extract_json_object
from backend.app.providers.gemini import GeminiProvider
from backend.app.providers.groq import GroqProvider


class DemoOutput(BaseModel):
    sql_query: str
    explanation: str


def test_extract_json_handles_fences() -> None:
    fenced = '```json\n{"sql_query": "SELECT 1", "explanation": "ok"}\n```'
    parsed = extract_json_object(fenced)
    assert parsed["sql_query"] == "SELECT 1"


def test_gemini_provider_skips_thought_parts() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "secret-gemini-key"
        body = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"thought": True, "text": "thinking..."},
                            {
                                "text": json.dumps(
                                    {"sql_query": "SELECT region FROM orders", "explanation": "ok"}
                                )
                            },
                        ]
                    }
                }
            ],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 20},
        }
        return httpx.Response(200, json=body)

    provider = GeminiProvider(
        api_key="secret-gemini-key",
        model="test-gemini-model",
        transport=httpx.MockTransport(handler),
    )
    gateway = AIGateway({"gemini": provider}, primary_provider="gemini")
    output, resp = gateway.generate_structured("sys", "usr", DemoOutput)
    assert output.sql_query == "SELECT region FROM orders"
    assert resp.provider == "gemini"
    assert resp.prompt_tokens == 10


def test_gateway_falls_back_from_gemini_to_groq() -> None:
    def gemini_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="rate limited")

    def groq_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer secret-groq-key"
        body = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {"sql_query": "SELECT COUNT(*) FROM orders", "explanation": "count"}
                        )
                    }
                }
            ]
        }
        return httpx.Response(200, json=body)

    gemini = GeminiProvider(
        api_key="secret-gemini-key",
        model="test-gemini-model",
        max_retries=0,
        transport=httpx.MockTransport(gemini_handler),
    )
    groq = GroqProvider(
        api_key="secret-groq-key",
        model="test-groq-model",
        max_retries=0,
        transport=httpx.MockTransport(groq_handler),
    )
    gateway = AIGateway({"gemini": gemini, "groq": groq}, primary_provider="gemini")
    output, resp = gateway.generate_structured("sys", "usr", DemoOutput)
    assert resp.provider == "groq"
    assert output.sql_query == "SELECT COUNT(*) FROM orders"
    status = gateway.get_status()
    assert status["total_fallbacks"] == 1
    assert "secret-gemini-key" not in json.dumps(status)
    assert "secret-groq-key" not in json.dumps(status)


def test_gemini_retries_transient_429_then_succeeds() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(429, text="busy")
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": '{"sql_query": "SELECT 1", "explanation": "retried"}'}
                            ]
                        }
                    }
                ]
            },
        )

    gemini = GeminiProvider(
        api_key="secret-gemini-key",
        model="test-gemini-model",
        max_retries=1,
        transport=httpx.MockTransport(handler),
    )
    resp = gemini.generate_json("sys", "usr")
    assert calls["count"] == 2
    assert "retried" in resp.raw_text


def test_manual_mode_and_missing_model_fail_cleanly() -> None:
    unconfigured = GeminiProvider(api_key="secret-gemini-key", model="")
    gateway = AIGateway({"gemini": unconfigured}, primary_provider="gemini")
    with pytest.raises(ProviderConfigError):
        gateway.generate_structured("sys", "usr", DemoOutput)

    gateway.set_primary_provider("manual")
    with pytest.raises(ProviderConfigError):
        gateway.generate_structured("sys", "usr", DemoOutput)


def test_error_sanitizes_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="Invalid key SUPER_SECRET_API_KEY_123")

    gemini = GeminiProvider(
        api_key="SUPER_SECRET_API_KEY_123",
        model="test-gemini-model",
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ProviderError) as exc_info:
        gemini.generate_json("sys", "usr")
    assert "SUPER_SECRET_API_KEY_123" not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)