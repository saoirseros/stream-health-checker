"""Tests for diagnosis severity and layer assignments."""

from stream_health_checker.diagnosis import (
    Layer,
    Severity,
    diagnose_fetch,
    diagnose_live,
    diagnose_media,
    diagnose_playlist,
    diagnose_segments,
)
from stream_health_checker.live import LiveFreshnessResult
from stream_health_checker.media import MediaInfo
from stream_health_checker.network import FetchResult, SegmentProbe
from stream_health_checker.playlist import Segment, parse_playlist


def fetch_result(
    status: int | None = 200,
    total: float = 0.5,
    http: float = 0.5,
    body: bytes = b"data",
    dns_error: str | None = None,
    request_error: str | None = None,
) -> FetchResult:
    """Create a fetch result for diagnosis tests."""
    return FetchResult(
        "https://cdn.test/stream.m3u8",
        status,
        "application/vnd.apple.mpegurl",
        len(body),
        body,
        0.01,
        0.02,
        http,
        total,
        dns_error,
        None,
        request_error,
    )


def test_http_error_maps_to_cdn_origin_and_slow_response_is_critical() -> None:
    findings = diagnose_fetch(fetch_result(status=404, total=6, http=6), "Playlist fetch")

    assert any(f.layer == Layer.CDN_ORIGIN and f.severity == Severity.CRITICAL for f in findings)
    assert any("over 5 seconds" in f.message and f.severity == Severity.CRITICAL for f in findings)


def test_dns_failure_maps_to_network_dns() -> None:
    findings = diagnose_fetch(
        fetch_result(status=None, dns_error="name not resolved", request_error="connection failed"),
        "Playlist fetch",
    )

    assert any(f.layer == Layer.NETWORK_DNS and f.severity == Severity.CRITICAL for f in findings)
    assert all(f.to_dict()["severity"] in {"CRITICAL", "WARN", "OK"} for f in findings)


def test_media_playlist_long_segment_is_manifest_warning() -> None:
    playlist = parse_playlist(
        "#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:5,\nseg.ts\n"
    )

    findings = diagnose_playlist(playlist)

    assert any(
        f.check == "Segment duration" and f.layer == Layer.MANIFEST and f.severity == Severity.WARN
        for f in findings
    )


def test_master_variant_finding_lists_declared_details() -> None:
    playlist = parse_playlist(
        '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1200000,RESOLUTION=1280x720,CODECS="avc1.4d401f,mp4a.40.2"\n720p.m3u8\n'
    )

    finding = next(
        finding for finding in diagnose_playlist(playlist) if finding.check == "Master variants"
    )

    assert finding.evidence["variants"] == [
        {
            "uri": "720p.m3u8",
            "bandwidth_bps": 1_200_000,
            "resolution": "1280x720",
            "codecs": "avc1.4d401f,mp4a.40.2",
        }
    ]


def test_low_segment_throughput_is_warning() -> None:
    segment = Segment("seg.ts", 4)
    probe = SegmentProbe(
        segment,
        "https://cdn.test/seg.ts",
        fetch_result(),
        throughput_bps=500_000,
        declared_bandwidth_bps=1_000_000,
    )

    findings = diagnose_segments([probe])

    assert any(
        f.layer == Layer.CDN_ORIGIN and f.severity == Severity.WARN
        and "below" in f.message
        for f in findings
    )


def test_missing_streams_and_declared_mismatches_are_reported() -> None:
    info = MediaInfo("h264", "High", 1920, 1080, 30, None, None, None, 2_000_000)

    findings = diagnose_media(info, "1280x720", "hvc1.1.6,mp4a.40.2")

    assert any(f.check == "Audio stream" and f.severity == Severity.CRITICAL for f in findings)
    assert any(f.check == "Resolution match" and f.severity == Severity.WARN for f in findings)
    assert any(f.check == "Codec match" and f.severity == Severity.WARN for f in findings)


def test_stalled_live_playlist_is_live_ingest_critical() -> None:
    result = LiveFreshnessResult(
        fetch_result(),
        fetch_result(),
        10,
        10,
        4,
        True,
        None,
    )

    findings = diagnose_live(result)

    assert any(
        f.layer == Layer.LIVE_INGEST and f.severity == Severity.CRITICAL
        for f in findings
    )
