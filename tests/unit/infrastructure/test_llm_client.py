import json

import httpx
import pytest
from openai import AsyncOpenAI

from services.ingest.src.infrastructure.services import llm_client


def completion(content):
    return {
        "id": "test-completion",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                     "finish_reason": "stop"}],
        "created": 0,
        "model": "test",
        "object": "chat.completion",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("title", "score", "adjectives"),
    [
        ("El ayuntamiento publica el presupuesto anual", 0.0, []),
        ("¡Vergonzoso y brutal desastre en el ayuntamiento!", 0.5, ["vergonzoso", "brutal"]),
    ],
)
async def test_default_model_sends_spanish_headline_and_preserves_valid_score(
    title, score, adjectives, monkeypatch
):
    captured = {}

    def respond(request):
        captured.update(json.loads(request.content))
        return httpx.Response(200, json=completion(json.dumps({
            "indice_sensacionalismo": score,
            "explicacion_breve": "Análisis de prueba",
            "hechos_count": 2,
            "adjetivos_subjetivos": adjectives,
        })))

    async with AsyncOpenAI(api_key="test-key", http_client=httpx.AsyncClient(
        transport=httpx.MockTransport(respond)
    )) as client:
        monkeypatch.setattr(llm_client, "AsyncOpenAI", lambda **kwargs: client)
        analyzer = llm_client.OpenAINewsAnalyzer(api_key="test-key")
        result = await analyzer.analyze_sensationalism(title, "Resumen de prueba.")

    assert captured["model"] == "gpt-6-luna"
    assert captured["reasoning_effort"] == "none"
    assert captured["response_format"] == {"type": "json_object"}
    assert title in captured["messages"][1]["content"]
    assert result == (score, "Análisis de prueba", {
        "hechos_count": 2, "adjetivos_subjetivos": adjectives
    })


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "content"), [
    (404, None),
    (200, None),
    (200, "not json"),
    (200, '{"explicacion_breve": "Missing score"}'),
    (200, '{"indice_sensacionalismo": 2, "explicacion_breve": "Outside range"}'),
])
async def test_failed_or_invalid_rating_has_no_numeric_score(status, content, caplog, monkeypatch):
    def respond(request):
        if status != 200:
            return httpx.Response(status, json={"error": {"message": "provider details"}})
        return httpx.Response(200, json=completion(content))

    async with AsyncOpenAI(api_key="test-key", http_client=httpx.AsyncClient(
        transport=httpx.MockTransport(respond)
    )) as client:
        monkeypatch.setattr(llm_client, "AsyncOpenAI", lambda **kwargs: client)
        analyzer = llm_client.OpenAINewsAnalyzer(api_key="test-key", model="gpt-4o-mini")
        score, explanation, metadata = await analyzer.analyze_sensationalism("Titular", "")

    assert score is None
    assert explanation == "Análisis de sensacionalismo no disponible."
    assert metadata == {}
    assert "provider details" not in caplog.text
