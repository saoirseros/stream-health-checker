"""Serve lab files after a fixed delay to demonstrate slow downloads."""

import argparse
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class DelayedHandler(SimpleHTTPRequestHandler):
    """Wait before serving each request."""

    def __init__(self, *args, delay: float, **kwargs):
        self.delay = delay
        super().__init__(*args, **kwargs)

    def do_GET(self) -> None:
        """Delay a GET response before using the standard file server."""
        time.sleep(self.delay)
        super().do_GET()

    def do_HEAD(self) -> None:
        """Delay a HEAD response before using the standard file server."""
        time.sleep(self.delay)
        super().do_HEAD()


def main() -> None:
    """Start the delayed local file server."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--delay", type=float, default=3.0)
    args = parser.parse_args()
    handler = partial(DelayedHandler, directory=args.directory, delay=args.delay)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
