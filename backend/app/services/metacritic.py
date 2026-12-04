from __future__ import annotations

import asyncio
import random
import time
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import parse_qs, quote, urljoin, urlsplit

from curl_cffi.requests import AsyncSession
from pydantic import BaseModel, Field

from app.core.config import settings

METACRITIC_WEB_BASE = "https://www.metacritic.com"
METACRITIC_BACKEND_BASE = "https://backend.metacritic.com"
METACRITIC_IMAGE_BASE = "https://www.metacritic.com/a/img/catalog"


class MetacriticClientError(RuntimeError):
    """Raised when Metacritic backend requests fail after retries."""


class FinderGameItem(BaseModel):
    slug: str
    title: str
    release_date: date | None = None
    cover_url: str | None = None
    metascore: int | None = None
    userscore: Decimal | None = None
    genres: list[str] = Field(default_factory=list)
    platforms: list[str] = Field(default_factory=list)


class FinderPage(BaseModel):
    items: list[FinderGameItem] = Field(default_factory=list)
    total_results: int = 0
    page: int = 1
    page_size: int = 20
    offset: int = 0
    has_next: bool = False


class MetacriticPlatformScore(BaseModel):
    platform_name: str
    platform_slug: str
    metascore: int | None = None
    userscore: Decimal | None = None
    is_lead_platform: bool = False
    related_game_id: int | None = None


class MetacriticGameDetail(BaseModel):
    slug: str
    title: str
    cover_url: str | None = None
    developer: str | None = None
    description: str | None = None
    release_date: date | None = None
    video_url: str | None = None
    genres: list[str] = Field(default_factory=list)
    platforms: list[MetacriticPlatformScore] = Field(default_factory=list)
    max_metascore: int | None = None
    max_userscore: Decimal | None = None
    critic_reviews_count: int = 0
    user_reviews_count: int = 0


class MetacriticReview(BaseModel):
    quote: str
    score: Decimal | None = None
    author: str | None = None
    publication_name: str | None = None
    platform_name: str | None = None
    review_date: date | None = None
    url: str | None = None


def _parse_date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or cleaned.lower() == "tbd":
        return None
    try:
        return date.fromisoformat(cleaned[:10])
    except ValueError:
        return None


def _parse_int_score(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, float):
        rounded = int(round(value))
        return rounded if rounded > 0 else None
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if not cleaned or cleaned == "tbd":
            return None
        try:
            parsed = int(float(cleaned))
            return parsed if parsed > 0 else None
        except ValueError:
            return None
    return None


