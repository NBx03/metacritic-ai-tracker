from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import tempfile
import weakref
from pathlib import Path
from urllib.parse import urlsplit

from curl_cffi.requests import AsyncSession

from app.core.config import settings

logger = logging.getLogger(__name__)

MAX_COVER_BYTES = 5 * 1024 * 1024  # 5 MB

CONTENT_TYPE_TO_EXT: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}

EXT_TO_CONTENT_TYPE: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".avif": "image/avif",
}

_download_semaphore = asyncio.Semaphore(2)
_key_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


def cover_cache_key(cover_url: str) -> str:
    """Return SHA-256 hex digest for a cover URL."""
    return hashlib.sha256(cover_url.encode("utf-8")).hexdigest()


def find_cached_cover(cache_dir: Path, cache_key: str) -> tuple[Path, str] | None:
    """Return cached cover path and media type if present on disk."""
    for ext, media_type in EXT_TO_CONTENT_TYPE.items():
        candidate = cache_dir / f"{cache_key}{ext}"
        if candidate.is_file():
            return candidate, media_type
    return None


async def _download_cover_bytes(cover_url: str) -> tuple[bytes, str] | None:
    proxy_url = settings.get_metacritic_proxy(remote_dns=True)
    async with AsyncSession(impersonate="chrome", timeout=20.0) as session:
        response = await session.get(cover_url, proxy=proxy_url)

    if response.status_code != 200:
        logger.warning("Cover download returned HTTP %s for %s", response.status_code, cover_url)
        return None

    raw_ct = response.headers.get("content-type", "")
    media_type = raw_ct.split(";", 1)[0].strip().lower()
    if not media_type.startswith("image/"):
        logger.warning("Cover download returned non-image Content-Type %r", media_type)
        return None

    content = response.content
    if not content or len(content) > MAX_COVER_BYTES:
        logger.warning("Cover size %d out of bounds for %s", len(content), cover_url)
        return None

    ext = CONTENT_TYPE_TO_EXT.get(media_type, ".jpg")
    normalized_ct = EXT_TO_CONTENT_TYPE.get(ext, "image/jpeg")
    return content, normalized_ct


async def get_or_fetch_cover(
    cover_url: str,
    *,
    cache_dir: Path | None = None,
) -> tuple[Path, str] | None:
    """Return (path, media_type) from disk cache or download once with concurrency limits."""
    parsed = urlsplit(cover_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None

    target_dir = cache_dir or Path(settings.COVERS_CACHE_DIR)
    key = cover_cache_key(cover_url)

    cached = find_cached_cover(target_dir, key)
    if cached is not None:
        return cached

    lock = _key_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _key_locks[key] = lock
    async with lock:
        cached = find_cached_cover(target_dir, key)
        if cached is not None:
            return cached

        async with _download_semaphore:
            try:
                fetched = await _download_cover_bytes(cover_url)
            except Exception:
                logger.exception("Failed to download cover %s", cover_url)
                return None

        if fetched is None:
            return None

        content, media_type = fetched
        ext = CONTENT_TYPE_TO_EXT.get(media_type, ".jpg")
        target_dir.mkdir(parents=True, exist_ok=True)
        final_path = target_dir / f"{key}{ext}"

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=target_dir,
                prefix=f".{key}.",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp.write(content)
                tmp_path = Path(tmp.name)
            os.replace(tmp_path, final_path)
            tmp_path = None
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

        return final_path, media_type
