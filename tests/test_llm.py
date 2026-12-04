import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from openai import APIConnectionError, APIStatusError, APITimeoutError, InternalServerError

from app.services.llm import (
    LLMService,
    LLMServiceError,
    ReviewSummaryPayload,
    compute_input_hash,
    truncate_text_items,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def _fake_chat_response(content: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


def _fake_embedding_response(vector: list[float]) -> SimpleNamespace:
    return SimpleNamespace(data=[SimpleNamespace(embedding=vector)])


def test_input_hash_stability_and_truncation() -> None:
    h1 = compute_input_hash("critic_reviews", ["  Great   combat! ", "Amazing world."])
    h2 = compute_input_hash("critic_reviews", ["Great combat!", "Amazing   world.", "   "])
    h3 = compute_input_hash("user_reviews", ["Great combat!", "Amazing world."])

    assert len(h1) == 64
    assert h1 == h2
    assert h1 != h3

    long_items = ["Review text " * 200 for _ in range(20)]
    truncated = truncate_text_items(long_items, max_chars=15_000)
    assert len(truncated) <= 15_000
    assert len(truncated) > 10_000


async def test_skip_llm_on_empty_input() -> None:
    service = LLMService(
        deepseek_api_key="ds-key",
        openrouter_api_key="or-key",
        openrouter_proxy_url=None,
    )

    called = False

    def fail_if_called():
        nonlocal called
        called = True
        raise AssertionError("LLM client should not be called on empty input")

    service._get_deepseek_client = fail_if_called  # type: ignore[method-assign]
    service._get_openrouter_client = fail_if_called  # type: ignore[method-assign]

    res_critic = await service.summarize_critic_reviews("Rayman", ["", "   "])
    res_user = await service.summarize_user_reviews("Rayman", [])
    res_yt = await service.summarize_youtube_transcript("Rayman", "   ")

    assert called is False
    assert res_critic.status == "insufficient_data"
    assert res_user.status == "insufficient_data"
    assert res_yt.status == "insufficient_data"
    await service.close()


async def test_summarize_valid_json_and_retry_on_broken_json() -> None:
    reviews_fixture = _load_fixture("metacritic_backend_critic_reviews_rayman.json")
    quotes = [
        item["quote"]
        for item in reviews_fixture["data"]["items"][:5]
        if item.get("quote")
    ]

    valid_payload = json.dumps(
        {
            "likes": ["Отличный платформинг", "Красивая графика", "Веселый кооператив"],
            "dislikes": ["Мало нового контента", "Местами высокая сложность"],
            "summary": "Отличное переиздание классического платформера с сильным кооперативом.",
        },
        ensure_ascii=False,
    )
    responses = iter(
        [
            _fake_chat_response("{broken json"),
            _fake_chat_response(f"```json\n{valid_payload}\n```"),
        ]
    )

    class FakeCompletions:
        async def create(self, **kwargs):
            assert "json" in kwargs["messages"][0]["content"].lower()
            assert kwargs["response_format"] == {"type": "json_object"}
            return next(responses)

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions()),
        close=lambda: None,
    )

    service = LLMService(
        deepseek_api_key="ds-key",
        openrouter_api_key="",
        openrouter_proxy_url=None,
        backoff_base_seconds=0.0,
        max_retries=2,
    )
    service._deepseek_client = fake_client  # type: ignore[assignment]

    result = await service.summarize_critic_reviews("Rayman Legends Retold", quotes)
    assert result.status == "ok"
    assert result.provider == "deepseek"
    assert result.model == "deepseek-chat"
    assert len(result.likes) == 3
    assert len(result.dislikes) == 2
    assert "переиздание" in result.summary


async def test_fallback_to_openrouter_on_deepseek_failure() -> None:
    valid_payload = json.dumps(
        {
            "likes": ["Сильная атмосфера", "Удобное управление", "Хороший звук"],
            "dislikes": ["Просадки FPS", "Редкие баги"],
            "summary": "Игроки хвалят атмосферу, но отмечают технические шероховатости.",
        },
        ensure_ascii=False,
    )

    class FailingCompletions:
        async def create(self, **kwargs):
            req = httpx.Request("POST", "https://api.deepseek.com/chat/completions")
            resp = httpx.Response(503, request=req)
            raise InternalServerError("Service Unavailable", response=resp, body=None)

    class WorkingCompletions:
        async def create(self, **kwargs):
            return _fake_chat_response(valid_payload)

    async def noop_close() -> None:
        return None

    service = LLMService(
        deepseek_api_key="ds-key",
        openrouter_api_key="or-key",
        openrouter_proxy_url=None,
        backoff_base_seconds=0.0,
        max_retries=1,
    )
    service._deepseek_client = SimpleNamespace(  # type: ignore[assignment]
        chat=SimpleNamespace(completions=FailingCompletions()),
        close=noop_close,
    )
    service._openrouter_client = SimpleNamespace(  # type: ignore[assignment]
        chat=SimpleNamespace(completions=WorkingCompletions()),
        close=noop_close,
    )

    result = await service.summarize_user_reviews("GTA VI", ["Amazing game, minor bugs."])
    assert result.status == "ok"
    assert result.provider == "openrouter"
    assert result.model == service._openrouter_fallback_model
    assert len(result.likes) == 3
    await service.close()


