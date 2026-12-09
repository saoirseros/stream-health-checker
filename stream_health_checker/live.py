"""Check whether a live media playlist advances over one target duration."""

import time
from dataclasses import dataclass
from typing import Callable

from .network import FetchResult, fetch_url
from .playlist import PlaylistParseError, parse_playlist


@dataclass(frozen=True)
class LiveFreshnessResult:
    """Two playlist snapshots and whether their media sequence advanced."""

    first_fetch: FetchResult
    second_fetch: FetchResult | None
    first_sequence: int | None
    second_sequence: int | None
    wait_seconds: float
    stalled: bool | None
    error: str | None


def _read_sequence(fetch: FetchResult) -> tuple[int | None, str | None]:
    """Parse a successful playlist response and return its media sequence."""
    if fetch.request_error:
        return None, fetch.request_error
    if fetch.status_code != 200:
        return None, f"playlist returned HTTP {fetch.status_code}"
    try:
        playlist = parse_playlist(fetch.body.decode("utf-8-sig"))
    except (UnicodeDecodeError, PlaylistParseError) as error:
        return None, f"invalid media playlist: {error}"
    if playlist.kind != "media":
        return None, "expected a media playlist, received a master playlist"
    return playlist.media_sequence, None


def check_live_freshness(
    media_url: str,
    target_duration: float,
    timeout: float = 10.0,
    wait: Callable[[float], None] | None = None,
) -> LiveFreshnessResult:
    """Fetch a live playlist twice, waiting one target duration between requests."""
    if target_duration <= 0:
        raise ValueError("target duration must be greater than zero")

    first_fetch = fetch_url(media_url, timeout)
    first_sequence, error = _read_sequence(first_fetch)
    if error:
        return LiveFreshnessResult(
            first_fetch, None, None, None, target_duration, None, error
        )

    (wait or time.sleep)(target_duration)
    second_fetch = fetch_url(media_url, timeout)
    second_sequence, error = _read_sequence(second_fetch)
    if error:
        return LiveFreshnessResult(
            first_fetch, second_fetch, first_sequence, None, target_duration, None, error
        )
    return LiveFreshnessResult(
        first_fetch,
        second_fetch,
        first_sequence,
        second_sequence,
        target_duration,
        second_sequence <= first_sequence,
        None,
    )
