"""Tests for live freshness checks with mocked playlist fetches."""

from pathlib import Path

from stream_health_checker import live
from stream_health_checker.network import FetchResult


FIXTURES = Path(__file__).parent / "fixtures"


def read_fixture(name: str) -> bytes:
    """Read one playlist fixture as bytes."""
    return (FIXTURES / name).read_bytes()


def make_fetch(body: bytes) -> FetchResult:
    """Build a successful mocked playlist response."""
    return FetchResult(
        "https://cdn.test/live.m3u8",
        200,
        "application/vnd.apple.mpegurl",
        len(body),
        body,
        0,
        0,
        0,
        0,
        None,
        None,
        None,
    )


def test_flags_live_playlist_with_unchanged_sequence(monkeypatch) -> None:
    responses = iter(
        [
            make_fetch(read_fixture("live_stalled_before.m3u8")),
            make_fetch(read_fixture("live_stalled_after.m3u8")),
        ]
    )
    waits = []
    monkeypatch.setattr(live, "fetch_url", lambda url, timeout: next(responses))

    result = live.check_live_freshness(
        "https://cdn.test/live.m3u8", target_duration=4, wait=waits.append
    )

    assert waits == [4]
    assert result.first_sequence == result.second_sequence == 10
    assert result.stalled is True
    assert result.error is None


def test_accepts_live_playlist_that_advances(monkeypatch) -> None:
    responses = iter(
        [
            make_fetch(read_fixture("live_stalled_before.m3u8")),
            make_fetch(read_fixture("live_advanced_after.m3u8")),
        ]
    )
    monkeypatch.setattr(live, "fetch_url", lambda url, timeout: next(responses))

    result = live.check_live_freshness(
        "https://cdn.test/live.m3u8", target_duration=4, wait=lambda _: None
    )

    assert result.first_sequence == 10
    assert result.second_sequence == 11
    assert result.stalled is False
