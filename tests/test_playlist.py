"""Tests for parsing HLS playlist fixtures."""

from pathlib import Path

import pytest

from stream_health_checker.playlist import PlaylistParseError, parse_playlist


FIXTURES = Path(__file__).parent / "fixtures"


def read_fixture(name: str) -> str:
    """Read one playlist fixture as UTF-8 text."""
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_parses_master_variants_and_quoted_codecs() -> None:
    playlist = parse_playlist(read_fixture("master.m3u8"))

    assert playlist.kind == "master"
    assert len(playlist.variants) == 2
    assert playlist.variants[0].bandwidth == 1_280_000
    assert playlist.variants[0].resolution == "1280x720"
    assert playlist.variants[0].codecs == "avc1.4d401f,mp4a.40.2"


def test_parses_media_sequence_segments_and_endlist() -> None:
    playlist = parse_playlist(read_fixture("media.m3u8"))

    assert playlist.kind == "media"
    assert playlist.target_duration == 6
    assert playlist.media_sequence == 42
    assert [segment.duration for segment in playlist.segments] == [5.5, 6.0, 5.2, 5.9, 6.1]
    assert playlist.end_list is True


def test_rejects_malformed_segment_duration() -> None:
    with pytest.raises(PlaylistParseError, match="invalid segment duration"):
        parse_playlist(read_fixture("malformed.m3u8"))


def test_stalled_live_fixtures_have_same_media_sequence() -> None:
    before = parse_playlist(read_fixture("live_stalled_before.m3u8"))
    after = parse_playlist(read_fixture("live_stalled_after.m3u8"))

    assert before.kind == after.kind == "media"
    assert before.end_list is after.end_list is False
    assert before.media_sequence == after.media_sequence
