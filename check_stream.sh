#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: check_stream.sh <url> [support context options]" >&2
  exit 3
fi

for dependency in python3 ffprobe curl; do
  if ! command -v "$dependency" >/dev/null 2>&1; then
    echo "error: required dependency '$dependency' was not found" >&2
    exit 3
  fi
done

if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "error: Python 3.10 or newer is required" >&2
  exit 3
fi

if ! python3 -c 'import requests' >/dev/null 2>&1; then
  echo "error: Python dependency 'requests' is missing; install requirements.txt" >&2
  exit 3
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$SCRIPT_DIR"
export PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m stream_health_checker "$@"
