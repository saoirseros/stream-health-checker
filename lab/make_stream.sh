#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
STREAM_DIR="${STREAM_DIR:-$SCRIPT_DIR/stream}"
PORT="${PORT:-8000}"
FFMPEG_PID_FILE="$SCRIPT_DIR/ffmpeg.pid"
HTTP_PID_FILE="$SCRIPT_DIR/http.pid"
FFMPEG_PID=""
HTTP_PID=""

cleanup_on_failure() {
  local exit_code=$?
  if [[ $exit_code -ne 0 ]]; then
    if [[ -n "$HTTP_PID" ]]; then
      kill "$HTTP_PID" 2>/dev/null || true
      rm -f -- "$HTTP_PID_FILE"
    fi
    if [[ -n "$FFMPEG_PID" ]]; then
      kill "$FFMPEG_PID" 2>/dev/null || true
      rm -f -- "$FFMPEG_PID_FILE"
    fi
  fi
}
trap cleanup_on_failure EXIT

for dependency in ffmpeg python3 curl; do
  if ! command -v "$dependency" >/dev/null 2>&1; then
    echo "error: required lab dependency '$dependency' was not found" >&2
    exit 1
  fi
done

for pid_file in "$FFMPEG_PID_FILE" "$HTTP_PID_FILE"; do
  if [[ -f "$pid_file" ]]; then
    old_pid="$(cat "$pid_file")"
    if kill -0 "$old_pid" 2>/dev/null; then
      echo "error: lab process $old_pid is already running; use stop_stream.sh first" >&2
      exit 1
    fi
    rm -f -- "$pid_file"
  fi
done

mkdir -p -- "$STREAM_DIR"
printf '%s\n' "$STREAM_DIR" > "$SCRIPT_DIR/stream_dir"
printf '%s\n' "$PORT" > "$SCRIPT_DIR/port"

ffmpeg \
  -re -f lavfi -i "testsrc=size=640x360:rate=25" \
  -re -f lavfi -i "sine=frequency=1000:sample_rate=48000" \
  -c:v libx264 -preset ultrafast -tune zerolatency -pix_fmt yuv420p \
  -g 50 -sc_threshold 0 -c:a aac -b:a 128k \
  -f hls -hls_time 2 -hls_list_size 5 \
  -hls_flags delete_segments+append_list \
  -hls_segment_filename "$STREAM_DIR/segment_%03d.ts" \
  "$STREAM_DIR/live.m3u8" > "$SCRIPT_DIR/ffmpeg.log" 2>&1 &
FFMPEG_PID=$!
printf '%s\n' "$FFMPEG_PID" > "$FFMPEG_PID_FILE"

python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$STREAM_DIR" \
  > "$SCRIPT_DIR/http.log" 2>&1 &
HTTP_PID=$!
printf '%s\n' "$HTTP_PID" > "$HTTP_PID_FILE"

for attempt in {1..30}; do
  if curl -fsS "http://127.0.0.1:$PORT/live.m3u8" 2>/dev/null | grep -q '^#EXTM3U$'; then
    trap - EXIT
    echo "HLS stream ready: http://127.0.0.1:$PORT/live.m3u8"
    echo "Stop the lab with: $SCRIPT_DIR/stop_stream.sh"
    exit 0
  fi
  sleep 1
done

echo "error: local HLS playlist did not become available" >&2
echo "See $SCRIPT_DIR/ffmpeg.log and $SCRIPT_DIR/http.log" >&2
exit 1
