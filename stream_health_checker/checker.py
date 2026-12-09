"""Orchestrate the HLS probes and diagnosis engine for one stream URL."""

from dataclasses import dataclass

from .diagnosis import (
    Finding,
    Layer,
    Severity,
    diagnose_fetch,
    diagnose_live,
    diagnose_media,
    diagnose_playlist,
    diagnose_segments,
)
from .live import check_live_freshness
from .media import MediaInspectionError, inspect_segment
from .network import (
    SegmentProbe,
    fetch_last_segments,
    fetch_url,
    fetch_variant_playlists,
)
from .playlist import Playlist, PlaylistParseError, parse_playlist


@dataclass(frozen=True)
class MediaContext:
    """A reachable media playlist and its master-declared properties."""

    url: str
    playlist: Playlist
    bandwidth_bps: int | None
    resolution: str | None
    codecs: str | None


def _parse_playlist_response(
    fetch_status: int | None,
    body: bytes,
    url: str,
    label: str,
    findings: list[Finding],
) -> Playlist | None:
    """Parse a successful playlist response or record a manifest finding."""
    if fetch_status != 200:
        return None
    try:
        text = body.decode("utf-8-sig")
        return parse_playlist(text)
    except (UnicodeDecodeError, PlaylistParseError) as error:
        findings.append(
            Finding(
                label,
                Severity.CRITICAL,
                Layer.MANIFEST,
                f"Playlist is malformed: {error}",
                {"url": url},
            )
        )
        return None


def _process_media_context(
    context: MediaContext,
    findings: list[Finding],
    commands: list[str],
    inspection_candidates: list[tuple[int, MediaContext, SegmentProbe]],
    timeout: float,
) -> None:
    """Check media metadata and sample its last three segments."""
    findings.extend(diagnose_playlist(context.playlist))
    probes = fetch_last_segments(
        context.url,
        context.playlist,
        declared_bandwidth_bps=context.bandwidth_bps,
        timeout=timeout,
    )
    findings.extend(diagnose_segments(probes))
    for probe in probes:
        commands.append(f"HTTP GET {probe.url} (Python requests)")
        if probe.fetch.status_code == 200 and probe.fetch.body:
            inspection_candidates.append(
                (context.bandwidth_bps or 0, context, probe)
            )


def run_diagnostics(
    url: str, ffprobe_path: str = "ffprobe", timeout: float = 10.0
) -> tuple[list[Finding], list[str]]:
    """Run playlist, variant, segment, media, and live checks for one URL."""
    findings: list[Finding] = []
    commands = [f"HTTP GET {url} (Python requests)"]
    initial_fetch = fetch_url(url, timeout)
    findings.extend(diagnose_fetch(initial_fetch, "Playlist fetch"))
    playlist = _parse_playlist_response(
        initial_fetch.status_code, initial_fetch.body, url, "Playlist parse", findings
    )
    if playlist is None:
        return findings, commands
    contexts: list[MediaContext] = []
    if playlist.kind == "master":
        findings.extend(diagnose_playlist(playlist))
        try:
            variant_probes = fetch_variant_playlists(url, playlist, timeout)
        except ValueError as error:
            findings.append(
                Finding(
                    "Master variants",
                    Severity.CRITICAL,
                    Layer.MANIFEST,
                    f"Master playlist contains an invalid variant URL: {error}",
                    {"url": url},
                )
            )
            variant_probes = []
        for variant_probe in variant_probes:
            label = f"Variant playlist ({variant_probe.variant.bandwidth} bps)"
            commands.append(f"HTTP GET {variant_probe.url} (Python requests)")
            findings.extend(diagnose_fetch(variant_probe.fetch, label))
            media_playlist = _parse_playlist_response(
                variant_probe.fetch.status_code,
                variant_probe.fetch.body,
                variant_probe.url,
                label,
                findings,
            )
            if media_playlist is None:
                continue
            if media_playlist.kind != "media":
                findings.append(
                    Finding(
                        label,
                        Severity.CRITICAL,
                        Layer.MANIFEST,
                        "Variant URI returned a master playlist instead of a media playlist",
                        {"url": variant_probe.url},
                    )
                )
                continue
            contexts.append(
                MediaContext(
                    variant_probe.url,
                    media_playlist,
                    variant_probe.variant.bandwidth,
                    variant_probe.variant.resolution,
                    variant_probe.variant.codecs,
                )
            )
    else:
        contexts.append(MediaContext(url, playlist, None, None, None))

    inspection_candidates: list[tuple[int, MediaContext, SegmentProbe]] = []
    for context in contexts:
        _process_media_context(context, findings, commands, inspection_candidates, timeout)

    if inspection_candidates:
        commands.append(
            "ffprobe -v error -show_streams -show_format <temporary segment file>"
        )
        _, selected_context, selected_segment = max(
            inspection_candidates, key=lambda candidate: candidate[0]
        )
        try:
            info = inspect_segment(
                selected_segment.fetch.body,
                selected_segment.url,
                ffprobe_path=ffprobe_path,
            )
        except MediaInspectionError as error:
            findings.append(
                Finding(
                    "Media inspection",
                    Severity.CRITICAL,
                    Layer.MEDIA_ENCODING,
                    "ffprobe could not inspect the sampled segment",
                    {"url": selected_segment.url, "error": str(error)},
                )
            )
        else:
            findings.extend(
                diagnose_media(
                    info,
                    selected_context.resolution,
                    selected_context.codecs,
                )
            )

    live_contexts = [
        context
        for context in contexts
        if not context.playlist.end_list
        and context.playlist.target_duration is not None
        and context.playlist.target_duration > 0
    ]
    if live_contexts:
        live_context = max(live_contexts, key=lambda item: item.bandwidth_bps or 0)
        live_result = check_live_freshness(
            live_context.url, live_context.playlist.target_duration, timeout
        )
        commands.append(
            f"HTTP GET {live_context.url} twice, one target duration apart (Python requests)"
        )
        findings.extend(diagnose_live(live_result))
    return findings, commands
