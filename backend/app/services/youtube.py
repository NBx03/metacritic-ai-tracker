from __future__ import annotations

import asyncio
import logging
import random
import re
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

import httpx
from curl_cffi import requests as cffi_requests
from pydantic import BaseModel
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import YouTubeTranscriptApiException
from yt_dlp import YoutubeDL

from app.core.config import settings

logger = logging.getLogger(__name__)

YOUTUBE_SEARCH_API_URL = "https://www.googleapis.com/youtube/v3/search"
YOUTUBE_VIDEOS_API_URL = "https://www.googleapis.com/youtube/v3/videos"
YOUTUBE_WATCH_URL = "https://www.youtube.com/watch?v={video_id}"

DEFAULT_MIN_DURATION_SECONDS = 180
DEFAULT_MAX_TRANSCRIPT_CHARS = 12_000
DEFAULT_SEARCH_LIMIT = 8
DEFAULT_MAX_TRANSCRIPT_CANDIDATES = 5
DEFAULT_TRANSCRIPT_LANGUAGES: tuple[str, ...] = ("en", "en-US", "en-GB", "ru", "ru-RU")

_JUNK_TITLE_RE = re.compile(
    r"\b(?:no\s+commentary|full\s+game|longplay|trailer|teaser|ost|soundtrack|shorts?)\b",
    re.IGNORECASE,
)
_ISO8601_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$",
    re.IGNORECASE,
)


class YouTubeServiceError(RuntimeError):
    """Base error for YouTube service failures."""


class YouTubeQuotaExceededError(YouTubeServiceError):
    """Raised when YouTube Data API v3 returns 403 quotaExceeded."""


class YouTubeVideoCandidate(BaseModel):
    video_id: str
    url: str
    title: str
    channel: str | None = None
    view_count: int | None = None
    duration_seconds: int | None = None
    live_status: str | None = None


class YouTubeLetsPlayResult(BaseModel):
    game_title: str
    status: Literal["ok", "no_transcript", "no_video"]
    source: Literal["youtube_api", "yt_dlp"] | None = None
    query_used: str | None = None
    video_id: str | None = None
    video_url: str | None = None
    video_title: str | None = None
    channel: str | None = None
    view_count: int | None = None
    duration_seconds: int | None = None
    transcript_language: str | None = None
    transcript_is_generated: bool | None = None
    transcript_text: str | None = None
    transcript_full_chars: int = 0
    transcript_sampled_chars: int = 0
    candidates_checked: int = 0
    error_detail: str | None = None


def parse_iso8601_duration(value: str | None) -> int | None:
    """Parse ISO 8601 duration (e.g. 'PT1H23M45S') into total seconds."""
    if not value or not isinstance(value, str):
        return None
    match = _ISO8601_DURATION_RE.match(value.strip())
    if not match:
        return None
    days = int(match.group("days") or 0)
    hours = int(match.group("hours") or 0)
    minutes = int(match.group("minutes") or 0)
    seconds = int(match.group("seconds") or 0)
    if not any((days, hours, minutes, seconds)) and value.strip().upper() not in {"PT0S", "P0D"}:
        return None
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _to_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
        return parsed if parsed >= 0 else None
    except (TypeError, ValueError):
        return None


def _clean_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def is_valid_lets_play_candidate(
    title: str | None,
    duration_seconds: int | None,
    *,
    url: str | None = None,
    min_duration_seconds: int = DEFAULT_MIN_DURATION_SECONDS,
) -> bool:
    """Filter out no-speech videos, trailers/OST/shorts, and clips shorter than 3 minutes."""
    if not title or not title.strip():
        return False
    if _JUNK_TITLE_RE.search(title):
        return False
    if url and "/shorts/" in url.lower():
        return False
    return not (duration_seconds is not None and duration_seconds < min_duration_seconds)


def filter_and_rank_candidates(
    candidates: Iterable[YouTubeVideoCandidate],
    *,
    min_duration_seconds: int = DEFAULT_MIN_DURATION_SECONDS,
) -> list[YouTubeVideoCandidate]:
    """Filter candidates by title/duration, deduplicate by video_id, and sort by views."""
    deduped: dict[str, YouTubeVideoCandidate] = {}
    for candidate in candidates:
        if not is_valid_lets_play_candidate(
            candidate.title,
            candidate.duration_seconds,
            url=candidate.url,
            min_duration_seconds=min_duration_seconds,
        ):
            continue
        existing = deduped.get(candidate.video_id)
        if existing is None or (candidate.view_count or 0) > (existing.view_count or 0):
            deduped[candidate.video_id] = candidate

    return sorted(
        deduped.values(),
        key=lambda item: (item.view_count or 0, item.duration_seconds or 0),
        reverse=True,
    )


