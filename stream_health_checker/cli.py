"""Command-line entry point for the stream health checker."""

import argparse
import importlib.util
import shutil
import sys
from urllib.parse import urlsplit


class UsageArgumentParser(argparse.ArgumentParser):
    """Argument parser that uses the checker's usage-error exit code."""

    def error(self, message: str) -> None:
        """Print an argument error and exit with code 3."""
        self.print_usage(sys.stderr)
        self.exit(3, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    """Create the command-line argument parser."""
    parser = UsageArgumentParser(
        description="Diagnose the health of an HTTP Live Streaming (HLS) stream."
    )
    parser.add_argument("url", help="HTTP or HTTPS URL of an HLS playlist")
    parser.add_argument("--case-id", help="Support case identifier")
    parser.add_argument("--symptom", help="Customer-reported playback symptom")
    parser.add_argument("--impact", help="Reported viewer or business impact")
    parser.add_argument("--region", help="Affected viewer region")
    parser.add_argument("--player", help="Affected player or device")
    parser.add_argument(
        "--first-seen-utc", help="When the issue was first observed, in UTC"
    )
    parser.add_argument(
        "--next-update-utc", help="When the next customer update is due, in UTC"
    )
    return parser


def is_http_url(value: str) -> bool:
    """Return whether a value has an HTTP(S) scheme and a hostname."""
    try:
        parsed_url = urlsplit(value)
        parsed_url.port
    except ValueError:
        return False
    return parsed_url.scheme in {"http", "https"} and bool(parsed_url.hostname)


def main(argv: list[str] | None = None) -> int:
    """Validate dependencies, run the checks, and write both reports."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if not is_http_url(args.url):
        print("error: URL must use http:// or https:// and include a hostname", file=sys.stderr)
        return 3

    if importlib.util.find_spec("requests") is None:
        print("error: missing Python dependency 'requests'; install requirements.txt", file=sys.stderr)
        return 3
    ffprobe_path = shutil.which("ffprobe")
    if ffprobe_path is None:
        print("error: missing dependency 'ffprobe'; install FFmpeg", file=sys.stderr)
        return 3

    from .checker import run_diagnostics
    from .reports import (
        SupportContext,
        exit_code_for_findings,
        print_console_summary,
        write_reports,
    )
    from .runbook import RunbookError

    try:
        findings, commands = run_diagnostics(args.url, ffprobe_path=ffprobe_path)
        print_console_summary(findings)
        context_values = (
            args.case_id,
            args.symptom,
            args.impact,
            args.region,
            args.player,
            args.first_seen_utc,
            args.next_update_utc,
        )
        support_context = (
            SupportContext(*context_values)
            if any(value is not None for value in context_values)
            else None
        )
        markdown_path, json_path = write_reports(
            args.url, findings, commands, support_context=support_context
        )
    except (OSError, RunbookError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 3

    print(f"Reports written: {markdown_path}, {json_path}")
    return exit_code_for_findings(findings)