async def test_create_embedding_success_and_failure_returns_none() -> None:
    async def noop_close() -> None:
        return None

    class WorkingEmbeddings:
        async def create(self, **kwargs):
            return _fake_embedding_response([0.1, 0.2, 0.3])

    class FailingEmbeddings:
        async def create(self, **kwargs):
            req = httpx.Request("POST", "https://openrouter.ai/api/v1/embeddings")
            raise APIConnectionError(request=req)

    service = LLMService(
        deepseek_api_key="",
        openrouter_api_key="or-key",
        openrouter_proxy_url=None,
        backoff_base_seconds=0.0,
        max_retries=0,
    )
    service._openrouter_client = SimpleNamespace(  # type: ignore[assignment]
        embeddings=WorkingEmbeddings(),
        close=noop_close,
    )
    vec = await service.create_embedding("Elden Ring action RPG")
    assert vec == [0.1, 0.2, 0.3]

    service._openrouter_client = SimpleNamespace(  # type: ignore[assignment]
        embeddings=FailingEmbeddings(),
        close=noop_close,
    )
    vec_failed = await service.create_embedding("Elden Ring action RPG")
    assert vec_failed is None
    await service.close()


async def test_truncated_json_and_deepseek_timeout_or_402_fallbacks_to_openrouter() -> None:
    valid_payload = json.dumps(
        {
            "likes": ["Отличная графика", None, "  "],
            "dislikes": [],
            "summary": "Игру хвалят за визуал.",
        },
        ensure_ascii=False,
    )

    class TruncatedCompletions:
        def __init__(self) -> None:
            self.calls = 0

        async def create(self, **kwargs):
            self.calls += 1
            return _fake_chat_response('{"likes": ["Good"], "dislikes": [')

    class TimeoutCompletions:
        async def create(self, **kwargs):
            req = httpx.Request("POST", "https://api.deepseek.com/chat/completions")
            raise APITimeoutError(request=req)

    class PaymentRequiredCompletions:
        async def create(self, **kwargs):
            req = httpx.Request("POST", "https://api.deepseek.com/chat/completions")
            resp = httpx.Response(402, request=req)
            raise APIStatusError("Insufficient Balance", response=resp, body=None)

    class WorkingCompletions:
        async def create(self, **kwargs):
            return _fake_chat_response(valid_payload)

    async def noop_close() -> None:
        return None

    for ds_completions in (
        TruncatedCompletions(),
        TimeoutCompletions(),
        PaymentRequiredCompletions(),
    ):
        service = LLMService(
            deepseek_api_key="ds-key",
            openrouter_api_key="or-key",
            openrouter_proxy_url=None,
            backoff_base_seconds=0.0,
            max_retries=1,
        )
        service._deepseek_client = SimpleNamespace(  # type: ignore[assignment]
            chat=SimpleNamespace(completions=ds_completions),
            close=noop_close,
        )
        service._openrouter_client = SimpleNamespace(  # type: ignore[assignment]
            chat=SimpleNamespace(completions=WorkingCompletions()),
            close=noop_close,
        )

        result = await service.summarize_critic_reviews("Test Game", ["Looks stunning!"])
        assert result.status == "ok"
        assert result.provider == "openrouter"
        assert result.likes == ["Отличная графика"]
        assert result.dislikes == []
        await service.close()

    # Completely empty bullets must still fail validation
    with pytest.raises(ValueError):
        ReviewSummaryPayload.model_validate({"likes": [], "dislikes": [], "summary": "Empty"})

    # Both providers failing raises LLMServiceError
    service_fail = LLMService(
        deepseek_api_key="ds-key",
        openrouter_api_key="or-key",
        openrouter_proxy_url=None,
        backoff_base_seconds=0.0,
        max_retries=0,
    )
    service_fail._deepseek_client = SimpleNamespace(  # type: ignore[assignment]
        chat=SimpleNamespace(completions=TruncatedCompletions()),
        close=noop_close,
    )
    service_fail._openrouter_client = SimpleNamespace(  # type: ignore[assignment]
        chat=SimpleNamespace(completions=TruncatedCompletions()),
        close=noop_close,
    )
    with pytest.raises(LLMServiceError):
        await service_fail.summarize_critic_reviews("Test Game", ["Review"])
    await service_fail.close()
