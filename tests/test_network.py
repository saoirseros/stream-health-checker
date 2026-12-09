"""Tests for network probes without making real network requests."""

import socket
from pathlib import Path
from types import SimpleNamespace

import requests

from stream_health_checker import network
from stream_health_checker.network import FetchResult
from stream_health_checker.playlist import parse_playlist


FIXTURES = Path(__file__).parent / "fixtures"


def read_fixture(name: str) -> str:
    """Read one playlist fixture as UTF-8 text."""
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_fetch_url_records_response_details_and_timings(monkeypatch) -> None:
    addresses = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))]
    monkeypatch.setattr(network, "_resolve_host", lambda host, port: (addresses, 0.01, None))
    monkeypatch.setattr(network, "_test_tcp_connect", lambda found, timeout: (0.02, None))
    monkeypatch.setattr(
        network,
        "requests",
        SimpleNamespace(
            get=lambda url, timeout: SimpleNamespace(
                status_code=200,
                headers={"Content-Type": "application/vnd.apple.mpegurl"},
                content=b"#EXTM3U",
            )
        ),
    )

    result = network.fetch_url("http://example.test/live.m3u8")

    assert result.status_code == 200
    assert result.content_type == "application/vnd.apple.mpegurl"
    assert result.size_bytes == len(result.body) == 7
    assert result.dns_time_seconds == 0.01
    assert result.connect_time_seconds == 0.02
    assert result.request_error is None


def test_fetch_url_records_timeout(monkeypatch) -> None:
    monkeypatch.setattr(network, "_resolve_host", lambda host, port: ([], 0.0, None))
    monkeypatch.setattr(network, "_test_tcp_connect", lambda found, timeout: (0.0, None))

    def timeout_request(url: str, timeout: float) -> None:
        raise requests.Timeout("request timed out")

    monkeypatch.setattr(network.requests, "get", timeout_request)

    result = network.fetch_url("https://example.test/live.m3u8")

    assert result.status_code is None
    assert result.request_error.startswith("Timeout:")


def test_fetches_master_variants_and_only_last_three_segments(monkeypatch) -> None:
    fetched_urls = []

    def fake_fetch(url: str, timeout: float = 10.0) -> FetchResult:
        fetched_urls.append(url)
        return FetchResult(url, 200, "video/mp2t", 100, b"x" * 100, 0, 0, 1, 1, None, None, None)

    monkeypatch.setattr(network, "fetch_url", fake_fetch)
    master = parse_playlist(read_fixture("master.m3u8"))
    variants = network.fetch_variant_playlists("https://cdn.test/master.m3u8", master)

    assert [probe.url for probe in variants] == [
        "https://cdn.test/720p/index.m3u8",
        "https://cdn.test/360p/index.m3u8",
    ]

    media = parse_playlist(read_fixture("media.m3u8"))
    segments = network.fetch_last_segments(
        "https://cdn.test/720p/index.m3u8", media, declared_bandwidth_bps=1_280_000
    )

    assert [probe.segment.uri for probe in segments] == [
        "segment44.ts",
        "segment45.ts",
        "segment46.ts",
    ]
    assert all(probe.declared_bandwidth_bps == 1_280_000 for probe in segments)
    assert all(probe.throughput_bps == 800 for probe in segments)
