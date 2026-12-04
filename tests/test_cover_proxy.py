from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.core.config import settings
from app.db.session import get_db
from app.main import app
from app.services.covers import cover_cache_key


def _make_mock_db(cover_url: str | None) -> AsyncMock:
    result = MagicMock()
    result.scalar_one_or_none.return_value = cover_url
    db = AsyncMock()
    db.execute = AsyncMock(return_value=result)
    return db


@pytest.mark.asyncio
async def test_cover_proxy_cache_hit_from_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cover_url = "https://www.metacritic.com/a/img/catalog/provider/7/2/sample-cover.jpg"
    key = cover_cache_key(cover_url)
    cached_file = tmp_path / f"{key}.jpg"
    payload = b"\xff\xd8\xff\xe0fake-jpeg-bytes"
    cached_file.write_bytes(payload)

    monkeypatch.setattr(settings, "COVERS_CACHE_DIR", str(tmp_path))
    app.dependency_overrides[get_db] = lambda: _make_mock_db(cover_url)

    try:
        with patch("app.services.covers._download_cover_bytes") as mock_download:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.get("/api/games/sample-game/cover")

        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("image/jpeg")
        assert resp.headers["cache-control"] == "public, max-age=604800"
        assert resp.content == payload
        mock_download.assert_not_called()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_cover_proxy_returns_404_when_no_cover_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "COVERS_CACHE_DIR", str(tmp_path))
    app.dependency_overrides[get_db] = lambda: _make_mock_db(None)

    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/games/no-cover-game/cover")

        assert resp.status_code == 404
    finally:
        app.dependency_overrides.clear()
