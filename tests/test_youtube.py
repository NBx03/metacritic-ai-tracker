import json
from pathlib import Path

import httpx
import pytest

from app.services.youtube import (
    YouTubeLetsPlayService,
    YouTubeQuotaExceededError,
    YouTubeServiceError,
    YouTubeVideoCandidate,
    filter_and_rank_candidates,
    is_valid_lets_play_candidate,
    parse_iso8601_duration,
    parse_youtube_api_videos,
    parse_ytdlp_entries,
    sample_transcript_text,
    snippets_to_text,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def test_is_valid_lets_play_candidate_filters_junk_and_short() -> None:
    assert is_valid_lets_play_candidate("Elden Ring Let's Play Part 1", 1800) is True
    assert is_valid_lets_play_candidate("Ghost of Tsushima Walkthrough Part 1", 900) is True
    assert is_valid_lets_play_candidate("Lost Ark First Impressions", 600) is True

    assert is_valid_lets_play_candidate("Elden Ring No Commentary Gameplay", 3600) is False
    assert is_valid_lets_play_candidate("Elden Ring Full Game 4K", 7200) is False
    assert is_valid_lets_play_candidate("Rayman Longplay", 5400) is False
    assert is_valid_lets_play_candidate("GTA 6 Official Trailer", 120) is False
    assert is_valid_lets_play_candidate("Game Teaser", 300) is False
    assert is_valid_lets_play_candidate("Elden Ring OST Main Theme", 240) is False
    assert is_valid_lets_play_candidate("Official Soundtrack", 1200) is False
    assert is_valid_lets_play_candidate("Funny Moment #shorts", 200) is False
    assert (
        is_valid_lets_play_candidate(
            "Quick Clip", 240, url="https://www.youtube.com/shorts/abc123"
        )
        is False
    )
    assert is_valid_lets_play_candidate("Too Short Video", 179) is False
    assert is_valid_lets_play_candidate("Exact 3 Min Video", 180) is True


def test_parse_iso8601_duration() -> None:
    assert parse_iso8601_duration("PT1H2M3S") == 3723
    assert parse_iso8601_duration("PT15M") == 900
    assert parse_iso8601_duration("PT45S") == 45
    assert parse_iso8601_duration("PT2M59S") == 179
    assert parse_iso8601_duration("P1DT1H") == 90000
    assert parse_iso8601_duration("invalid") is None
    assert parse_iso8601_duration(None) is None


def test_parse_ytdlp_fixture_and_rank() -> None:
    search_fixture = _load_fixture("youtube_search_sample.json")
    entries = search_fixture["Rayman Legends Retold"]["entries"]
    candidates = parse_ytdlp_entries(entries)
    ranked = filter_and_rank_candidates(candidates)

    assert len(ranked) >= 2
    assert ranked[0].view_count is not None
    assert all(
        (ranked[i].view_count or 0) >= (ranked[i + 1].view_count or 0)
        for i in range(len(ranked) - 1)
    )


def test_parse_youtube_api_videos() -> None:
    items = [
        {
            "id": "vid123",
            "snippet": {
                "title": "Elden Ring Let's Play Episode 1",
                "channelTitle": "Tester",
                "liveBroadcastContent": "none",
            },
            "contentDetails": {"duration": "PT42M10S"},
            "statistics": {"viewCount": "125000"},
        }
    ]
    parsed = parse_youtube_api_videos(items)
    assert len(parsed) == 1
    assert parsed[0].video_id == "vid123"
    assert parsed[0].duration_seconds == 2530
    assert parsed[0].view_count == 125000
    assert parsed[0].url == "https://www.youtube.com/watch?v=vid123"


def test_sample_transcript_text_short_and_long() -> None:
    transcript_fixture = _load_fixture("youtube_transcript_sample.json")
    short_text = snippets_to_text(transcript_fixture["snippets_sample"])
    assert len(short_text) < 12_000
    assert sample_transcript_text(short_text, max_chars=12_000) == short_text

    head_marker = "START_IMPRESSIONS_MARKER"
    mid_marker = "MIDDLE_GAMEPLAY_MARKER"
    tail_marker = "FINAL_VERDICT_MARKER"
    filler = " word" * 3000
    long_text = f"{head_marker}{filler} {mid_marker}{filler} {tail_marker}"

    sampled = sample_transcript_text(long_text, max_chars=12_000)
    assert len(sampled) <= 12_000
    assert head_marker in sampled
    assert mid_marker in sampled
    assert tail_marker in sampled
    assert "[...]" in sampled


async def test_enrichment_fills_missing_views(monkeypatch) -> None:
    info_fixture = _load_fixture("youtube_video_info_sample.json")
    service = YouTubeLetsPlayService(
        api_key="",
        ytdlp_proxy_url=None,
        min_pause_seconds=0.0,
        max_pause_seconds=0.0,
    )

    monkeypatch.setattr(
        "app.services.youtube._run_ytdlp_extract_info",
        lambda url, **kwargs: info_fixture,
    )

    flat_candidate = YouTubeVideoCandidate(
        video_id="ud0eIYTvxyQ",
        url="https://www.youtube.com/watch?v=ud0eIYTvxyQ",
        title="First time playing Rayman!! Rayman: Legends Retold",
        view_count=None,
        duration_seconds=None,
    )
    enriched = await service._enrich_candidate(flat_candidate)
    assert enriched.view_count == info_fixture["view_count"]
    assert enriched.duration_seconds == info_fixture["duration"]
    assert enriched.channel == info_fixture["channel"]


async def test_hybrid_quota_fallback_and_playthrough_fallback(monkeypatch) -> None:
    search_fixture = _load_fixture("youtube_search_sample.json")
    transcript_fixture = _load_fixture("youtube_transcript_sample.json")
    expected_text = snippets_to_text(transcript_fixture["snippets_sample"])

    service = YouTubeLetsPlayService(
        api_key="fake-api-key",
        ytdlp_proxy_url=None,
        httpx_proxy_url=None,
        min_pause_seconds=0.0,
        max_pause_seconds=0.0,
    )

    async def fake_api_search(query: str):
        raise YouTubeQuotaExceededError("403 quotaExceeded")

    seen_queries: list[str] = []

    def fake_ytdlp_search(query: str, **kwargs):
        seen_queries.append(query)
        if query.endswith("let's play"):
            return [
                {
                    "id": "junk1",
                    "title": "Rayman Legends Retold Official Trailer",
                    "duration": 120,
                    "view_count": 999999,
                }
            ]
        return search_fixture["Rayman Legends Retold"]["entries"]

    def fake_fetch_transcript(video_id: str, **kwargs):
        return expected_text, "en", True

    monkeypatch.setattr(service, "_search_via_youtube_api", fake_api_search)
    monkeypatch.setattr("app.services.youtube._run_ytdlp_search", fake_ytdlp_search)
    monkeypatch.setattr("app.services.youtube._run_fetch_transcript", fake_fetch_transcript)

    result = await service.fetch_game_lets_play("Rayman Legends Retold")

    assert seen_queries == [
        "Rayman Legends Retold let's play",
        "Rayman Legends Retold playthrough",
    ]
    assert result.status == "ok"
    assert result.source == "yt_dlp"
    assert result.query_used == "Rayman Legends Retold playthrough"
    assert result.transcript_text == expected_text
    assert result.transcript_language == "en"
    assert result.transcript_is_generated is True


async def test_transcript_fallback_across_candidates_and_no_transcript(monkeypatch) -> None:
    transcript_fixture = _load_fixture("youtube_transcript_sample.json")
    expected_text = snippets_to_text(transcript_fixture["snippets_sample"])

    candidates_raw = [
        {
            "id": f"vid_{idx}",
            "title": f"Game Let's Play #{idx}",
            "duration": 1200,
            "view_count": 10_000 - idx * 1000,
            "channel": f"Creator {idx}",
        }
        for idx in range(6)
    ]

    service = YouTubeLetsPlayService(
        api_key="",
        ytdlp_proxy_url=None,
        min_pause_seconds=0.0,
        max_pause_seconds=0.0,
        max_transcript_candidates=5,
    )

    monkeypatch.setattr(
        "app.services.youtube._run_ytdlp_search",
        lambda query, **kwargs: candidates_raw,
    )

    # First candidate has no transcript; second succeeds
    monkeypatch.setattr(
        "app.services.youtube._run_fetch_transcript",
        lambda video_id, **kwargs: (expected_text, "en", False) if video_id == "vid_1" else None,
    )

    res_ok = await service.fetch_game_lets_play("Test Game")
    assert res_ok.status == "ok"
    assert res_ok.video_id == "vid_1"
    assert res_ok.candidates_checked == 2
    assert res_ok.transcript_is_generated is False

    # None of the top 5 has transcript -> no_transcript with best (vid_0) metadata preserved
    monkeypatch.setattr(
        "app.services.youtube._run_fetch_transcript",
        lambda video_id, **kwargs: None,
    )

    res_none = await service.fetch_game_lets_play("Test Game")
    assert res_none.status == "no_transcript"
    assert res_none.candidates_checked == 5
    assert res_none.video_id == "vid_0"
    assert res_none.video_url == "https://www.youtube.com/watch?v=vid_0"
    assert res_none.view_count == 10_000
    assert res_none.transcript_text is None


async def test_youtube_api_http_errors_and_timeouts_fallback_to_ytdlp(monkeypatch) -> None:
    search_fixture = _load_fixture("youtube_search_sample.json")
    transcript_fixture = _load_fixture("youtube_transcript_sample.json")
    expected_text = snippets_to_text(transcript_fixture["snippets_sample"])

    service = YouTubeLetsPlayService(
        api_key="fake-api-key",
        ytdlp_proxy_url=None,
        httpx_proxy_url=None,
        min_pause_seconds=0.0,
        max_pause_seconds=0.0,
    )

    async def timeout_api_search(query: str):
        raise httpx.ReadTimeout("YouTube API timed out")

    monkeypatch.setattr(service, "_search_via_youtube_api", timeout_api_search)
    monkeypatch.setattr(
        "app.services.youtube._run_ytdlp_search",
        lambda query, **kwargs: search_fixture["Rayman Legends Retold"]["entries"],
    )
    monkeypatch.setattr(
        "app.services.youtube._run_fetch_transcript",
        lambda video_id, **kwargs: (expected_text, "en", True),
    )

    res = await service.fetch_game_lets_play("Rayman Legends Retold")
    assert res.status == "ok"
    assert res.source == "yt_dlp"


async def test_long_video_without_subtitles_and_ytdlp_429_error(monkeypatch) -> None:
    service = YouTubeLetsPlayService(
        api_key="",
        ytdlp_proxy_url=None,
        min_pause_seconds=0.0,
        max_pause_seconds=0.0,
        max_transcript_candidates=2,
    )

    # 1. Long 2-hour video without subtitles returns no_transcript cleanly
    long_candidates = [
        {
            "id": "long_no_sub",
            "title": "Epic RPG 2-Hour Let's Play Part 1",
            "duration": 7200,
            "view_count": 50_000,
        }
    ]
    monkeypatch.setattr(
        "app.services.youtube._run_ytdlp_search",
        lambda query, **kwargs: long_candidates,
    )
    monkeypatch.setattr(
        "app.services.youtube._run_fetch_transcript",
        lambda video_id, **kwargs: None,
    )
    res_no_sub = await service.fetch_game_lets_play("Epic RPG")
    assert res_no_sub.status == "no_transcript"
    assert res_no_sub.duration_seconds == 7200
    assert res_no_sub.video_id == "long_no_sub"

    # 2. yt-dlp 429/403 failure propagates as YouTubeServiceError
    def raise_ytdlp_429(query: str, **kwargs):
        raise YouTubeServiceError("yt-dlp search failed: HTTP Error 429: Too Many Requests")

    monkeypatch.setattr("app.services.youtube._run_ytdlp_search", raise_ytdlp_429)
    with pytest.raises(YouTubeServiceError, match="429"):
        await service.fetch_game_lets_play("Epic RPG")
