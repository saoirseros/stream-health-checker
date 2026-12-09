"""Tests for CLI validation, dependency errors, and result exit codes."""

from pathlib import Path

from stream_health_checker import cli, checker, reports
from stream_health_checker.diagnosis import Finding, Layer, Severity


def test_invalid_url_returns_usage_dependency_code(capsys) -> None:
    result = cli.main(["ftp://example.test/stream.m3u8"])

    assert result == 3
    assert "http:// or https://" in capsys.readouterr().err


def test_missing_requests_dependency_returns_code_three(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli.importlib.util, "find_spec", lambda name: None)

    result = cli.main(["https://example.test/stream.m3u8"])

    assert result == 3
    assert "missing Python dependency 'requests'" in capsys.readouterr().err


def test_missing_ffprobe_dependency_returns_code_three(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)

    result = cli.main(["https://example.test/stream.m3u8"])

    assert result == 3
    assert "missing dependency 'ffprobe'" in capsys.readouterr().err


def test_main_runs_checks_writes_reports_and_returns_warning_code(monkeypatch, tmp_path) -> None:
    from stream_health_checker.reports import SupportContext

    finding = Finding(
        "Playlist fetch",
        Severity.WARN,
        Layer.NETWORK_DNS,
        "Response took over 2 seconds",
        {"total_time_seconds": 2.5},
    )
    monkeypatch.setattr(cli.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(cli.shutil, "which", lambda name: "ffprobe")
    monkeypatch.setattr(checker, "run_diagnostics", lambda url, ffprobe_path: ([finding], []))
    monkeypatch.setattr(reports, "print_console_summary", lambda findings: None)
    captured = {}

    def fake_write_reports(url, findings, commands, support_context=None):
        captured["support_context"] = support_context
        return Path(tmp_path) / "report.md", Path(tmp_path) / "report.json"

    monkeypatch.setattr(
        reports,
        "write_reports",
        fake_write_reports,
    )

    result = cli.main(
        [
            "https://example.test/stream.m3u8",
            "--case-id",
            "INC-123",
            "--symptom",
            "Playback buffers",
            "--region",
            "us-west",
            "--next-update-utc",
            "2026-12-09T18:30:00Z",
        ]
    )

    assert result == 1
    assert captured["support_context"] == SupportContext(
        case_id="INC-123",
        symptom="Playback buffers",
        region="us-west",
        next_update_utc="2026-12-09T18:30:00Z",
    )
