"""Map stream probe results to severities and suspected support layers."""

import re
from dataclasses import dataclass
from enum import Enum

from .live import LiveFreshnessResult
from .media import MediaInfo
from .network import FetchResult, SegmentProbe
from .playlist import Playlist


class Severity(str, Enum):
    """Finding severity used by console and report output."""

    OK = "OK"
    WARN = "WARN"
    CRITICAL = "CRITICAL"


class Layer(str, Enum):
    """Suspected system layer for a finding."""

    NETWORK_DNS = "NETWORK/DNS"
    CDN_ORIGIN = "CDN/ORIGIN"
    MANIFEST = "MANIFEST"
    MEDIA_ENCODING = "MEDIA/ENCODING"
    LIVE_INGEST = "LIVE-INGEST"


@dataclass(frozen=True)
class Finding:
    """One actionable or successful result from a stream check."""

    check: str
    severity: Severity
    layer: Layer
    message: str
    evidence: dict[str, str | int | float | bool | None]

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable representation."""
        return {
            "check": self.check,
            "severity": self.severity.value,
            "layer": self.layer.value,
            "message": self.message,
            "evidence": self.evidence,
        }


def diagnose_fetch(
    fetch: FetchResult, check: str, timing: str = "total"
) -> list[Finding]:
    """Diagnose HTTP, DNS, connection, and response-time measurements."""
    findings = []
    evidence = {
        "url": fetch.url,
        "http_status": fetch.status_code,
        "content_type": fetch.content_type,
        "size_bytes": fetch.size_bytes,
        "dns_time_seconds": fetch.dns_time_seconds,
        "connect_time_seconds": fetch.connect_time_seconds,
        "http_time_seconds": fetch.http_time_seconds,
        "total_time_seconds": fetch.total_time_seconds,
    }
    if fetch.dns_error:
        findings.append(
            Finding(check, Severity.CRITICAL, Layer.NETWORK_DNS, "DNS lookup failed", {
                **evidence, "error": fetch.dns_error,
            })
        )
    if fetch.connect_error and not fetch.dns_error:
        findings.append(
            Finding(check, Severity.CRITICAL, Layer.NETWORK_DNS, "TCP connection failed", {
                **evidence, "error": fetch.connect_error,
            })
        )
    if fetch.request_error:
        findings.append(
            Finding(check, Severity.CRITICAL, Layer.NETWORK_DNS, "HTTP request failed", {
                **evidence, "error": fetch.request_error,
            })
        )
    if fetch.status_code is not None and fetch.status_code != 200:
        findings.append(
            Finding(
                check,
                Severity.CRITICAL if fetch.status_code >= 400 else Severity.WARN,
                Layer.CDN_ORIGIN,
                f"HTTP request returned status {fetch.status_code}",
                evidence,
            )
        )
    elif fetch.status_code is None and not fetch.request_error:
        findings.append(
            Finding(check, Severity.CRITICAL, Layer.NETWORK_DNS, "No HTTP response received", evidence)
        )

    elapsed = fetch.total_time_seconds if timing == "total" else fetch.http_time_seconds
    if elapsed > 5:
        findings.append(
            Finding(check, Severity.CRITICAL, Layer.NETWORK_DNS, "Response took over 5 seconds", {
                **evidence, "measured_time_seconds": elapsed,
            })
        )
    elif elapsed > 2:
        findings.append(
            Finding(check, Severity.WARN, Layer.NETWORK_DNS, "Response took over 2 seconds", {
                **evidence, "measured_time_seconds": elapsed,
            })
        )
    if not findings:
        findings.append(Finding(check, Severity.OK, Layer.NETWORK_DNS, "HTTP fetch succeeded", evidence))
    return findings


def diagnose_playlist(playlist: Playlist) -> list[Finding]:
    """Check media-playlist structure, duration, segment count, and type."""
    findings = [
        Finding(
            "Playlist type",
            Severity.OK,
            Layer.MANIFEST,
            "Playlist parsed as a " + ("master" if playlist.kind == "master" else
                                      ("VOD" if playlist.end_list else "live media")) + " playlist",
            {
                "kind": playlist.kind,
                "media_sequence": playlist.media_sequence,
                "segment_count": len(playlist.segments),
                "end_list": playlist.end_list,
            },
        )
    ]
    if playlist.kind == "master":
        if playlist.variants:
            findings.append(
                Finding("Master variants", Severity.OK, Layer.MANIFEST,
                        f"Found {len(playlist.variants)} variants",
                        {
                            "variant_count": len(playlist.variants),
                            "variants": [
                                {
                                    "uri": variant.uri,
                                    "bandwidth_bps": variant.bandwidth,
                                    "resolution": variant.resolution,
                                    "codecs": variant.codecs,
                                }
                                for variant in playlist.variants
                            ],
                        })
            )
        return findings

    if playlist.target_duration is None or playlist.target_duration <= 0:
        findings.append(
            Finding("Target duration", Severity.CRITICAL, Layer.MANIFEST,
                    "Media playlist has no valid target duration", {
                        "target_duration": playlist.target_duration,
                    })
        )
    else:
        findings.append(
            Finding("Target duration", Severity.OK, Layer.MANIFEST,
                    "Target duration is present", {
                        "target_duration": playlist.target_duration,
                    })
        )
    if not playlist.segments:
        findings.append(
            Finding("Segment count", Severity.CRITICAL, Layer.MANIFEST,
                    "Media playlist contains no segments", {"segment_count": 0})
        )
    else:
        findings.append(
            Finding("Segment count", Severity.OK, Layer.MANIFEST,
                    f"Found {len(playlist.segments)} segments", {
                        "segment_count": len(playlist.segments),
                        "media_sequence": playlist.media_sequence,
                    })
        )
    if playlist.target_duration and playlist.target_duration > 0:
        long_segments = [
            {"uri": segment.uri, "duration": segment.duration}
            for segment in playlist.segments
            if segment.duration > playlist.target_duration
        ]
        if long_segments:
            findings.append(
                Finding("Segment duration", Severity.WARN, Layer.MANIFEST,
                        "One or more segments exceed the target duration", {
                            "target_duration": playlist.target_duration,
                            "long_segments": long_segments,
                        })
            )
        else:
            findings.append(
                Finding("Segment duration", Severity.OK, Layer.MANIFEST,
                        "No segment exceeds the target duration", {
                            "target_duration": playlist.target_duration,
                        })
            )
    return findings


def diagnose_segments(probes: list[SegmentProbe]) -> list[Finding]:
    """Diagnose sampled segment fetches and compare their throughput to the variant."""
    findings = []
    for probe in probes:
        check = f"Segment {probe.segment.uri}"
        findings.extend(diagnose_fetch(probe.fetch, check, timing="http"))
        if probe.throughput_bps is None or probe.declared_bandwidth_bps is None:
            continue
        evidence = {
            "url": probe.url,
            "throughput_bps": probe.throughput_bps,
            "declared_bandwidth_bps": probe.declared_bandwidth_bps,
            "size_bytes": probe.fetch.size_bytes,
            "http_time_seconds": probe.fetch.http_time_seconds,
        }
        if probe.throughput_bps < probe.declared_bandwidth_bps:
            findings.append(
                Finding(check, Severity.WARN, Layer.CDN_ORIGIN,
                        "Segment throughput is below the variant's declared bandwidth", evidence)
            )
        else:
            findings.append(
                Finding(check, Severity.OK, Layer.CDN_ORIGIN,
                        "Segment throughput meets the declared bandwidth", evidence)
            )
    return findings


def _codec_family(declared_codec: str) -> str | None:
    """Map common HLS codec identifiers to ffprobe codec names."""
    prefix = declared_codec.strip().lower().split(".", 1)[0]
    return {
        "avc1": "h264",
        "avc3": "h264",
        "hvc1": "hevc",
        "hev1": "hevc",
        "vp09": "vp9",
        "av01": "av1",
        "mp4a": "aac",
        "ac-3": "ac3",
        "ec-3": "eac3",
    }.get(prefix)


def diagnose_media(
    info: MediaInfo,
    declared_resolution: str | None = None,
    declared_codecs: str | None = None,
) -> list[Finding]:
    """Check inspected stream presence and compare known declared media details."""
    findings = []
    if info.video_codec is None:
        findings.append(
            Finding("Video stream", Severity.CRITICAL, Layer.MEDIA_ENCODING,
                    "No video stream was found", {})
        )
    else:
        findings.append(
            Finding("Video stream", Severity.OK, Layer.MEDIA_ENCODING,
                    "Video stream was found", {
                        "codec": info.video_codec,
                        "profile": info.video_profile,
                        "width": info.width,
                        "height": info.height,
                        "frame_rate": info.frame_rate,
                        "bitrate_bps": info.bitrate_bps,
                    })
        )
    if info.audio_codec is None:
        findings.append(
            Finding("Audio stream", Severity.CRITICAL, Layer.MEDIA_ENCODING,
                    "No audio stream was found", {})
        )
    else:
        findings.append(
            Finding("Audio stream", Severity.OK, Layer.MEDIA_ENCODING,
                    "Audio stream was found", {
                        "codec": info.audio_codec,
                        "sample_rate": info.audio_sample_rate,
                        "channels": info.audio_channels,
                        "bitrate_bps": info.bitrate_bps,
                    })
        )

    if declared_resolution and info.width is not None and info.height is not None:
        match = re.fullmatch(r"(\d+)x(\d+)", declared_resolution)
        if not match:
            findings.append(
                Finding("Declared resolution", Severity.WARN, Layer.MANIFEST,
                        "Master playlist has an invalid RESOLUTION value", {
                            "declared_resolution": declared_resolution,
                        })
            )
        else:
            expected = (int(match.group(1)), int(match.group(2)))
            actual = (info.width, info.height)
            mismatch = expected != actual
            findings.append(
                Finding(
                    "Resolution match",
                    Severity.WARN if mismatch else Severity.OK,
                    Layer.MEDIA_ENCODING,
                    "Declared and inspected resolutions differ" if mismatch else
                    "Declared and inspected resolutions match",
                    {"declared_resolution": declared_resolution, "actual_resolution": f"{info.width}x{info.height}"},
                )
            )

    if declared_codecs:
        actual_codecs = {
            "video": info.video_codec.lower() if info.video_codec else None,
            "audio": info.audio_codec.lower() if info.audio_codec else None,
        }
        for declared in declared_codecs.split(","):
            family = _codec_family(declared)
            if family is None:
                continue
            stream_type = "audio" if family in {"aac", "ac3", "eac3"} else "video"
            actual = actual_codecs[stream_type]
            if actual is None:
                continue
            mismatch = actual != family
            findings.append(
                Finding(
                    "Codec match",
                    Severity.WARN if mismatch else Severity.OK,
                    Layer.MEDIA_ENCODING,
                    f"Declared {stream_type} codec differs from inspected codec" if mismatch else
                    f"Declared {stream_type} codec matches inspected codec",
                    {"declared_codec": declared.strip(), "actual_codec": actual},
                )
            )
    return findings


def diagnose_live(result: LiveFreshnessResult) -> list[Finding]:
    """Map live sequence snapshots to playlist and ingest findings."""
    findings = diagnose_fetch(result.first_fetch, "Live playlist fetch")
    if result.second_fetch is not None:
        findings.extend(diagnose_fetch(result.second_fetch, "Live playlist re-fetch"))
    if result.error:
        network_failure = any(
            fetch is not None
            and (fetch.request_error or fetch.status_code != 200)
            for fetch in (result.first_fetch, result.second_fetch)
        )
        if not network_failure:
            findings.append(
                Finding("Live freshness", Severity.CRITICAL, Layer.MANIFEST,
                        result.error, {
                            "first_sequence": result.first_sequence,
                            "second_sequence": result.second_sequence,
                        })
            )
    elif result.stalled:
        findings.append(
            Finding("Live freshness", Severity.CRITICAL, Layer.LIVE_INGEST,
                    "Stalled live playlist: media sequence did not advance", {
                        "first_sequence": result.first_sequence,
                        "second_sequence": result.second_sequence,
                        "wait_seconds": result.wait_seconds,
                    })
        )
    elif result.stalled is False:
        findings.append(
            Finding("Live freshness", Severity.OK, Layer.LIVE_INGEST,
                    "Live media sequence advanced", {
                        "first_sequence": result.first_sequence,
                        "second_sequence": result.second_sequence,
                        "wait_seconds": result.wait_seconds,
                    })
        )
    return findings
