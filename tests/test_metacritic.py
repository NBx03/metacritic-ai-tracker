import asyncio
import json
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from app.services.metacritic import (
    MetacriticClient,
    parse_finder_page,
    parse_game_detail,
    parse_reviews_page,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def test_parse_finder_new_releases_fixture() -> None:
    payload = _load_fixture("metacritic_backend_finder_new_releases.json")
    page = parse_finder_page(payload, page=1, page_size=20, offset=0)

    assert len(page.items) == 20
    assert page.total_results == 18749
    assert page.has_next is True

    first = page.items[0]
    assert first.slug
    assert first.title
    assert first.metascore is not None and first.metascore > 0
    if first.cover_url:
        assert first.cover_url.startswith("https://")


def test_parse_game_detail_gta6_fixture() -> None:
    game_payload = _load_fixture("metacritic_backend_game_gta6.json")
    detail = parse_game_detail(game_payload)

    assert detail.slug == "grand-theft-auto-vi"
    assert detail.title == "Grand Theft Auto VI"
    assert detail.cover_url == "https://www.metacritic.com/a/img/catalog/provider/7/2/7-1781823122.jpg"
    assert detail.developer == "Rockstar Games"
    assert detail.release_date == date(2026, 11, 19)
    assert detail.video_url == "https://cdn.jwplayer.com/players/5cUu4N6u.html"
    assert "Open-World Action" in detail.genres
    assert detail.max_metascore == 99
    assert detail.max_userscore is None
    assert len(detail.platforms) == 2
    assert {p.platform_slug for p in detail.platforms} == {"playstation-5", "xbox-series-x"}


def test_parse_game_detail_with_user_stats_fixture() -> None:
    game_payload = _load_fixture("metacritic_backend_game_gta6.json")
    user_stats_payload = _load_fixture("metacritic_backend_user_stats_elden_ring.json")
    detail = parse_game_detail(game_payload, user_stats_payload)

    assert detail.max_userscore == Decimal("8.5")
    assert detail.user_reviews_count == 26891
    ps5 = next(p for p in detail.platforms if p.platform_slug == "playstation-5")
    xbox = next(p for p in detail.platforms if p.platform_slug == "xbox-series-x")
    assert ps5.userscore == Decimal("8.5")
    assert xbox.userscore is None


def test_parse_game_detail_handles_tbd_and_missing_fields() -> None:
    payload = {
        "data": {
            "item": {
                "slug": "unreleased-indie",
                "title": "Unreleased Indie",
                "releaseDate": "tbd",
                "description": "   ",
                "images": [],
                "video": None,
                "production": None,
                "genres": [],
                "platforms": [
                    {
                        "name": "PC",
                        "slug": "pc",
                        "isLeadPlatform": True,
                        "criticScoreSummary": {"score": "tbd", "reviewCount": 0},
                    }
                ],
            }
        }
    }
    user_stats = {"data": {"item": {"score": 0, "reviewCount": 0, "url": ""}}}
    detail = parse_game_detail(payload, user_stats)

    assert detail.release_date is None
    assert detail.description is None
    assert detail.cover_url is None
    assert detail.video_url is None
    assert detail.developer is None
    assert detail.genres == []
    assert detail.max_metascore is None
    assert detail.max_userscore is None
    assert len(detail.platforms) == 1
    assert detail.platforms[0].metascore is None
    assert detail.platforms[0].userscore is None


def test_parse_critic_and_user_reviews_fixtures() -> None:
    critic_payload = _load_fixture("metacritic_backend_critic_reviews_rayman.json")
    critic_reviews, critic_raw, critic_total = parse_reviews_page(critic_payload)
    assert critic_raw == 10
    assert critic_total == 56
    assert len(critic_reviews) == 10
    assert all(r.quote for r in critic_reviews)

    user_payload = _load_fixture("metacritic_backend_user_reviews_gta6.json")
    user_reviews, user_raw, _ = parse_reviews_page(user_payload)
    assert user_raw == 20
    assert len(user_reviews) == 20
    assert all(r.quote for r in user_reviews)


def test_parse_reviews_filters_empty_quotes() -> None:
    payload = {
        "data": {
            "totalResults": 3,
            "items": [
                {"quote": "", "score": 80},
                {"quote": "   \n  ", "score": 90},
                {"quote": "Great game!", "score": 85, "author": "Tester"},
            ],
        }
    }
    reviews, raw_count, total = parse_reviews_page(payload)
    assert raw_count == 3
    assert total == 3
    assert len(reviews) == 1
    assert reviews[0].quote == "Great game!"
    assert reviews[0].author == "Tester"


async def test_client_retries_on_429_and_throttles() -> None:
    calls: list[float] = []

    class FakeSession:
        def __init__(self) -> None:
            self.attempts = 0

        async def get(self, url: str, params: dict | None = None) -> SimpleNamespace:
            calls.append(time.monotonic())
            self.attempts += 1
            if self.attempts == 1:
                return SimpleNamespace(status_code=429, headers={"retry-after": "0"})
            return SimpleNamespace(
                status_code=200,
                headers={},
                json=lambda: {"data": {"totalResults": 0, "items": []}},
            )

        async def close(self) -> None:
            return None

    client = MetacriticClient(
        proxy_url="",
        min_pause_seconds=0.05,
        max_pause_seconds=0.05,
        backoff_base_seconds=0.01,
    )
    client._session = FakeSession()  # type: ignore[assignment]

    res1, res2 = await asyncio.gather(
        client.fetch_new_releases(limit=5),
        client.fetch_browse_new(page=1, page_size=5),
    )
    assert res1.items == []
    assert res2.items == []
    assert len(calls) == 3
    assert calls[1] - calls[0] >= 0.04
    assert calls[2] - calls[1] >= 0.04
    await client.close()
