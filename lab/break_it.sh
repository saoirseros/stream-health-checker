#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ $# -ne 1 ]]; then
  echo "Usage: break_it.sh <missing-segment|stalled|bad-playlist|slow>" >&2
  exit 2
fi
if [[ ! -f "$SCRIPT_DIR/stream_dir" || ! -f "$SCRIPT_DIR/port" ]]; then
  echo "error: start the lab first with lab/make_stream.sh" >&2
  exit 1
fi

STREAM_DIR="$(cat "$SCRIPT_DIR/stream_dir")"
PORT="$(cat "$SCRIPT_DIR/port")"
PLAYLIST="$STREAM_DIR/live.m3u8"

case "$1" in
  missing-segment)
    if [[ ! -f "$PLAYLIST" ]]; then
      echo "error: playlist not found at $PLAYLIST" >&2
      exit 1
    fi
    # The checker probes the last three listed segments, so break one of those.
    segment="$(grep -E '\.(ts|m4s)$' "$PLAYLIST" | tail -n 3 | head -n 1)"
    if [[ -z "$segment" || "$segment" == */* || ! -f "$STREAM_DIR/$segment" ]]; then
      echo "error: could not safely identify a listed segment to remove" >&2
      exit 1
    fi
    if [[ -f "$SCRIPT_DIR/ffmpeg.pid" ]]; then
      ffmpeg_pid="$(cat "$SCRIPT_DIR/ffmpeg.pid")"
      process_args="$(ps -p "$ffmpeg_pid" -o args= 2>/dev/null || true)"
      if [[ "$process_args" != *"$STREAM_DIR/live.m3u8"* ]]; then
        echo "error: recorded process is not the lab ffmpeg command" >&2
        exit 1
      fi
      if [[ ! -f "$SCRIPT_DIR/live.m3u8.backup" ]]; then
        cp -- "$PLAYLIST" "$SCRIPT_DIR/live.m3u8.backup"
      fi
      kill -9 "$ffmpeg_pid"
      rm -f -- "$SCRIPT_DIR/ffmpeg.pid"
    fi
    rm -- "$STREAM_DIR/$segment"
    printf '#EXT-X-ENDLIST\n' >> "$PLAYLIST"
    echo "Removed $segment and froze the playlist; run the checker to see the 404."
    ;;
  stalled)
    if [[ ! -f "$SCRIPT_DIR/ffmpeg.pid" ]]; then
      echo "error: ffmpeg PID file is missing" >&2
      exit 1
    fi
    ffmpeg_pid="$(cat "$SCRIPT_DIR/ffmpeg.pid")"
    process_args="$(ps -p "$ffmpeg_pid" -o args= 2>/dev/null || true)"
    if [[ "$process_args" != *"$STREAM_DIR/live.m3u8"* ]]; then
      echo "error: recorded process is not the lab ffmpeg command" >&2
      exit 1
    fi
    kill -9 "$ffmpeg_pid"
    rm -f -- "$SCRIPT_DIR/ffmpeg.pid"
    echo "Stopped ffmpeg; the live playlist should no longer advance."
    ;;
  bad-playlist)
    if [[ ! -f "$PLAYLIST" ]]; then
      echo "error: playlist not found at $PLAYLIST" >&2
      exit 1
    fi
    if [[ -f "$SCRIPT_DIR/ffmpeg.pid" ]]; then
      ffmpeg_pid="$(cat "$SCRIPT_DIR/ffmpeg.pid")"
      process_args="$(ps -p "$ffmpeg_pid" -o args= 2>/dev/null || true)"
      if [[ "$process_args" == *"$STREAM_DIR/live.m3u8"* ]]; then
        kill -9 "$ffmpeg_pid"
      fi
      rm -f -- "$SCRIPT_DIR/ffmpeg.pid"
    fi
    if [[ ! -f "$SCRIPT_DIR/live.m3u8.backup" ]]; then
      cp -- "$PLAYLIST" "$SCRIPT_DIR/live.m3u8.backup"
    fi
    printf 'this is not a valid HLS playlist\n' > "$PLAYLIST"
    echo "Corrupted $PLAYLIST; stop_stream.sh restores its saved copy."
    ;;
  slow)
    if [[ ! -f "$SCRIPT_DIR/http.pid" ]]; then
      echo "error: HTTP server PID file is missing" >&2
      exit 1
    fi
    http_pid="$(cat "$SCRIPT_DIR/http.pid")"
    process_args="$(ps -p "$http_pid" -o args= 2>/dev/null || true)"
    if [[ "$process_args" != *"$STREAM_DIR"* ]]; then
      echo "error: recorded process is not the lab HTTP server" >&2
      exit 1
    fi
    kill "$http_pid"
    sleep 1
    python3 "$SCRIPT_DIR/delayed_server.py" \
      --directory "$STREAM_DIR" --port "$PORT" --delay 3 \
      > "$SCRIPT_DIR/http.log" 2>&1 &
    printf '%s\n' "$!" > "$SCRIPT_DIR/http.pid"
    for attempt in {1..10}; do
      if curl -fsS "http://127.0.0.1:$PORT/live.m3u8" >/dev/null 2>&1; then
        echo "Replaced the server with a 3-second delay server."
        exit 0
      fi
      sleep 1
    done
    echo "error: delayed HTTP server did not start; see $SCRIPT_DIR/http.log" >&2
    exit 1
    ;;
  *)
    echo "error: unknown scenario '$1'" >&2
    echo "Usage: break_it.sh <missing-segment|stalled|bad-playlist|slow>" >&2
    exit 2
    ;;
esac
