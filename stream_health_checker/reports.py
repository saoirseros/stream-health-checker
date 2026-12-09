"""Render console summaries and ticket-style Markdown/JSON reports."""

import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TextIO

from .diagnosis import Finding, Severity
from .runbook import RunbookEntry, entry_for_finding, load_runbook


SEVERITY_ORDER = {Severity.OK: 0, Severity.WARN: 1, Severity.CRITICAL: 2}
EXIT_CODES = {Severity.OK: 0, Severity.WARN: 1, Severity.CRITICAL: 2}
COLORS = {Severity.OK: "\033[32m", Severity.WARN: "\033[33m", Severity.CRITICAL: "\033[31m"}


@dataclass(frozen=True)
class SupportContext:
    """Optional case details supplied by the support engineer."""

    case_id: str | None = None
    symptom: str | None = None
    impact: str | None = None
    region: str | None = None
    player: str | None = None
    first_seen_utc: str | None = None
    next_update_utc: str | None = None


def overall_severity(findings: list[Finding]) -> Severity:
    """Return the highest severity in a run, treating an empty run as healthy."""
    return max((finding.severity for finding in findings), key=SEVERITY_ORDER.get, default=Severity.OK)


def exit_code_for_findings(findings: list[Finding]) -> int:
    """Translate the overall finding severity to the documented exit code."""
    return EXIT_CODES[overall_severity(findings)]


def print_console_summary(
    findings: list[Finding], stream: TextIO | None = None, color: bool | None = None
) -> None:
    """Print one concise pass/warn/fail line per check."""
    output = stream or sys.stdout
    use_color = output.isatty() if color is None else color
    by_check: dict[str, Severity] = {}
    for finding in findings:
        current = by_check.get(finding.check, Severity.OK)
        if SEVERITY_ORDER[finding.severity] > SEVERITY_ORDER[current]:
            by_check[finding.check] = finding.severity

    for check, severity in by_check.items():
        label = {
            Severity.OK: "PASS",
            Severity.WARN: "WARN",
            Severity.CRITICAL: "FAIL",
        }[severity]
        if use_color:
            label = f"{COLORS[severity]}{label}\033[0m"
        print(f"[{label}] {check}", file=output)
    result = overall_severity(findings)
    print(f"Overall: {result.value} (exit {EXIT_CODES[result]})", file=output)


def _impact(severity: Severity) -> str:
    """Describe likely viewer impact at the run's highest severity."""
    return {
        Severity.OK: "No stream health problems were detected by these checks.",
        Severity.WARN: "Some viewers may experience degraded playback or quality.",
        Severity.CRITICAL: "Viewers may be unable to play the stream or may experience a major interruption.",
    }[severity]


def _finding_records(
    findings: list[Finding], entries: dict[str, RunbookEntry]
) -> list[dict[str, object]]:
    """Add runbook-derived next steps to the structured findings."""
    records = []
    for finding in findings:
        record = finding.to_dict()
        entry = entry_for_finding(finding, entries)
        if entry is not None:
            record["suggested_next_step"] = entry.suggested_next_step
            record["verification_steps"] = list(entry.verification_steps)
            record["escalation_criteria"] = entry.escalation_criteria
            record["runbook_section"] = entry.title
        records.append(record)
    return records


def _provided_context(context: SupportContext | None) -> dict[str, str]:
    """Return only the case fields the engineer supplied."""
    if context is None:
        return {}
    return {
        key: value
        for key, value in asdict(context).items()
        if value is not None
    }


def _applicable_entries(
    findings: list[Finding], entries: dict[str, RunbookEntry]
) -> list[RunbookEntry]:
    """Return each relevant runbook section once, in finding order."""
    applicable = []
    seen_titles = set()
    for finding in findings:
        if finding.severity == Severity.OK:
            continue
        entry = entry_for_finding(finding, entries)
        if entry is not None and entry.title not in seen_titles:
            applicable.append(entry)
            seen_titles.add(entry.title)
    return applicable


