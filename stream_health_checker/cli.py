"""Command-line entry point for the stream health checker."""

import argparse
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
    return parser


def is_http_url(value: str) -> bool:
    """Return whether a value has an HTTP(S) scheme and a hostname."""
    parsed_url = urlsplit(value)
    return parsed_url.scheme in {"http", "https"} and bool(parsed_url.hostname)


def main(argv: list[str] | None = None) -> int:
    """Validate CLI arguments and report that diagnostics are not wired yet."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if not is_http_url(args.url):
        print("error: URL must use http:// or https:// and include a hostname", file=sys.stderr)
        return 3

    print("error: stream diagnostics are not available yet", file=sys.stderr)
    return 3
