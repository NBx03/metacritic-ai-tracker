from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
from collections.abc import Sequence
from typing import Any, Literal

import httpx
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    RateLimitError,
)
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from app.core.config import settings

logger = logging.getLogger(__name__)

DEFAULT_MAX_INPUT_CHARS = 15_000
DEFAULT_MAX_EMBEDDING_CHARS = 8_000

_SYSTEM_PROMPT = (
    "You are an analytical video game reviewer assistant. "
    "Analyze ONLY the provided source text and respond strictly in Russian as valid json. "
    "Do not invent facts that are not supported by the source text. "
    "Return a json object with exact keys: "
    '"likes" (array of 3 to 5 concise bullet strings in Russian), '
    '"dislikes" (array of 3 to 5 concise bullet strings in Russian), '
    '"summary" (short 2-3 sentence overall conclusion in Russian).'
)

_KIND_INSTRUCTIONS: dict[str, str] = {
    "critic_reviews": "professional critic reviews",
    "user_reviews": "player user reviews",
    "youtube_transcript": "a YouTube let's play transcript",
}


class LLMServiceError(RuntimeError):
    """Raised when both primary and fallback LLM providers fail."""


class ReviewSummaryPayload(BaseModel):
    likes: list[str] = Field(default_factory=list, max_length=5)
    dislikes: list[str] = Field(default_factory=list, max_length=5)
    summary: str = Field(min_length=1)

    @field_validator("likes", "dislikes", mode="before")
    @classmethod
    def _clean_bullets(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            raise ValueError("Expected a list of strings")
        cleaned = [
            " ".join(str(item).split())
            for item in value
            if item is not None and not isinstance(item, (dict, list)) and str(item).strip()
        ]
        return cleaned[:5]

    @field_validator("summary", mode="before")
    @classmethod
    def _clean_summary(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("Expected summary string")
        return " ".join(value.split())

    @model_validator(mode="after")
    def _require_any_bullet(self) -> ReviewSummaryPayload:
        if not self.likes and not self.dislikes:
            raise ValueError("At least one like or dislike bullet is required")
        return self


class SummaryResult(BaseModel):
    status: Literal["ok", "insufficient_data"]
    likes: list[str] = Field(default_factory=list)
    dislikes: list[str] = Field(default_factory=list)
    summary: str = ""
    provider: Literal["deepseek", "openrouter"] | None = None
    model: str | None = None
    input_hash: str


def _extract_text_item(item: Any) -> str:
    if isinstance(item, str):
        return item
    quote = getattr(item, "quote", None)
    if isinstance(quote, str):
        return quote
    return ""


def normalize_text_items(items: Sequence[Any]) -> list[str]:
    """Normalize review quotes or text chunks, dropping empty entries."""
    normalized: list[str] = []
    for item in items:
        raw = _extract_text_item(item)
        cleaned = " ".join(raw.split())
        if cleaned:
            normalized.append(cleaned)
    return normalized


def compute_input_hash(kind: str, items_or_text: str | Sequence[Any]) -> str:
    """Compute deterministic SHA-256 hex digest over normalized input for caching."""
    if isinstance(items_or_text, str):
        normalized_body = " ".join(items_or_text.split())
    else:
        normalized_body = "\n".join(normalize_text_items(items_or_text))
    payload = f"{kind}\n{normalized_body}".encode()
    return hashlib.sha256(payload).hexdigest()


def truncate_text_items(
    items: Sequence[str],
    *,
    max_chars: int = DEFAULT_MAX_INPUT_CHARS,
    separator: str = "\n---\n",
) -> str:
    """Join normalized items up to max_chars without exceeding the budget."""
    if max_chars <= 0:
        return ""
    parts: list[str] = []
    current_len = 0
    for item in items:
        addition = item if not parts else f"{separator}{item}"
        if current_len + len(addition) <= max_chars:
            parts.append(addition)
            current_len += len(addition)
            continue
        remaining = max_chars - current_len - (len(separator) if parts else 0)
        if remaining > 40:
            prefix = separator if parts else ""
            parts.append(f"{prefix}{item[:remaining].rstrip()}")
        break
    return "".join(parts)


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _is_retryable_api_error(exc: Exception) -> bool:
    if isinstance(exc, (RateLimitError, APITimeoutError, APIConnectionError)):
        return True
    if isinstance(exc, APIStatusError):
        return exc.status_code == 429 or exc.status_code >= 500
    return False


class LLMService:
    """Async LLM summarization (DeepSeek primary, OpenRouter fallback) & embeddings service."""

    def __init__(
        self,
        *,
        deepseek_api_key: str | None = None,
        deepseek_base_url: str | None = None,
        deepseek_model: str | None = None,
        openrouter_api_key: str | None = None,
        openrouter_base_url: str | None = None,
        openrouter_fallback_model: str | None = None,
        openrouter_embedding_model: str | None = None,
        openrouter_proxy_url: str | None = None,
        timeout_seconds: float = 45.0,
        max_retries: int = 2,
        backoff_base_seconds: float = 1.5,
        max_input_chars: int = DEFAULT_MAX_INPUT_CHARS,
    ) -> None:
        self._deepseek_api_key = (
            deepseek_api_key if deepseek_api_key is not None else settings.DEEPSEEK_API_KEY
        )
        self._deepseek_base_url = deepseek_base_url or settings.DEEPSEEK_BASE_URL
        self._deepseek_model = deepseek_model or settings.DEEPSEEK_MODEL

        self._openrouter_api_key = (
            openrouter_api_key if openrouter_api_key is not None else settings.OPENROUTER_API_KEY
        )
        self._openrouter_base_url = openrouter_base_url or settings.OPENROUTER_BASE_URL
        self._openrouter_fallback_model = (
            openrouter_fallback_model or settings.OPENROUTER_FALLBACK_MODEL
        )
        self._openrouter_embedding_model = (
            openrouter_embedding_model or settings.OPENROUTER_EMBEDDING_MODEL
        )
        self._openrouter_proxy_url = (
            openrouter_proxy_url
            if openrouter_proxy_url is not None
            else settings.get_openrouter_proxy(remote_dns=False)
        )

        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._backoff_base = backoff_base_seconds
        self._max_input_chars = max_input_chars

        self._deepseek_http: httpx.AsyncClient | None = None
        self._deepseek_client: AsyncOpenAI | None = None
        self._openrouter_http: httpx.AsyncClient | None = None
        self._openrouter_client: AsyncOpenAI | None = None

    async def __aenter__(self) -> LLMService:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    def _get_deepseek_client(self) -> AsyncOpenAI | None:
        if not self._deepseek_api_key:
            return None
        if self._deepseek_client is None:
            self._deepseek_http = httpx.AsyncClient(timeout=self._timeout)
            self._deepseek_client = AsyncOpenAI(
                api_key=self._deepseek_api_key,
                base_url=self._deepseek_base_url,
                http_client=self._deepseek_http,
                max_retries=0,
            )
        return self._deepseek_client

    def _get_openrouter_client(self) -> AsyncOpenAI | None:
        if not self._openrouter_api_key:
            return None
        if self._openrouter_client is None:
            self._openrouter_http = httpx.AsyncClient(
                proxy=self._openrouter_proxy_url,
                timeout=self._timeout,
            )
            self._openrouter_client = AsyncOpenAI(
                api_key=self._openrouter_api_key,
                base_url=self._openrouter_base_url,
                http_client=self._openrouter_http,
                max_retries=0,
            )
        return self._openrouter_client

    async def close(self) -> None:
        if self._deepseek_client is not None:
            await self._deepseek_client.close()
            self._deepseek_client = None
        if self._deepseek_http is not None:
            await self._deepseek_http.aclose()
            self._deepseek_http = None
        if self._openrouter_client is not None:
            await self._openrouter_client.close()
            self._openrouter_client = None
        if self._openrouter_http is not None:
            await self._openrouter_http.aclose()
            self._openrouter_http = None

    async def _call_provider_json(
        self,
        *,
        provider: Literal["deepseek", "openrouter"],
        client: AsyncOpenAI,
        model: str,
        user_prompt: str,
    ) -> ReviewSummaryPayload:
        last_error: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = await client.chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.2,
                    max_tokens=1024,
                )
                content = response.choices[0].message.content or ""
                parsed = json.loads(_strip_json_fences(content))
                return ReviewSummaryPayload.model_validate(parsed)
            except (json.JSONDecodeError, ValidationError, IndexError, AttributeError) as exc:
                last_error = exc
                logger.warning(
                    "Invalid JSON from %s (%s) on attempt %d: %s",
                    provider,
                    model,
                    attempt + 1,
                    exc,
                )
            except Exception as exc:
                last_error = exc
                if not _is_retryable_api_error(exc):
                    raise
                logger.warning(
                    "Retryable error from %s (%s) on attempt %d: %s",
                    provider,
                    model,
                    attempt + 1,
                    exc,
                )

            if attempt < self._max_retries:
                delay = self._backoff_base * (2**attempt) + random.uniform(0.1, 0.4)
                await asyncio.sleep(delay)

        raise LLMServiceError(f"{provider} failed after retries: {last_error}")

    async def _summarize(
        self,
        *,
        kind: str,
        game_title: str,
        items: Sequence[Any],
    ) -> SummaryResult:
        normalized = normalize_text_items(items)
        input_hash = compute_input_hash(kind, normalized)
        if not normalized:
            return SummaryResult(status="insufficient_data", input_hash=input_hash)

        truncated = truncate_text_items(normalized, max_chars=self._max_input_chars)
        kind_desc = _KIND_INSTRUCTIONS[kind]
        user_prompt = (
            f"Game: {game_title}\n"
            f"Source: {kind_desc}\n"
            "Analyze the text below and return a json object in Russian with keys "
            '"likes", "dislikes", and "summary".\n\n'
            f"SOURCE TEXT:\n{truncated}"
        )

        providers: list[tuple[Literal["deepseek", "openrouter"], AsyncOpenAI | None, str]] = [
            ("deepseek", self._get_deepseek_client(), self._deepseek_model),
            ("openrouter", self._get_openrouter_client(), self._openrouter_fallback_model),
        ]

        errors: list[str] = []
        for provider_name, client, model in providers:
            if client is None:
                continue
            try:
                payload = await self._call_provider_json(
                    provider=provider_name,
                    client=client,
                    model=model,
                    user_prompt=user_prompt,
                )
                return SummaryResult(
                    status="ok",
                    likes=payload.likes,
                    dislikes=payload.dislikes,
                    summary=payload.summary,
                    provider=provider_name,
                    model=model,
                    input_hash=input_hash,
                )
            except Exception as exc:
                logger.warning("Provider %s failed for %s: %s", provider_name, game_title, exc)
                errors.append(f"{provider_name}: {exc}")

        if not errors:
            raise LLMServiceError(
                "No LLM API keys configured (DEEPSEEK_API_KEY / OPENROUTER_API_KEY)"
            )
        raise LLMServiceError("; ".join(errors))

    async def summarize_critic_reviews(
        self, game_title: str, reviews: Sequence[Any]
    ) -> SummaryResult:
        return await self._summarize(kind="critic_reviews", game_title=game_title, items=reviews)

    async def summarize_user_reviews(
        self, game_title: str, reviews: Sequence[Any]
    ) -> SummaryResult:
        return await self._summarize(kind="user_reviews", game_title=game_title, items=reviews)

    async def summarize_youtube_transcript(
        self, game_title: str, transcript_text: str | None
    ) -> SummaryResult:
        items = [transcript_text] if transcript_text and transcript_text.strip() else []
        return await self._summarize(kind="youtube_transcript", game_title=game_title, items=items)

    async def create_embedding(self, text: str) -> list[float] | None:
        """Generate 1536-dim embedding via OpenRouter; return None on any failure."""
        cleaned = " ".join(text.split())
        if not cleaned:
            return None

        client = self._get_openrouter_client()
        if client is None:
            logger.warning("OPENROUTER_API_KEY is not configured; skipping embedding")
            return None

        truncated = cleaned[:DEFAULT_MAX_EMBEDDING_CHARS]
        for attempt in range(self._max_retries + 1):
            try:
                response = await client.embeddings.create(
                    model=self._openrouter_embedding_model,
                    input=truncated,
                )
                embedding = response.data[0].embedding
                return list(embedding)
            except Exception as exc:
                if attempt < self._max_retries and _is_retryable_api_error(exc):
                    delay = self._backoff_base * (2**attempt) + random.uniform(0.1, 0.4)
                    await asyncio.sleep(delay)
                    continue
                logger.warning("Embedding request failed: %s", exc)
                return None

        return None
