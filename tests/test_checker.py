"""Tests for end-to-end probe orchestration with mocked network and ffprobe."""

from pathlib import Path

from stream_health_checker import checker
from stream_health_checker.media import MediaInfo
from stream_health_checker.network import (
    FetchResult,
    SegmentProbe,
    VariantPlaylistProbe,
)
from stream_health_checker.playlist import Segment, parse_playlist


FIXTURES = Path(__file__).parent / "fixtures"


def read_fixture(name: str) -> bytes:
    """Read one playlist fixture as bytes."""
    return (FIXTURES / name).read_bytes()


def make_fetch(url: str, body: bytes, status: int = 200) -> FetchResult:
    """Build a successful mocked fetch result."""
    return FetchResult(
        url,
        status,
        "application/vnd.apple.mpegurl",
        len(body),
        body,
        0.01,
        0.02,
        0.1,
        0.13,
        None,
        None,
        None,
    )


def test_master_run_checks_each_variant_and_inspects_one_segment(monkeypatch) -> None:
    master_url = "https://cdn.test/master.m3u8"
    master = parse_playlist(read_fixture("master.m3u8").decode())
    variant_probes = [
        VariantPlaylistProbe(
            variant,
            f"https://cdn.test/{variant.uri}",
            make_fetch(f"https://cdn.test/{variant.uri}", read_fixture("media.m3u8")),
        )
        for variant in master.variants
    ]
    monkeypatch.setattr(
        checker,
        "fetch_url",
        lambda url, timeout: make_fetch(url, read_fixture("master.m3u8")),
    )
    monkeypatch.setattr(
        checker, "fetch_variant_playlists", lambda url, playlist, timeout: variant_probes
    )
    sampled_bandwidths = []

    def fake_sample(url, playlist, declared_bandwidth_bps=None, timeout=10.0):
        sampled_bandwidths.append(declared_bandwidth_bps)
        segment = playlist.segments[-1]
        fetch = make_fetch(f"{url}/{segment.uri}", b"segment bytes")
        return [
            SegmentProbe(
                segment,
                fetch.url,
                fetch,
                2_000_000,
                declared_bandwidth_bps,
            )
        ]

    inspected = []
    monkeypatch.setattr(checker, "fetch_last_segments", fake_sample)
    monkeypatch.setattr(
        checker,
        "inspect_segment",
        lambda body, url, ffprobe_path: (
            inspected.append((body, url, ffprobe_path))
            or MediaInfo("h264", "High", 1280, 720, 30, "aac", 48000, 2, 1_000_000)
        ),
    )

    findings, commands = checker.run_diagnostics(master_url, ffprobe_path="ffprobe-test")

    assert sampled_bandwidths == [1_280_000, 640_000]
    assert len(inspected) == 1
    assert inspected[0][2] == "ffprobe-test"
    assert any("Variant playlist" in finding.check for finding in findings)
    assert any(finding.check == "Resolution match" for finding in findings)
    assert any(finding.check == "Codec match" for finding in findings)
    assert len([command for command in commands if command.startswith("HTTP GET")]) == 5


def test_malformed_root_playlist_stops_before_variant_and_segment_checks(monkeypatch) -> None:
    monkeypatch.setattr(
        checker,
        "fetch_url",
        lambda url, timeout: make_fetch(url, b"not an HLS playlist"),
    )

    findings, commands = checker.run_diagnostics("https://cdn.test/bad.m3u8")

    assert any(finding.layer.value == "MANIFEST" for finding in findings)
    assert not any(command.startswith("HTTP GET") and "segment" in command for command in commands)