def snippets_to_text(snippets: Iterable[Any]) -> str:
    """Join transcript snippets (objects with .text or dicts with 'text') into normalized text."""
    parts: list[str] = []
    for snippet in snippets:
        raw = snippet.get("text") if isinstance(snippet, dict) else getattr(snippet, "text", None)
        if not isinstance(raw, str):
            continue
        cleaned = " ".join(raw.split())
        if cleaned:
            parts.append(cleaned)
    return " ".join(parts)


def _snap_slice(text: str, start: int, end: int, *, trim_left: bool, trim_right: bool) -> str:
    """Extract a substring and snap boundaries to spaces so words are not split."""
    segment = text[start:end]
    if trim_left and start > 0 and not text[start - 1].isspace():
        first_space = segment.find(" ")
        if first_space != -1 and first_space < len(segment) // 2:
            segment = segment[first_space + 1 :]
    if trim_right and end < len(text) and not text[end].isspace():
        last_space = segment.rfind(" ")
        if last_space > len(segment) // 2:
            segment = segment[:last_space]
    return segment.strip()


def sample_transcript_text(text: str, *, max_chars: int = DEFAULT_MAX_TRANSCRIPT_CHARS) -> str:
    """Sample beginning, middle, and end of a long transcript up to max_chars."""
    cleaned = " ".join(text.split())
    if max_chars <= 0:
        return ""
    if len(cleaned) <= max_chars:
        return cleaned

    separator = "\n\n[...]\n\n"
    total_sep_len = len(separator) * 2
    if max_chars <= total_sep_len + 30:
        return cleaned[:max_chars].rstrip()

    budget = max_chars - total_sep_len
    chunk_size = budget // 3
    total_len = len(cleaned)

    head = _snap_slice(cleaned, 0, chunk_size, trim_left=False, trim_right=True)
    mid_start = max(0, (total_len - chunk_size) // 2)
    middle = _snap_slice(
        cleaned, mid_start, mid_start + chunk_size, trim_left=True, trim_right=True
    )
    tail_start = max(0, total_len - chunk_size)
    tail = _snap_slice(cleaned, tail_start, total_len, trim_left=True, trim_right=False)

    combined = f"{head}{separator}{middle}{separator}{tail}"
    return combined[:max_chars].rstrip()


def parse_ytdlp_entries(entries: Iterable[dict[str, Any] | None]) -> list[YouTubeVideoCandidate]:
    """Convert raw yt-dlp search entries into YouTubeVideoCandidate objects."""
    candidates: list[YouTubeVideoCandidate] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        video_id = str(entry.get("id") or "").strip()
        title = str(entry.get("title") or "").strip()
        if not video_id or not title:
            continue
        url = str(entry.get("url") or entry.get("webpage_url") or "").strip()
        if not url or not url.startswith("http"):
            url = YOUTUBE_WATCH_URL.format(video_id=video_id)
        candidates.append(
            YouTubeVideoCandidate(
                video_id=video_id,
                url=url,
                title=title,
                channel=_clean_str(entry.get("channel") or entry.get("uploader")),
                view_count=_to_int(entry.get("view_count")),
                duration_seconds=_to_int(entry.get("duration")),
                live_status=(
                    str(entry["live_status"]).strip()
                    if isinstance(entry.get("live_status"), str)
                    else None
                ),
            )
        )
    return candidates


def parse_youtube_api_videos(items: Iterable[dict[str, Any]]) -> list[YouTubeVideoCandidate]:
    """Convert YouTube Data API v3 videos.list items into YouTubeVideoCandidate objects."""
    candidates: list[YouTubeVideoCandidate] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        video_id = str(item.get("id") or "").strip()
        snippet = item.get("snippet") or {}
        title = str(snippet.get("title") or "").strip()
        if not video_id or not title:
            continue
        stats = item.get("statistics") or {}
        content_details = item.get("contentDetails") or {}
        candidates.append(
            YouTubeVideoCandidate(
                video_id=video_id,
                url=YOUTUBE_WATCH_URL.format(video_id=video_id),
                title=title,
                channel=_clean_str(snippet.get("channelTitle")),
                view_count=_to_int(stats.get("viewCount")),
                duration_seconds=parse_iso8601_duration(content_details.get("duration")),
                live_status=(
                    str(snippet["liveBroadcastContent"]).strip()
                    if isinstance(snippet.get("liveBroadcastContent"), str)
                    else None
                ),
            )
        )
    return candidates


def _build_ytdlp_opts(
    *,
    proxy_url: str | None,
    cookies_file: str | None,
    extract_flat: bool,
    timeout_seconds: float = 25.0,
) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": True,
        "noplaylist": True,
        "socket_timeout": timeout_seconds,
    }
    if extract_flat:
        opts["extract_flat"] = True
    if proxy_url:
        opts["proxy"] = proxy_url
    if cookies_file and Path(cookies_file).is_file():
        opts["cookiefile"] = cookies_file
    return opts


