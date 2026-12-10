# Stream Health Checker

A small Python CLI for diagnosing HTTP Live Streaming (HLS) streams from an L1 support perspective. It checks playlist availability and timing, master variants, recent segments, media streams, and live-playlist freshness. Findings are assigned a severity and suspected layer, then printed to the console and saved as ticket-style Markdown and JSON reports.

## Architecture

```text
check_stream.sh <url>
        |
        v
Python CLI ---> Checker orchestrator
                     |
       +-------------+------------------+
       |             |                  |
       v             v                  v
   HLS parser   requests + sockets   ffprobe + live re-fetch
       +-------------+------------------+
                     |
                     v
             Diagnosis engine
                     |
          +----------+-----------+
          |                      |
          v                      v
   Console summary       Reports + RUNBOOK.md
                          Markdown / JSON
```

The Bash wrapper validates local dependencies. The Python core uses the standard library and `requests`; it does not use a web framework, database, or third-party HLS parser. The parser intentionally handles the playlist tags this checker needs, not every HLS feature.

## Install

On Ubuntu, install Python, FFmpeg (which provides `ffprobe`), and `curl`:

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip ffmpeg curl
```

Then install the Python dependency:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

To run the tests, also install the development dependencies:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

## Usage

Run the wrapper from the repository directory:

```bash
bash check_stream.sh "https://example.com/path/master.m3u8"
```

Or invoke the Python package directly:

```bash
PYTHONPATH=. python3 -m stream_health_checker "https://example.com/path/master.m3u8"
```

Optional support-case details can be added to either command. They appear in the report along with a customer update draft and an internal handoff:

```bash
bash check_stream.sh "https://example.com/path/master.m3u8" \
  --case-id INC-123 \
  --symptom "Playback buffers after 30 seconds" \
  --impact "Several viewers in one region are affected" \
  --region "us-west" \
  --player "Web player" \
  --first-seen-utc "2026-12-09T18:00:00Z" \
  --next-update-utc "2026-12-09T18:30:00Z"
```

All case fields are optional. Do not put passwords, tokens, or other secrets in them; values are written to the local Markdown and JSON reports. The customer update is a draft and is never sent automatically. The checker prints one pass/warn/fail line per check and writes paired files to `reports/<timestamp>.md` and `reports/<timestamp>.json`.

The report includes a **Verify After Fix** checklist selected from the runbook. Once an operator applies an approved fix, they can re-run the checker and use that checklist to confirm recovery.

Exit codes:

- `0`: all findings are OK
- `1`: at least one warning and no critical findings
- `2`: at least one critical finding
- `3`: invalid usage or a missing dependency

The wrapper expects Python 3.10+, `requests`, `ffprobe`, and `curl`. The Python CLI also checks for `requests` and `ffprobe`.

## Public test streams

These public playlists returned HTTP 200 when checked on 2026-12-09. Public URLs can change or become unavailable, so verify them again before relying on them for an interview, demo, or incident:

- Mux sample: <https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8>
- Apple BipBop example: <https://devstreaming-cdn.apple.com/videos/streaming/examples/img_bipbop_adv_example_ts/master.m3u8> — [Apple HLS examples](https://developer.apple.com/streaming/examples/)

For example:

```bash
bash check_stream.sh "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8"
```

An HTTP 200 response does not guarantee that the stream remains healthy or that every client can play it.

## Support workflow

The project is designed to demonstrate a practical first-line support loop:

| Support responsibility | Project evidence |
| --- | --- |
| Reproduce and investigate a reported issue | `lab/` creates repeatable failures; the checker records measurements and suspected layers. |
| Follow a support procedure | `RUNBOOK.md` provides manual checks, next steps, escalation criteria, and recovery verification. |
| Gather and hand off useful details | Optional case context is included in the report with a structured internal handoff. |
| Keep a customer informed | The report drafts a plain-language update; an engineer reviews and sends it through the normal channel. |
| Explain technical evidence | Findings include severity, suspected layer, raw evidence, and runbook guidance in Markdown and JSON. |

This tool does not contact customers, alter production streams, or replace a team's ticketing system.

## Sample report

Illustrative excerpt; measurements vary by run:

```markdown
# Stream Health Check Report

## Summary
- **URL:** `https://example.com/live/master.m3u8`
- **Result:** WARN (exit 1)
- **Findings:** 0 critical, 1 warnings, 3 OK

## Impact
Some viewers may experience degraded playback or quality.

## Evidence
### Commands used
- `HTTP GET https://example.com/live/720p/segment_0042.ts (Python requests)`

### Measurements
- **WARN — Segment segment_0042.ts** (CDN/ORIGIN): Segment throughput is below the variant's declared bandwidth
  - Raw evidence: `{"declared_bandwidth_bps": 2400000, "http_time_seconds": 2.4, "throughput_bps": 1900000}`

## Suspected Layer
- CDN/ORIGIN

## Suggested Next Step
- **Segment segment_0042.ts** — Compare segment timing and throughput from another network and against a lower-bitrate variant. Check CDN and origin load before changing encoder settings. (from *Slow segments*).

## Escalate To / When
- **Slow segments:** Escalate to the CDN or network on-call if slow downloads persist for 10 minutes, affect multiple viewers, or cause repeated rebuffering.
```

## Reproducible failure lab

The lab generates a local H.264/AAC live HLS stream with two-second segments and serves it over HTTP. It requires `ffmpeg`, `python3`, and `curl`.

```bash
bash lab/make_stream.sh
# The script prints a URL such as http://127.0.0.1:8000/live.m3u8
bash check_stream.sh "http://127.0.0.1:8000/live.m3u8"

bash lab/break_it.sh missing-segment
bash check_stream.sh "http://127.0.0.1:8000/live.m3u8"

ls -t reports/*.md | head -n 1
```

Available scenarios:

- `missing-segment`: removes a segment sampled by the checker and freezes the playlist so it reliably returns 404.
- `stalled`: stops ffmpeg so the live playlist stops advancing.
- `bad-playlist`: stops ffmpeg and corrupts the playlist.
- `slow`: replaces the server with one that delays each response by three seconds.

Run one scenario at a time. To try another, stop and restore the lab, then start it again:

```bash
bash lab/stop_stream.sh
bash lab/make_stream.sh
bash lab/break_it.sh slow
bash check_stream.sh "http://127.0.0.1:8000/live.m3u8"
bash lab/stop_stream.sh
```

Read the latest Markdown report with:

```bash
latest_report="$(ls -t reports/*.md | head -n 1)"
less "$latest_report"
```

## Limitations

- The parser is deliberately minimal; it does not implement the full HLS specification, low-latency HLS parts, encryption, subtitles, or alternate audio renditions.
- DNS lookup and TCP connect timings are measured as separate preflight probes. The HTTP request is a separate connection, so these numbers help isolate symptoms but are not packet-level timings from the same socket.
- Segment checks sample only the last three listed segments. Media inspection uses one successful sample, selected from the highest-bandwidth reachable variant.
- The live freshness check waits one full target duration, so checking a live stream can take several seconds.
- The tool has no credentials, custom-header, DRM, or authentication configuration. It does not test playback in a real player.
- Support context is supplied by the operator and is not independently verified. Review the customer update before sharing it.
- A `requests` download reads the response body into memory. This is intended for small manifests and a few sampled segments, not bulk media downloads.
- Public test streams and CDN behavior can change; confirm results from the network and player relevant to the incident.

## Future work

- DASH manifest and segment checks
- Prometheus metrics export
- Slack or other incident-channel alerts
- Configurable authentication headers and probe limits