def _safe_int(value: Any, default: int | None = None) -> int | None:
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _parse_decimal_score(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if not cleaned or cleaned == "tbd":
            return None
        value = cleaned
    try:
        dec = Decimal(str(value))
        if not dec.is_finite():
            return None
        dec = dec.quantize(Decimal("0.1"))
        return dec if dec >= Decimal("0.0") else None
    except (InvalidOperation, ValueError):
        return None


def _to_absolute_url(url: Any, base: str = METACRITIC_WEB_BASE) -> str | None:
    if not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    if cleaned.startswith(("http://", "https://")):
        return cleaned
    return urljoin(base, cleaned)


def _extract_cover_url(images: Any) -> str | None:
    if isinstance(images, dict):
        images = [images]
    if not isinstance(images, list):
        return None

    preferred_types = ("cardImage", "mainImage")
    for img_type in preferred_types:
        for img in images:
            if isinstance(img, dict) and img.get("typeName") == img_type:
                url = _build_image_url(img)
                if url:
                    return url

    for img in images:
        if isinstance(img, dict):
            url = _build_image_url(img)
            if url:
                return url
    return None


def _build_image_url(image: dict[str, Any]) -> str | None:
    bucket_path = image.get("bucketPath")
    if isinstance(bucket_path, str) and bucket_path.strip():
        path = bucket_path.strip()
        if not path.startswith("/"):
            path = f"/{path}"
        return f"{METACRITIC_IMAGE_BASE}{path}"
    return _to_absolute_url(image.get("imageUrl"))


def _extract_video_url(video: Any) -> str | None:
    if not isinstance(video, dict):
        return None
    for key in ("embedUrl", "manifestUrl", "url"):
        abs_url = _to_absolute_url(video.get(key))
        if abs_url:
            return abs_url
    return None


def _extract_developer(production: Any) -> str | None:
    if not isinstance(production, dict):
        return None
    companies = production.get("companies")
    if not isinstance(companies, list):
        return None

    developers: list[str] = []
    for company in companies:
        if not isinstance(company, dict):
            continue
        type_name = str(company.get("typeName") or "").strip().lower()
        type_id = company.get("typeId")
        if type_name == "developer" or type_id == 1:
            name = str(company.get("name") or "").strip()
            if name and name not in developers:
                developers.append(name)

    return ", ".join(developers) if developers else None


def _extract_genres(genres: Any) -> list[str]:
    if not isinstance(genres, list):
        return []
    result: list[str] = []
    for genre in genres:
        if isinstance(genre, dict):
            name = str(genre.get("name") or "").strip()
        elif isinstance(genre, str):
            name = genre.strip()
        else:
            name = ""
        if name and name not in result:
            result.append(name)
    return result


def parse_finder_page(
    payload: dict[str, Any],
    *,
    page: int = 1,
    page_size: int = 20,
    offset: int = 0,
) -> FinderPage:
    data = payload.get("data") or {}
    raw_items = data.get("items") or []
    total_results = max(0, _safe_int(data.get("totalResults"), default=0) or 0)

    items: list[FinderGameItem] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        slug = str(raw.get("slug") or "").strip()
        title = str(raw.get("title") or "").strip()
        if not slug or not title:
            continue

        critic_summary = raw.get("criticScoreSummary") or {}
        raw_platforms = raw.get("platforms") or []
        platform_names = [
            str(p.get("name") or "").strip()
            for p in raw_platforms
            if isinstance(p, dict) and str(p.get("name") or "").strip()
        ]

        items.append(
            FinderGameItem(
                slug=slug,
                title=title,
                release_date=_parse_date(raw.get("releaseDate")),
                cover_url=_extract_cover_url(raw.get("image")),
                metascore=_parse_int_score(critic_summary.get("score")),
                userscore=_parse_decimal_score(raw.get("userScore")),
                genres=_extract_genres(raw.get("genres")),
                platforms=platform_names,
            )
        )

    has_next = bool(raw_items) and (offset + len(raw_items) < total_results)
    return FinderPage(
        items=items,
        total_results=total_results,
        page=page,
        page_size=page_size,
        offset=offset,
        has_next=has_next,
    )


def parse_user_stats(
    payload: dict[str, Any] | None,
) -> tuple[Decimal | None, int, str | None, int | None]:
    """Return (userscore, review_count, platform_slug, related_game_id) from user stats JSON."""
    if not isinstance(payload, dict):
        return None, 0, None, None
    item = (payload.get("data") or {}).get("item")
    if not isinstance(item, dict):
        return None, 0, None, None

    review_count = max(0, _safe_int(item.get("reviewCount"), default=0) or 0)
    raw_score = item.get("score")
    parsed_score = _parse_decimal_score(raw_score) if review_count > 0 else None
    userscore = (
        parsed_score
        if parsed_score is not None and parsed_score <= Decimal("10.0")
        else None
    )

    platform_slug: str | None = None
    raw_url = item.get("url")
    if isinstance(raw_url, str) and raw_url:
        query = parse_qs(urlsplit(raw_url).query)
        platform_vals = query.get("platform")
        if platform_vals and platform_vals[0].strip():
            platform_slug = platform_vals[0].strip()

    related_game_id = _safe_int(item.get("id"))

    return userscore, review_count, platform_slug, related_game_id


def parse_game_detail(
    game_payload: dict[str, Any],
    user_stats_payload: dict[str, Any] | None = None,
) -> MetacriticGameDetail:
    item = (game_payload.get("data") or {}).get("item") or {}
    slug = str(item.get("slug") or "").strip()
    title = str(item.get("title") or "").strip()

    userscore, user_reviews_count, stats_platform_slug, stats_game_id = parse_user_stats(
        user_stats_payload
    )

    platforms: list[MetacriticPlatformScore] = []
    for raw_platform in item.get("platforms") or []:
        if not isinstance(raw_platform, dict):
            continue
        p_name = str(raw_platform.get("name") or "").strip()
        p_slug = str(raw_platform.get("slug") or "").strip()
        if not p_name or not p_slug:
            continue

        critic_summary = raw_platform.get("criticScoreSummary") or {}
        metascore = _parse_int_score(critic_summary.get("score"))
        is_lead = bool(raw_platform.get("isLeadPlatform"))
        related_id = _safe_int(raw_platform.get("relatedGameId"))

        p_userscore: Decimal | None = None
        if userscore is not None and (
            (stats_platform_slug and p_slug == stats_platform_slug)
            or (stats_game_id is not None and related_id == stats_game_id)
            or (not stats_platform_slug and stats_game_id is None and is_lead)
        ):
            p_userscore = userscore

        platforms.append(
            MetacriticPlatformScore(
                platform_name=p_name,
                platform_slug=p_slug,
                metascore=metascore,
                userscore=p_userscore,
                is_lead_platform=is_lead,
                related_game_id=related_id,
            )
        )

    platform_metascores = [p.metascore for p in platforms if p.metascore is not None]
    root_critic = item.get("criticScoreSummary") or {}
    max_metascore = (
        max(platform_metascores)
        if platform_metascores
        else _parse_int_score(root_critic.get("score"))
    )
    critic_reviews_count = max(0, _safe_int(root_critic.get("reviewCount"), default=0) or 0)

    platform_userscores = [p.userscore for p in platforms if p.userscore is not None]
    max_userscore = max(platform_userscores) if platform_userscores else userscore

    description_raw = item.get("description")
    description = (
        description_raw.strip()
        if isinstance(description_raw, str) and description_raw.strip()
        else None
    )

    return MetacriticGameDetail(
        slug=slug,
        title=title,
        cover_url=_extract_cover_url(item.get("images")),
        developer=_extract_developer(item.get("production")),
        description=description,
        release_date=_parse_date(item.get("releaseDate")),
        video_url=_extract_video_url(item.get("video")),
        genres=_extract_genres(item.get("genres")),
        platforms=platforms,
        max_metascore=max_metascore,
        max_userscore=max_userscore,
        critic_reviews_count=critic_reviews_count,
        user_reviews_count=user_reviews_count,
    )


def parse_reviews_page(payload: dict[str, Any]) -> tuple[list[MetacriticReview], int, int]:
    """Parse one page of critic/user reviews, filtering out empty quotes.

    Returns (non_empty_reviews, raw_items_count, total_results).
    """
    data = payload.get("data") or {}
    raw_items = data.get("items") or []
    total_results = max(0, _safe_int(data.get("totalResults"), default=0) or 0)

    reviews: list[MetacriticReview] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        quote_raw = raw.get("quote")
        if not isinstance(quote_raw, str) or not quote_raw.strip():
            continue

        reviewed_product = raw.get("reviewedProduct") or {}
        platform_obj = reviewed_product.get("platform") or raw.get("platform")
        platform_name = (
            str(platform_obj.get("name") or "").strip() or None
            if isinstance(platform_obj, dict)
            else None
        )
        author_raw = raw.get("author")
        author = author_raw.strip() if isinstance(author_raw, str) and author_raw.strip() else None
        pub_raw = raw.get("publicationName")
        publication_name = pub_raw.strip() if isinstance(pub_raw, str) and pub_raw.strip() else None

        reviews.append(
            MetacriticReview(
                quote=quote_raw.strip(),
                score=_parse_decimal_score(raw.get("score")),
                author=author,
                publication_name=publication_name,
                platform_name=platform_name,
                review_date=_parse_date(raw.get("date")),
                url=_to_absolute_url(raw.get("url")),
            )
        )

    return reviews, len(raw_items), total_results


class MetacriticClient:
    """Async Metacritic backend API client with global throttling and retries."""

    def __init__(
        self,
        *,
        proxy_url: str | None = None,
        min_pause_seconds: float | None = None,
        max_pause_seconds: float | None = None,
        max_retries: int = 3,
        backoff_base_seconds: float = 2.0,
        timeout_seconds: float = 25.0,
    ) -> None:
        self._proxy_url = proxy_url if proxy_url is not None else settings.get_metacritic_proxy()
        default_min = max(0.0, settings.REQUEST_PAUSE_SECONDS - settings.REQUEST_JITTER_SECONDS)
        default_max = max(
            default_min,
            settings.REQUEST_PAUSE_SECONDS + settings.REQUEST_JITTER_SECONDS,
        )
        self._min_pause = default_min if min_pause_seconds is None else max(0.0, min_pause_seconds)
        self._max_pause = (
            max(default_max, self._min_pause)
            if max_pause_seconds is None
            else max(max_pause_seconds, self._min_pause)
        )
        self._max_retries = max_retries
        self._backoff_base = backoff_base_seconds
        self._timeout = timeout_seconds

        self._throttle_lock = asyncio.Lock()
        self._last_request_ts: float = 0.0
        self._session: AsyncSession | None = None

    async def __aenter__(self) -> MetacriticClient:
        self._ensure_session()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    def _ensure_session(self) -> AsyncSession:
        if self._session is None:
            self._session = AsyncSession(
                impersonate="chrome",
                proxy=self._proxy_url,
                timeout=self._timeout,
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def _throttle(self) -> None:
        async with self._throttle_lock:
            now = time.monotonic()
            if self._last_request_ts > 0.0:
                target_pause = random.uniform(self._min_pause, self._max_pause)
                elapsed = now - self._last_request_ts
                if elapsed < target_pause:
                    await asyncio.sleep(target_pause - elapsed)
            self._last_request_ts = time.monotonic()

    async def _get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        allow_404: bool = False,
    ) -> dict[str, Any] | None:
        session = self._ensure_session()
        last_error: Exception | None = None

        for attempt in range(self._max_retries + 1):
            await self._throttle()
            try:
                response = await session.get(url, params=params)
            except Exception as exc:  # pragma: no cover - network failure path
                last_error = exc
                if attempt < self._max_retries:
                    delay = self._backoff_base * (2**attempt) + random.uniform(0.1, 0.5)
                    await asyncio.sleep(delay)
                    continue
                raise MetacriticClientError(f"Request failed for {url}: {exc}") from exc

            if allow_404 and response.status_code == 404:
                return None

            if response.status_code == 429 or response.status_code >= 500:
                last_error = MetacriticClientError(
                    f"HTTP {response.status_code} from {url}"
                )
                if attempt < self._max_retries:
                    retry_after = response.headers.get("retry-after")
                    max_retry_wait = min(30.0, float(max(1, settings.RATE_LIMIT_COOLDOWN_SECONDS)))
                    if retry_after and retry_after.strip().isdigit():
                        delay = min(float(retry_after.strip()), max_retry_wait)
                    else:
                        delay = self._backoff_base * (2**attempt)
                    await asyncio.sleep(delay + random.uniform(0.1, 0.6))
                    continue
                raise last_error

            if response.status_code >= 400:
                raise MetacriticClientError(f"HTTP {response.status_code} from {url}")

            try:
                return response.json()
            except Exception as exc:
                last_error = MetacriticClientError(f"Invalid JSON from {url}: {exc}")
                if attempt < self._max_retries:
                    delay = self._backoff_base * (2**attempt) + random.uniform(0.1, 0.5)
                    await asyncio.sleep(delay)
                    continue
                raise last_error from exc

        raise MetacriticClientError(f"Exhausted retries for {url}: {last_error}")

    async def fetch_new_releases(self, limit: int = 20) -> FinderPage:
        url = f"{METACRITIC_BACKEND_BASE}/finder/metacritic/web"
        params = {
            "sortBy": "-releaseDate",
            "metaScoreMin": 1,
            "offset": 0,
            "limit": limit,
            "mcoTypeId": 13,
        }
        payload = await self._get_json(url, params=params)
        return parse_finder_page(payload or {}, page=1, page_size=limit, offset=0)

    async def fetch_browse_new(self, page: int = 1, page_size: int = 50) -> FinderPage:
        if page < 1:
            raise ValueError("page must be >= 1")
        offset = (page - 1) * page_size
        url = f"{METACRITIC_BACKEND_BASE}/finder/metacritic/web"
        params = {
            "sortBy": "-releaseDate",
            "offset": offset,
            "limit": page_size,
            "mcoTypeId": 13,
        }
        payload = await self._get_json(url, params=params)
        return parse_finder_page(payload or {}, page=page, page_size=page_size, offset=offset)

    async def fetch_game_detail(self, slug: str) -> MetacriticGameDetail:
        encoded_slug = quote(slug.strip(), safe="")
        if not encoded_slug:
            raise ValueError("slug must not be empty")
        game_url = f"{METACRITIC_BACKEND_BASE}/games/metacritic/{encoded_slug}/web"
        user_stats_url = (
            f"{METACRITIC_BACKEND_BASE}/reviews/metacritic/user/games/{encoded_slug}/stats/web"
        )

        game_payload = await self._get_json(game_url)
        user_stats_payload = await self._get_json(user_stats_url, allow_404=True)
        return parse_game_detail(game_payload or {}, user_stats_payload)

    async def _fetch_reviews(
        self,
        review_type: str,
        slug: str,
        *,
        limit: int = 40,
        page_size: int = 50,
    ) -> list[MetacriticReview]:
        encoded_slug = quote(slug.strip(), safe="")
        if not encoded_slug:
            return []
        url = f"{METACRITIC_BACKEND_BASE}/reviews/metacritic/{review_type}/games/{encoded_slug}/web"
        collected: list[MetacriticReview] = []
        offset = 0

        while len(collected) < limit:
            payload = await self._get_json(
                url,
                params={"offset": offset, "limit": page_size},
                allow_404=True,
            )
            if not payload:
                break

            reviews, raw_count, total_results = parse_reviews_page(payload)
            collected.extend(reviews)

            offset += raw_count
            if raw_count == 0 or offset >= total_results:
                break

        return collected[:limit]

    async def fetch_critic_reviews(self, slug: str, limit: int = 40) -> list[MetacriticReview]:
        return await self._fetch_reviews("critic", slug, limit=limit, page_size=50)

    async def fetch_user_reviews(self, slug: str, limit: int = 40) -> list[MetacriticReview]:
        return await self._fetch_reviews("user", slug, limit=limit, page_size=20)