def _run_ytdlp_search(
    query: str,
    *,
    limit: int,
    proxy_url: str | None,
    cookies_file: str | None,
    timeout_seconds: float = 25.0,
) -> list[dict[str, Any]]:
    opts = _build_ytdlp_opts(
        proxy_url=proxy_url,
        cookies_file=cookies_file,
        extract_flat=True,
        timeout_seconds=timeout_seconds,
    )
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    except Exception as exc:
        raise YouTubeServiceError(f"yt-dlp search failed: {exc}") from exc
    if not isinstance(info, dict):
        return []
    entries = info.get("entries") or []
    return [entry for entry in entries if isinstance(entry, dict)]


def _run_ytdlp_extract_info(
    url: str,
    *,
    proxy_url: str | None,
    cookies_file: str | None,
    timeout_seconds: float = 25.0,
) -> dict[str, Any] | None:
    opts = _build_ytdlp_opts(
        proxy_url=proxy_url,
        cookies_file=cookies_file,
        extract_flat=False,
        timeout_seconds=timeout_seconds,
    )
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        logger.warning("yt-dlp extract_info failed for %s: %s", url, exc)
        return None
    return info if isinstance(info, dict) else None


def _run_fetch_transcript(
    video_id: str,
    *,
    proxy_url: str | None,
    languages: tuple[str, ...],
    timeout_seconds: float = 25.0,
) -> tuple[str, str, bool] | None:
    with cffi_requests.Session(
        impersonate="chrome", proxy=proxy_url, timeout=timeout_seconds
    ) as session:
        api = YouTubeTranscriptApi(http_client=session)
        try:
            transcript_list = api.list(video_id)
            transcript = transcript_list.find_transcript(list(languages))
            fetched = transcript.fetch()
        except YouTubeTranscriptApiException:
            return None
        except Exception as exc:  # pragma: no cover - transient proxy/network failure
            logger.warning("Transcript fetch failed for %s: %s", video_id, exc)
            return None

    text = snippets_to_text(fetched)
    if not text:
        return None
    return text, transcript.language_code, bool(transcript.is_generated)


