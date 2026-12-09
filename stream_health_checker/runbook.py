"""Load next steps from the Markdown operations runbook."""

from dataclasses import dataclass
from pathlib import Path

from .diagnosis import Finding, Layer, Severity


RUNBOOK_PATH = Path(__file__).resolve().parent.parent / "RUNBOOK.md"
FAILURE_TITLES = {
    "playlist_unreachable": "Playlist unreachable",
    "segment_404s": "Segment 404s",
    "slow_segments": "Slow segments",
    "stalled_live_playlist": "Stalled live playlist",
    "encoding_mismatch": "Encoding mismatch",
    "dns_failure": "DNS failure",
}


class RunbookError(RuntimeError):
    """Raised when a required runbook section is missing or incomplete."""


@dataclass(frozen=True)
class RunbookEntry:
    """Runbook guidance used in a ticket-style report."""

    title: str
    symptoms: str
    commands: tuple[str, ...]
    likely_cause: str
    suggested_next_step: str
    verification_steps: tuple[str, ...]
    escalation_criteria: str


def _section_blocks(text: str) -> dict[str, dict[str, list[str]]]:
    """Split Markdown sections into their third-level headings and lines."""
    sections: dict[str, dict[str, list[str]]] = {}
    section = None
    subsection = None
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            sections[section] = {}
            subsection = None
        elif line.startswith("### ") and section is not None:
            subsection = line[4:].strip().casefold()
            sections[section][subsection] = []
        elif section is not None and subsection is not None and line.strip():
            sections[section][subsection].append(line.strip())
    return sections


def _paragraph(lines: list[str]) -> str:
    """Join Markdown text lines into a readable single paragraph."""
    return " ".join(line.removeprefix("- ").strip() for line in lines)


def load_runbook(path: Path = RUNBOOK_PATH) -> dict[str, RunbookEntry]:
    """Read and validate the runbook sections needed by the diagnosis engine."""
    try:
        sections = _section_blocks(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise RunbookError(f"could not read runbook at {path}: {error}") from error

    entries = {}
    required = (
        "symptoms",
        "linux commands to verify manually",
        "likely cause",
        "suggested next step",
        "verify after fix",
        "escalation criteria",
    )
    for key, title in FAILURE_TITLES.items():
        section = sections.get(title)
        if section is None:
            raise RunbookError(f"runbook is missing section: {title}")
        missing = [name for name in required if not section.get(name)]
        if missing:
            raise RunbookError(f"runbook section {title} is missing: {', '.join(missing)}")
        entries[key] = RunbookEntry(
            title=title,
            symptoms=_paragraph(section["symptoms"]),
            commands=tuple(line.removeprefix("- ").strip() for line in section["linux commands to verify manually"]),
            likely_cause=_paragraph(section["likely cause"]),
            suggested_next_step=_paragraph(section["suggested next step"]),
            verification_steps=tuple(
                line.removeprefix("- ").strip()
                for line in section["verify after fix"]
            ),
            escalation_criteria=_paragraph(section["escalation criteria"]),
        )
    return entries


def failure_key_for(finding: Finding) -> str | None:
    """Choose the matching runbook section for a non-healthy finding."""
    if finding.severity == Severity.OK:
        return None
    if finding.layer == Layer.LIVE_INGEST:
        return "stalled_live_playlist"
    if finding.layer == Layer.MEDIA_ENCODING:
        return "encoding_mismatch"
    if finding.layer == Layer.NETWORK_DNS:
        if "dns" in finding.message.casefold():
            return "dns_failure"
        return "slow_segments" if finding.check.casefold().startswith("segment ") else "playlist_unreachable"
    if finding.layer == Layer.CDN_ORIGIN:
        if finding.check.casefold().startswith("segment "):
            status = finding.evidence.get("http_status")
            if isinstance(status, int) and status >= 400:
                return "segment_404s"
            return "slow_segments"
        return "playlist_unreachable"
    return "playlist_unreachable"


def entry_for_finding(
    finding: Finding, entries: dict[str, RunbookEntry]
) -> RunbookEntry | None:
    """Return runbook guidance for a finding, if it needs action."""
    key = failure_key_for(finding)
    if key is None:
        return None
    try:
        return entries[key]
    except KeyError as error:
        raise RunbookError(f"no runbook entry configured for {key}") from error
