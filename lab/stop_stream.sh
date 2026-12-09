#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
STREAM_DIR=""
if [[ -f "$SCRIPT_DIR/stream_dir" ]]; then
  STREAM_DIR="$(cat "$SCRIPT_DIR/stream_dir")"
fi

stop_recorded_process() {
  local pid_file="$1"
  local expected="$2"
  if [[ ! -f "$pid_file" ]]; then
    return
  fi
  local pid
  pid="$(cat "$pid_file")"
  local process_args
  process_args="$(ps -p "$pid" -o args= 2>/dev/null || true)"
  if [[ -n "$process_args" && "$process_args" == *"$expected"* ]]; then
    kill "$pid" 2>/dev/null || true
  fi
  rm -f -- "$pid_file"
}

if [[ -n "$STREAM_DIR" ]]; then
  stop_recorded_process "$SCRIPT_DIR/ffmpeg.pid" "$STREAM_DIR/live.m3u8"
  stop_recorded_process "$SCRIPT_DIR/http.pid" "$STREAM_DIR"
fi

if [[ -f "$SCRIPT_DIR/live.m3u8.backup" && -n "$STREAM_DIR" ]]; then
  cp -- "$SCRIPT_DIR/live.m3u8.backup" "$STREAM_DIR/live.m3u8"
  rm -f -- "$SCRIPT_DIR/live.m3u8.backup"
fi

echo "Stopped recorded lab processes and restored any backed-up playlist."