def _customer_update_draft(
    findings: list[Finding], context: SupportContext | None
) -> str:
    """Draft a concise, non-technical status update without claiming resolution."""
    severity = overall_severity(findings)
    if severity == Severity.OK:
        message = (
            "The automated checks did not detect a stream-health problem. "
            "This does not rule out an issue limited to a particular player or network; "
            "we can investigate further if playback problems continue."
        )
    elif severity == Severity.WARN:
        message = (
            "The automated checks detected a potential playback issue. "
            "We are reviewing the results and investigating the delivery path."
        )
    else:
        message = (
            "The automated checks detected a critical stream-health issue that may "
            "interrupt playback. We are investigating with the relevant technical team."
        )

    if context is not None and context.case_id:
        message = f"Case {context.case_id}: {message}"
    if context is not None and context.next_update_utc:
        message += f" We plan to provide another update by {context.next_update_utc}."
    else:
        message += " We will share another update when we have more information."
    return message


def _internal_handoff(
    findings: list[Finding],
    entries: dict[str, RunbookEntry],
    context: SupportContext | None,
) -> dict[str, object]:
    """Assemble a structured handoff with findings and runbook-owned actions."""
    actionable = [finding for finding in findings if finding.severity != Severity.OK]
    guidance = _applicable_entries(findings, entries)
    return {
        "status": overall_severity(findings).value,
        "impact": _impact(overall_severity(findings)),
        "reported_context": _provided_context(context),
        "key_findings": [
            {
                "check": finding.check,
                "severity": finding.severity.value,
                "layer": finding.layer.value,
                "message": finding.message,
            }
            for finding in actionable
        ],
        "next_actions": [
            {"runbook_section": entry.title, "action": entry.suggested_next_step}
            for entry in guidance
        ],
        "verify_after_fix": [
            {
                "runbook_section": entry.title,
                "steps": list(entry.verification_steps),
            }
            for entry in guidance
        ],
        "escalation_criteria": [
            {"runbook_section": entry.title, "criteria": entry.escalation_criteria}
            for entry in guidance
        ],
    }


