"""Tests for runbook-backed console and report output."""

import json
from io import StringIO

from stream_health_checker.diagnosis import Finding, Layer, Severity
from stream_health_checker.reports import (
    SupportContext,
    exit_code_for_findings,
    print_console_summary,
    write_reports,
)
from stream_health_checker.runbook import entry_for_finding, load_runbook


def test_runbook_has_all_failure_types_and_drives_suggestions() -> None:
    entries = load_runbook()

    assert set(entries) == {
        "playlist_unreachable",
        "segment_404s",
        "slow_segments",
        "stalled_live_playlist",
        "encoding_mismatch",
        "dns_failure",
    }
    finding = Finding(
        "Playlist fetch",
        Severity.CRITICAL,
        Layer.NETWORK_DNS,
        "DNS lookup failed",
        {},
    )

    entry = entry_for_finding(finding, entries)

    assert entry is not None
    assert entry.title == "DNS failure"
    assert entry.suggested_next_step.startswith("Compare answers")
    assert entry.verification_steps
    assert entry.escalation_criteria
    assert entry.commands


def test_segment_http_errors_use_segment_error_runbook() -> None:
    finding = Finding(
        "Segment segment1.ts",
        Severity.CRITICAL,
        Layer.CDN_ORIGIN,
        "HTTP request returned status 503",
        {"http_status": 503},
    )

    entry = entry_for_finding(finding, load_runbook())

    assert entry is not None
    assert entry.title == "Segment 404s"


def test_reports_include_same_findings_runbook_guidance_and_commands(tmp_path) -> None:
    finding = Finding(
        "Segment segment1.ts",
        Severity.WARN,
        Layer.CDN_ORIGIN,
        "Segment throughput is below the variant's declared bandwidth",
        {"http_status": 200, "throughput_bps": 500_000},
    )

    markdown_path, json_path = write_reports(
        "https://cdn.test/master.m3u8",
        [finding],
        commands_used=["curl -I https://cdn.test/segment1.ts"],
        report_dir=tmp_path,
    )

    markdown = markdown_path.read_text(encoding="utf-8")
    report = json.loads(json_path.read_text(encoding="utf-8"))
    assert markdown_path.stem == json_path.stem
    for heading in (
        "Summary",
        "Impact",
        "Evidence",
        "Suspected Layer",
        "Suggested Next Step",
        "Escalate To / When",
    ):
        assert f"## {heading}" in markdown
    assert "curl -I https://cdn.test/segment1.ts" in markdown
    assert "from *Slow segments*" in markdown
    assert report["findings"][0]["suggested_next_step"].startswith("Compare segment timing")
    assert report["findings"][0]["runbook_section"] == "Slow segments"
    assert report["commands_used"] == ["curl -I https://cdn.test/segment1.ts"]


def test_reports_include_case_context_customer_draft_and_recovery_handoff(tmp_path) -> None:
    finding = Finding(
        "Segment segment1.ts",
        Severity.CRITICAL,
        Layer.CDN_ORIGIN,
        "HTTP request returned status 404",
        {"http_status": 404},
    )
    context = SupportContext(
        case_id="INC-123",
        symptom="Playback stops after a short time",
        impact="Viewers in one region are affected",
        region="us-west",
        player="Web player",
        first_seen_utc="2026-12-09T18:00:00Z",
        next_update_utc="2026-12-09T18:30:00Z",
    )

    markdown_path, json_path = write_reports(
        "https://cdn.test/master.m3u8",
        [finding],
        report_dir=tmp_path,
        support_context=context,
    )

    markdown = markdown_path.read_text(encoding="utf-8")
    report = json.loads(json_path.read_text(encoding="utf-8"))
    assert "## Customer Update (Draft)" in markdown
    assert "Case INC-123:" in markdown
    assert "## Internal Handoff" in markdown
    assert "## Verify After Fix" in markdown
    assert "returns HTTP 200" in markdown
    assert report["support_context"]["region"] == "us-west"
    assert "by 2026-12-09T18:30:00Z" in report["customer_update_draft"]
    handoff = report["internal_handoff"]
    assert handoff["key_findings"][0]["layer"] == "CDN/ORIGIN"
    assert handoff["next_actions"][0]["runbook_section"] == "Segment 404s"
    assert handoff["verify_after_fix"][0]["steps"]
    assert handoff["escalation_criteria"][0]["criteria"]


def test_console_summary_groups_checks_and_uses_colors_when_enabled() -> None:
    findings = [
        Finding("Playlist fetch", Severity.OK, Layer.NETWORK_DNS, "ok", {}),
        Finding("Playlist fetch", Severity.WARN, Layer.NETWORK_DNS, "slow", {}),
        Finding("Audio stream", Severity.CRITICAL, Layer.MEDIA_ENCODING, "missing", {}),
    ]
    output = StringIO()

    print_console_summary(findings, stream=output, color=True)

    text = output.getvalue()
    assert text.count("Playlist fetch") == 1
    assert "\033[33mWARN\033[0m" in text
    assert "\033[31mFAIL\033[0m" in text
    assert "Overall: CRITICAL (exit 2)" in text
    assert exit_code_for_findings(findings) == 2
