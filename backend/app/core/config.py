from functools import lru_cache
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_proxy_scheme(proxy_url: str | None, *, remote_dns: bool = False) -> str | None:
    """Normalize SOCKS5 proxy scheme for httpx (socks5://) or curl_cffi/yt-dlp (socks5h://)."""
    if not proxy_url:
        return None

    cleaned = proxy_url.strip()
    if not cleaned:
        return None

    target_scheme = "socks5h" if remote_dns else "socks5"
    if "://" not in cleaned:
        return f"{target_scheme}://{cleaned}"

    parts = urlsplit(cleaned)
    scheme = parts.scheme.lower()
    if scheme in {"socks5", "socks5h"}:
        return urlunsplit((target_scheme, parts.netloc, parts.path, parts.query, parts.fragment))

    return cleaned


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    # Database
    DATABASE_URL: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5433/metacritic_tracker"
    )

    # LLM & Embeddings
    DEEPSEEK_API_KEY: str | None = Field(default=None, repr=False)
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    DEEPSEEK_MODEL: str = "deepseek-chat"
    OPENROUTER_API_KEY: str | None = Field(default=None, repr=False)
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    OPENROUTER_FALLBACK_MODEL: str = "deepseek/deepseek-chat"
    OPENROUTER_EMBEDDING_MODEL: str = "openai/text-embedding-3-small"

    # Proxies
    PROXY_URL: str | None = Field(default=None, repr=False)
    METACRITIC_PROXY: str | None = Field(default=None, repr=False)
    YOUTUBE_PROXY: str | None = Field(default=None, repr=False)
    OPENROUTER_PROXY: str | None = Field(default=None, repr=False)

    # YouTube
    YOUTUBE_API_KEY: str | None = Field(default=None, repr=False)
    YOUTUBE_COOKIES_FILE: str | None = None

    # Crawler & batching
    BATCH_SIZE: int = 20
    CRAWLER_WORKERS: int = 2
    CRAWL_MAX_BROWSE_PAGES: int = 10
    CRAWL_STALE_RUN_MINUTES: int = 25
    REQUEST_PAUSE_SECONDS: float = 1.1
    REQUEST_JITTER_SECONDS: float = 0.2
    RATE_LIMIT_COOLDOWN_SECONDS: int = 300
    MANUAL_COOLDOWN_SECONDS: int = 90

    # Scheduler & API
    SCHEDULER_ENABLED: bool = True
    SCHEDULER_INTERVAL_MINUTES: int = 60
    CORS_ORIGINS: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    COVERS_CACHE_DIR: str = "covers_cache"

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: Any) -> list[str]:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        return ["http://localhost:5173"]

    def get_proxy_url(
        self,
        service: Literal["metacritic", "youtube", "openrouter"],
        *,
        remote_dns: bool | None = None,
    ) -> str | None:
        """Resolve service proxy with fallback to PROXY_URL and normalize SOCKS5 scheme."""
        overrides = {
            "metacritic": self.METACRITIC_PROXY,
            "youtube": self.YOUTUBE_PROXY,
            "openrouter": self.OPENROUTER_PROXY,
        }
        raw = overrides[service] or self.PROXY_URL
        if remote_dns is None:
            remote_dns = service in {"metacritic", "youtube"}
        return normalize_proxy_scheme(raw, remote_dns=remote_dns)

    def get_metacritic_proxy(self, *, remote_dns: bool = True) -> str | None:
        return self.get_proxy_url("metacritic", remote_dns=remote_dns)

    def get_youtube_proxy(self, *, remote_dns: bool = True) -> str | None:
        return self.get_proxy_url("youtube", remote_dns=remote_dns)

    def get_openrouter_proxy(self, *, remote_dns: bool = False) -> str | None:
        return self.get_proxy_url("openrouter", remote_dns=remote_dns)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
