"""Inspect a downloaded media segment with ffprobe."""

import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from urllib.parse import urlsplit


class MediaInspectionError(RuntimeError):
    """Raised when ffprobe cannot inspect a segment."""


@dataclass(frozen=True)
class MediaInfo:
    """Codec and format details reported by ffprobe."""

    video_codec: str | None
    video_profile: str | None
    width: int | None
    height: int | None
    frame_rate: float | None
    audio_codec: str | None
    audio_sample_rate: int | None
    audio_channels: int | None
    bitrate_bps: int | None


def _optional_int(value: object) -> int | None:
    """Convert an ffprobe field to an integer when it is present and valid."""
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _frame_rate(value: object) -> float | None:
    """Convert an ffprobe frame-rate fraction to a number."""
    if value is None:
        return None
    try:
        return float(Fraction(str(value)))
    except (ValueError, ZeroDivisionError):
        return None


def inspect_segment(
    body: bytes, segment_url: str, ffprobe_path: str = "ffprobe", timeout: float = 15.0
) -> MediaInfo:
    """Write segment bytes temporarily and extract its first audio/video streams."""
    if not body:
        raise MediaInspectionError("segment is empty")
    suffix = Path(urlsplit(segment_url).path).suffix or ".ts"
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as segment_file:
            segment_file.write(body)
            temp_path = segment_file.name
        command = [
            ffprobe_path, "-v", "error", "-show_streams", "-show_format",
            "-of", "json", temp_path,
        ]
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, timeout=timeout, check=False
            )
        except FileNotFoundError as error:
            raise MediaInspectionError(f"ffprobe executable not found: {ffprobe_path}") from error
        except subprocess.TimeoutExpired as error:
            raise MediaInspectionError(f"ffprobe timed out after {timeout} seconds") from error
        if result.returncode != 0:
            detail = result.stderr.strip() or "no error details"
            raise MediaInspectionError(f"ffprobe failed: {detail}")
        try:
            data = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise MediaInspectionError("ffprobe returned invalid JSON") from error
        if not isinstance(data, dict):
            raise MediaInspectionError("ffprobe returned an unexpected JSON structure")
    finally:
        if temp_path is not None:
            os.unlink(temp_path)

    streams = data.get("streams", [])
    video = next((stream for stream in streams if stream.get("codec_type") == "video"), {})
    audio = next((stream for stream in streams if stream.get("codec_type") == "audio"), {})
    format_info = data.get("format", {})
    bitrate = _optional_int(format_info.get("bit_rate")) or _optional_int(video.get("bit_rate"))
    return MediaInfo(
        video_codec=video.get("codec_name"),
        video_profile=video.get("profile"),
        width=_optional_int(video.get("width")),
        height=_optional_int(video.get("height")),
        frame_rate=_frame_rate(video.get("avg_frame_rate") or video.get("r_frame_rate")),
        audio_codec=audio.get("codec_name"),
        audio_sample_rate=_optional_int(audio.get("sample_rate")),
        audio_channels=_optional_int(audio.get("channels")),
        bitrate_bps=bitrate,
    )
