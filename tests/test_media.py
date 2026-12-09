"""Tests for parsing ffprobe output without requiring an ffprobe installation."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from stream_health_checker import media
from stream_health_checker.media import MediaInspectionError


def test_inspects_video_and_audio_stream_fields(monkeypatch) -> None:
    output = {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "profile": "High",
                "width": 1920,
                "height": 1080,
                "avg_frame_rate": "30000/1001",
                "bit_rate": "2000000",
            },
            {
                "codec_type": "audio",
                "codec_name": "aac",
                "sample_rate": "48000",
                "channels": 2,
            },
        ],
        "format": {"bit_rate": "2200000"},
    }
    command_used = []

    def fake_run(command, **kwargs):
        command_used.extend(command)
        return SimpleNamespace(returncode=0, stdout=json.dumps(output), stderr="")

    monkeypatch.setattr(media.subprocess, "run", fake_run)

    info = media.inspect_segment(b"segment bytes", "https://cdn.test/segment.ts")

    assert info.video_codec == "h264"
    assert info.video_profile == "High"
    assert (info.width, info.height) == (1920, 1080)
    assert info.frame_rate == pytest.approx(29.97, rel=0.001)
    assert (info.audio_codec, info.audio_sample_rate, info.audio_channels) == (
        "aac",
        48000,
        2,
    )
    assert info.bitrate_bps == 2_200_000
    assert command_used[:2] == ["ffprobe", "-v"]
    assert not Path(command_used[-1]).exists()


def test_reports_missing_ffprobe(monkeypatch) -> None:
    def missing_binary(*args, **kwargs):
        raise FileNotFoundError("ffprobe")

    monkeypatch.setattr(media.subprocess, "run", missing_binary)

    with pytest.raises(MediaInspectionError, match="ffprobe executable not found"):
        media.inspect_segment(b"segment bytes", "https://cdn.test/segment.ts")
