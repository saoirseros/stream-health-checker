"""Fetch playlists and segments while measuring basic network timings."""

import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import requests

from .playlist import Playlist, Segment, Variant


@dataclass(frozen=True)
class FetchResult:
    """HTTP response details and the timing of its network checks."""

    url: str
    status_code: int | None
    content_type: str | None
    size_bytes: int
    body: bytes
    dns_time_seconds: float
    connect_time_seconds: float
    http_time_seconds: float
    total_time_seconds: float
    dns_error: str | None
    connect_error: str | None
    request_error: str | None


@dataclass(frozen=True)
class VariantPlaylistProbe:
    """The result of checking a master playlist's variant media playlist."""

    variant: Variant
    url: str
    fetch: FetchResult


@dataclass(frozen=True)
class SegmentProbe:
    """The result of fetching one sampled media segment."""

    segment: Segment
    url: str
    fetch: FetchResult
    throughput_bps: float | None
    declared_bandwidth_bps: int | None


def _resolve_host(host: str, port: int) -> tuple[list[tuple], float, str | None]:
    """Resolve a host and return its addresses, elapsed time, and any error."""
    started = time.perf_counter()
    try:
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        return addresses, time.perf_counter() - started, None
    except socket.gaierror as error:
        return [], time.perf_counter() - started, str(error)


def _test_tcp_connect(
    addresses: list[tuple], timeout: float
) -> tuple[float, str | None]:
    """Time a TCP connection attempt using the resolved addresses."""
    started = time.perf_counter()
    last_error: OSError | None = None
    for family, socket_type, protocol, _, address in addresses:
        try:
            with socket.socket(family, socket_type, protocol) as connection:
                connection.settimeout(timeout)
                connection.connect(address)
            return time.perf_counter() - started, None
        except OSError as error:
            last_error = error
    message = str(last_error) if last_error else "DNS returned no addresses"
    return time.perf_counter() - started, message


def fetch_url(url: str, timeout: float = 10.0) -> FetchResult:
    """Fetch a URL and record DNS, TCP, HTTP, and overall elapsed times."""
    parsed_url = urlsplit(url)
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.hostname:
        raise ValueError("URL must use http:// or https:// and include a hostname")
    try:
        port = parsed_url.port
    except ValueError as error:
        raise ValueError("URL contains an invalid port") from error
    if port is None:
        port = 443 if parsed_url.scheme == "https" else 80

    total_started = time.perf_counter()
    addresses, dns_time, dns_error = _resolve_host(parsed_url.hostname, port)
    connect_time, connect_error = _test_tcp_connect(addresses, timeout)

    response = None
    request_error = None
    body = b""
    http_started = time.perf_counter()
    try:
        response = requests.get(url, timeout=timeout)
        body = response.content
    except requests.RequestException as error:
        request_error = f"{type(error).__name__}: {error}"
    http_time = time.perf_counter() - http_started
    total_time = time.perf_counter() - total_started

    return FetchResult(
        url=url,
        status_code=response.status_code if response is not None else None,
        content_type=response.headers.get("Content-Type") if response is not None else None,
        size_bytes=len(body),
        body=body,
        dns_time_seconds=dns_time,
        connect_time_seconds=connect_time,
        http_time_seconds=http_time,
        total_time_seconds=total_time,
        dns_error=dns_error,
        connect_error=connect_error,
        request_error=request_error,
    )


def fetch_variant_playlists(
    master_url: str, playlist: Playlist, timeout: float = 10.0
) -> list[VariantPlaylistProbe]:
    """Fetch each media playlist referenced by a master playlist."""
    probes = []
    for variant in playlist.variants:
        url = urljoin(master_url, variant.uri)
        probes.append(VariantPlaylistProbe(variant, url, fetch_url(url, timeout)))
    return probes


def fetch_last_segments(
    media_url: str,
    playlist: Playlist,
    declared_bandwidth_bps: int | None = None,
    timeout: float = 10.0,
) -> list[SegmentProbe]:
    """Fetch the last three segments and calculate successful-download throughput."""
    probes = []
    for segment in playlist.segments[-3:]:
        url = urljoin(media_url, segment.uri)
        fetch = fetch_url(url, timeout)
        throughput = None
        if fetch.status_code == 200 and fetch.http_time_seconds > 0:
            throughput = fetch.size_bytes * 8 / fetch.http_time_seconds
        probes.append(
            SegmentProbe(segment, url, fetch, throughput, declared_bandwidth_bps)
        )
    return probes