class YouTubeLetsPlayService:
    """Isolated async service for finding a popular let's play and sampling its transcript."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        cookies_file: str | None = None,
        ytdlp_proxy_url: str | None = None,
        httpx_proxy_url: str | None = None,
        min_pause_seconds: float | None = None,
        max_pause_seconds: float | None = None,
        search_limit: int = DEFAULT_SEARCH_LIMIT,
        min_duration_seconds: int = DEFAULT_MIN_DURATION_SECONDS,
        max_transcript_chars: int = DEFAULT_MAX_TRANSCRIPT_CHARS,
        max_transcript_candidates: int = DEFAULT_MAX_TRANSCRIPT_CANDIDATES,
        languages: tuple[str, ...] = DEFAULT_TRANSCRIPT_LANGUAGES,
        timeout_seconds: float = 25.0,
    ) -> None:
        self._api_key = api_key if api_key is not None else settings.YOUTUBE_API_KEY
        self._cookies_file = (
            cookies_file if cookies_file is not None else settings.YOUTUBE_COOKIES_FILE
        )
        self._ytdlp_proxy_url = (
            ytdlp_proxy_url
            if ytdlp_proxy_url is not None
            else settings.get_youtube_proxy(remote_dns=True)
        )
        self._httpx_proxy_url = (
            httpx_proxy_url
            if httpx_proxy_url is not None
            else settings.get_youtube_proxy(remote_dns=False)
        )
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
        self._search_limit = search_limit
        self._min_duration_seconds = min_duration_seconds
        self._max_transcript_chars = max_transcript_chars
        self._max_transcript_candidates = max_transcript_candidates
        self._languages = languages
        self._timeout = timeout_seconds

        self._throttle_lock = asyncio.Lock()
        self._last_request_ts: float = 0.0

    async def _throttle(self) -> None:
        async with self._throttle_lock:
            now = time.monotonic()
            if self._last_request_ts > 0.0:
                target_pause = random.uniform(self._min_pause, self._max_pause)
                elapsed = now - self._last_request_ts
                if elapsed < target_pause:
                    await asyncio.sleep(target_pause - elapsed)
            self._last_request_ts = time.monotonic()

    @staticmethod
    def _is_quota_exceeded_response(response: httpx.Response) -> bool:
        if response.status_code != 403:
            return False
        try:
            payload = response.json()
        except ValueError:
            return "quotaexceeded" in response.text.lower()
        errors = (payload.get("error") or {}).get("errors") or []
        for err in errors:
            if isinstance(err, dict):
                reason = str(err.get("reason") or "").lower()
                if "quota" in reason or "dailylimit" in reason:
                    return True
        return "quotaexceeded" in response.text.lower()

    async def _search_via_youtube_api(self, query: str) -> list[YouTubeVideoCandidate]:
        if not self._api_key:
            raise YouTubeServiceError("YOUTUBE_API_KEY is not configured")

        async with httpx.AsyncClient(
            proxy=self._httpx_proxy_url,
            timeout=self._timeout,
        ) as client:
            await self._throttle()
            search_resp = await client.get(
                YOUTUBE_SEARCH_API_URL,
                params={
                    "part": "snippet",
                    "q": query,
                    "type": "video",
                    "maxResults": self._search_limit,
                    "key": self._api_key,
                },
            )
            if self._is_quota_exceeded_response(search_resp):
                raise YouTubeQuotaExceededError("YouTube Data API v3 quota exceeded")
            search_resp.raise_for_status()

            search_items = (search_resp.json() or {}).get("items") or []
            video_ids = [
                str((item.get("id") or {}).get("videoId") or "").strip()
                for item in search_items
                if isinstance(item, dict)
            ]
            video_ids = [vid for vid in video_ids if vid]
            if not video_ids:
                return []

            await self._throttle()
            videos_resp = await client.get(
                YOUTUBE_VIDEOS_API_URL,
                params={
                    "part": "snippet,contentDetails,statistics",
                    "id": ",".join(video_ids),
                    "key": self._api_key,
                },
            )
            if self._is_quota_exceeded_response(videos_resp):
                raise YouTubeQuotaExceededError("YouTube Data API v3 quota exceeded")
            videos_resp.raise_for_status()

            video_items = (videos_resp.json() or {}).get("items") or []
            return parse_youtube_api_videos(video_items)

    async def _search_via_ytdlp(self, query: str) -> list[YouTubeVideoCandidate]:
        await self._throttle()
        raw_entries = await asyncio.to_thread(
            _run_ytdlp_search,
            query,
            limit=self._search_limit,
            proxy_url=self._ytdlp_proxy_url,
            cookies_file=self._cookies_file,
            timeout_seconds=self._timeout,
        )
        return parse_ytdlp_entries(raw_entries)

    async def _enrich_candidate(self, candidate: YouTubeVideoCandidate) -> YouTubeVideoCandidate:
        if candidate.view_count is not None and candidate.duration_seconds is not None:
            return candidate
        await self._throttle()
        info = await asyncio.to_thread(
            _run_ytdlp_extract_info,
            candidate.url,
            proxy_url=self._ytdlp_proxy_url,
            cookies_file=self._cookies_file,
            timeout_seconds=self._timeout,
        )
        if not info:
            return candidate

        channel = _clean_str(info.get("channel") or info.get("uploader")) or candidate.channel
        parsed_views = _to_int(info.get("view_count"))
        parsed_duration = _to_int(info.get("duration"))
        return candidate.model_copy(
            update={
                "channel": channel,
                "view_count": parsed_views if parsed_views is not None else candidate.view_count,
                "duration_seconds": (
                    parsed_duration if parsed_duration is not None else candidate.duration_seconds
                ),
                "live_status": (
                    str(info["live_status"]).strip()
                    if isinstance(info.get("live_status"), str)
                    else candidate.live_status
                ),
            }
        )

    async def _fetch_transcript(self, video_id: str) -> tuple[str, str, bool] | None:
        await self._throttle()
        return await asyncio.to_thread(
            _run_fetch_transcript,
            video_id,
            proxy_url=self._ytdlp_proxy_url,
            languages=self._languages,
            timeout_seconds=self._timeout,
        )

    async def _search_candidates(
        self, query: str
    ) -> tuple[list[YouTubeVideoCandidate], Literal["youtube_api", "yt_dlp"]]:
        source: Literal["youtube_api", "yt_dlp"] = "yt_dlp"
        raw_candidates: list[YouTubeVideoCandidate] = []

        if self._api_key:
            try:
                raw_candidates = await self._search_via_youtube_api(query)
                source = "youtube_api"
            except (YouTubeQuotaExceededError, httpx.HTTPError) as exc:
                logger.warning("YouTube Data API search failed (%s); falling back to yt-dlp", exc)
                raw_candidates = await self._search_via_ytdlp(query)
                source = "yt_dlp"
        else:
            raw_candidates = await self._search_via_ytdlp(query)
            source = "yt_dlp"

        filtered = [
            c
            for c in raw_candidates
            if is_valid_lets_play_candidate(
                c.title,
                c.duration_seconds,
                url=c.url,
                min_duration_seconds=self._min_duration_seconds,
            )
        ]

        if source == "yt_dlp" and filtered:
            enriched: list[YouTubeVideoCandidate] = []
            for candidate in filtered[: self._search_limit]:
                enriched.append(await self._enrich_candidate(candidate))
            filtered = enriched

        ranked = filter_and_rank_candidates(
            filtered, min_duration_seconds=self._min_duration_seconds
        )
        return ranked, source

    async def fetch_game_lets_play(self, game_title: str) -> YouTubeLetsPlayResult:
        """Find the top let's play video for a game and extract a sampled transcript."""
        cleaned_title = game_title.strip()
        if not cleaned_title:
            return YouTubeLetsPlayResult(
                game_title=game_title,
                status="no_video",
                error_detail="Empty game title",
            )

        queries = [f"{cleaned_title} let's play", f"{cleaned_title} playthrough"]
        candidates: list[YouTubeVideoCandidate] = []
        source: Literal["youtube_api", "yt_dlp"] | None = None
        query_used: str | None = None

        for query in queries:
            query_used = query
            candidates, source = await self._search_candidates(query)
            if candidates:
                break

        if not candidates:
            return YouTubeLetsPlayResult(
                game_title=cleaned_title,
                status="no_video",
                source=source,
                query_used=query_used,
            )

        best = candidates[0]
        checked = 0
        for candidate in candidates[: self._max_transcript_candidates]:
            checked += 1
            transcript_data = await self._fetch_transcript(candidate.video_id)
            if transcript_data is None:
                continue

            full_text, language_code, is_generated = transcript_data
            sampled_text = sample_transcript_text(full_text, max_chars=self._max_transcript_chars)
            return YouTubeLetsPlayResult(
                game_title=cleaned_title,
                status="ok",
                source=source,
                query_used=query_used,
                video_id=candidate.video_id,
                video_url=candidate.url,
                video_title=candidate.title,
                channel=candidate.channel,
                view_count=candidate.view_count,
                duration_seconds=candidate.duration_seconds,
                transcript_language=language_code,
                transcript_is_generated=is_generated,
                transcript_text=sampled_text,
                transcript_full_chars=len(full_text),
                transcript_sampled_chars=len(sampled_text),
                candidates_checked=checked,
            )

        return YouTubeLetsPlayResult(
            game_title=cleaned_title,
            status="no_transcript",
            source=source,
            query_used=query_used,
            video_id=best.video_id,
            video_url=best.url,
            video_title=best.title,
            channel=best.channel,
            view_count=best.view_count,
            duration_seconds=best.duration_seconds,
            candidates_checked=checked,
        )