def _markdown_report(
    url: str,
    timestamp: str,
    findings: list[Finding],
    records: list[dict[str, object]],
    commands_used: list[str],
    entries: dict[str, RunbookEntry],
    support_context: SupportContext | None,
    customer_update: str,
    handoff: dict[str, object],
) -> str:
    """Build the human-readable ticket-style report."""
    severity = overall_severity(findings)
    counts = Counter(finding.severity.value for finding in findings)
    lines = [
        "# Stream Health Check Report",
        "",
        "## Summary",
        f"- **URL:** `{url}`",
        f"- **Generated:** {timestamp}",
        f"- **Result:** {severity.value} (exit {EXIT_CODES[severity]})",
        f"- **Findings:** {counts.get('CRITICAL', 0)} critical, {counts.get('WARN', 0)} warnings, {counts.get('OK', 0)} OK",
    ]
    context_labels = {
        "case_id": "Case ID",
        "symptom": "Reported symptom",
        "impact": "Reported impact",
        "region": "Affected region",
        "player": "Player/device",
        "first_seen_utc": "First observed (UTC)",
        "next_update_utc": "Next update due (UTC)",
    }
    context_values = _provided_context(support_context)
    lines.extend(["", "## Incident Context"])
    if context_values:
        lines.extend(
            f"- **{context_labels[key]}:** {value}"
            for key, value in context_values.items()
        )
    else:
        lines.append("- No support case context was provided.")
    lines.extend(
        [
            "",
            "## Customer Update (Draft)",
            customer_update,
            "",
            "## Impact",
        _impact(severity),
        "",
        "## Evidence",
        "### Commands used",
        ]
    )
    lines.extend(f"- `{command}`" for command in commands_used)
    if not commands_used:
        lines.append("- No external shell commands were run.")
    lines.extend(["", "### Measurements"])
    for record in records:
        evidence = json.dumps(record["evidence"], sort_keys=True)
        lines.extend(
            [
                f"- **{record['severity']} — {record['check']}** ({record['layer']}): {record['message']}",
                f"  - Raw evidence: `{evidence}`",
            ]
        )
    layers = sorted({finding.layer.value for finding in findings if finding.severity != Severity.OK})
    lines.extend(["", "## Suspected Layer"])
    lines.extend(f"- {layer}" for layer in layers)
    if not layers:
        lines.append("- No suspected layer; all checks passed.")
    lines.extend(["", "## Internal Handoff"])
    lines.append(f"- **Current status:** {handoff['status']}")
    lines.append(f"- **Likely impact:** {handoff['impact']}")
    key_findings = handoff["key_findings"]
    if key_findings:
        lines.append("- **Key findings:**")
        lines.extend(
            f"  - {finding['severity']} — {finding['check']} ({finding['layer']}): {finding['message']}"
            for finding in key_findings
        )
    else:
        lines.append("- **Key findings:** No unhealthy findings were reported.")
    lines.extend(["", "## Suggested Next Step"])
    actionable = [(finding, entry_for_finding(finding, entries)) for finding in findings]
    for finding, entry in actionable:
        if entry is not None:
            lines.append(f"- **{finding.check}** — {entry.suggested_next_step} (from *{entry.title}*).")
    if not any(entry is not None for _, entry in actionable):
        lines.append("- No failure-specific next step is indicated by the current findings.")
    lines.extend(["", "## Verify After Fix"])
    guidance = _applicable_entries(findings, entries)
    for entry in guidance:
        lines.extend(
            f"- **{entry.title}:** {step}" for step in entry.verification_steps
        )
    if not guidance:
        lines.append("- No recovery verification is needed based on the current findings.")
    lines.extend(["", "## Escalate To / When"])
    escalations = {
        entry.title: entry.escalation_criteria
        for _, entry in actionable
        if entry is not None
    }
    if escalations:
        lines.extend(f"- **{title}:** {criteria}" for title, criteria in escalations.items())
    else:
        lines.append("- No escalation is indicated by the current findings.")
    return "\n".join(lines) + "\n"


def write_reports(
    url: str,
    findings: list[Finding],
    commands_used: list[str] | None = None,
    report_dir: Path = Path("reports"),
    runbook_entries: dict[str, RunbookEntry] | None = None,
    support_context: SupportContext | None = None,
) -> tuple[Path, Path]:
    """Write matching timestamped Markdown and JSON reports."""
    entries = runbook_entries or load_runbook()
    generated = datetime.now(timezone.utc)
    timestamp = generated.isoformat()
    filename_stamp = generated.strftime("%Y%m%dT%H%M%S.%fZ")
    commands = commands_used or []
    records = _finding_records(findings, entries)
    severity = overall_severity(findings)
    customer_update = _customer_update_draft(findings, support_context)
    handoff = _internal_handoff(findings, entries, support_context)
    report_data = {
        "url": url,
        "generated_at": timestamp,
        "summary": {
            "severity": severity.value,
            "exit_code": EXIT_CODES[severity],
            "impact": _impact(severity),
            "counts": dict(Counter(finding.severity.value for finding in findings)),
        },
        "commands_used": commands,
        "support_context": _provided_context(support_context),
        "customer_update_draft": customer_update,
        "internal_handoff": handoff,
        "findings": records,
    }
    report_dir.mkdir(parents=True, exist_ok=True)
    markdown_path = report_dir / f"{filename_stamp}.md"
    json_path = report_dir / f"{filename_stamp}.json"
    markdown_path.write_text(
        _markdown_report(
            url,
            timestamp,
            findings,
            records,
            commands,
            entries,
            support_context,
            customer_update,
            handoff,
        ),
        encoding="utf-8",
    )
    json_path.write_text(
        json.dumps(report_data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return markdown_path, json_path
