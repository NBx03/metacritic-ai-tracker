from pathlib import Path

from app.core.config import Settings, normalize_proxy_scheme


def test_normalize_proxy_scheme() -> None:
    assert normalize_proxy_scheme(None) is None
    assert normalize_proxy_scheme("   ") is None
    assert (
        normalize_proxy_scheme("socks5://user:pass@127.0.0.1:1080", remote_dns=True)
        == "socks5h://user:pass@127.0.0.1:1080"
    )
    assert (
        normalize_proxy_scheme("socks5h://user:pass@127.0.0.1:1080", remote_dns=False)
        == "socks5://user:pass@127.0.0.1:1080"
    )
    assert (
        normalize_proxy_scheme("127.0.0.1:1080", remote_dns=True)
        == "socks5h://127.0.0.1:1080"
    )
    assert (
        normalize_proxy_scheme("http://127.0.0.1:8080", remote_dns=True)
        == "http://127.0.0.1:8080"
    )


def test_settings_proxy_fallback_and_overrides() -> None:
    cfg = Settings(
        _env_file=None,
        PROXY_URL="socks5://user:pass@proxy.local:1080",
        METACRITIC_PROXY=None,
        YOUTUBE_PROXY="socks5://ytuser:ytpass@yt.local:1081",
        OPENROUTER_PROXY="",
    )

    assert cfg.get_metacritic_proxy() == "socks5h://user:pass@proxy.local:1080"
    assert cfg.get_youtube_proxy() == "socks5h://ytuser:ytpass@yt.local:1081"
    assert cfg.get_openrouter_proxy() == "socks5://user:pass@proxy.local:1080"
    assert cfg.OPENROUTER_BASE_URL == "https://openrouter.ai/api/v1"
    assert cfg.BATCH_SIZE == 20
    assert cfg.CRAWLER_WORKERS == 2
    assert cfg.CRAWL_MAX_BROWSE_PAGES == 10
    assert cfg.CRAWL_STALE_RUN_MINUTES == 25
    assert cfg.MANUAL_COOLDOWN_SECONDS == 90
    assert cfg.SCHEDULER_ENABLED is True
    assert cfg.CORS_ORIGINS == ["http://localhost:5173"]


def test_fixtures_directory_accessible() -> None:
    fixtures_dir = Path(__file__).parent / "fixtures"
    assert fixtures_dir.is_dir()
    assert any(fixtures_dir.iterdir())
