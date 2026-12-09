# Plain-English Project Walkthrough

## How data flows

1. `check_stream.sh` checks the machine's Python, `requests`, `ffprobe`, and `curl` dependencies, then passes the URL and any optional support-case details to the Python package.
2. `stream_health_checker/cli.py` validates the URL, checks runtime dependencies, and collects optional case context such as symptom, impact, and update time.
3. `stream_health_checker/checker.py` coordinates the network probes, playlist parser, media inspector, and live check.
4. `stream_health_checker/network.py` records DNS and TCP preflight timings, fetches the playlist and segments with `requests`, and calculates segment throughput.
5. `stream_health_checker/playlist.py` turns the playlist text into Python objects containing variants or media segment details.
6. `stream_health_checker/media.py` writes one downloaded segment to a temporary file and asks `ffprobe` for stream metadata.
7. `stream_health_checker/live.py` fetches a live playlist twice, waiting one target duration, and compares media sequence numbers.
8. `stream_health_checker/diagnosis.py` converts measurements into findings with an OK/WARN/CRITICAL severity and a suspected layer.
9. `stream_health_checker/runbook.py` loads next steps and escalation guidance from `RUNBOOK.md`.
10. `stream_health_checker/reports.py` prints the console summary and writes timestamped Markdown and JSON reports, including a customer update draft and structured internal handoff.

## Modules in plain English

### `stream_health_checker/cli.py` and `__main__.py`

`__main__.py` makes `python -m stream_health_checker` work. The CLI parses the URL and optional support-case fields, checks that the URL is HTTP(S), verifies `requests` and `ffprobe`, then calls the checker. It prints the summary and returns the exit code that corresponds to the most severe finding.

### `stream_health_checker/checker.py`

This is the coordinator, not the place where network or parsing details live. It fetches the starting playlist, distinguishes a master playlist from a media playlist, fetches every master variant's media playlist, and samples the last three segments from each reachable media playlist. It chooses one successful segment from the highest-bandwidth available variant for ffprobe and checks live freshness on the highest-bandwidth live variant.

### `stream_health_checker/playlist.py`

This is a small, purpose-built parser rather than a general HLS library. It recognizes master variant declarations and the media-playlist tags needed here: target duration, media sequence, segment durations, and `#EXT-X-ENDLIST`. It raises `PlaylistParseError` rather than pretending malformed text is a valid playlist.

### `stream_health_checker/network.py`

`fetch_url()` resolves the hostname and tests a TCP connection, then issues an HTTP GET with `requests`. DNS, TCP, HTTP, and overall times are stored separately. DNS and TCP are independent preflight measurements, not timings extracted from the same HTTP socket. The module also fetches variant playlists and the last three media segments.

### `stream_health_checker/media.py`

`inspect_segment()` temporarily saves the already-downloaded segment bytes so ffprobe can inspect a file. It asks for JSON output and extracts video codec/profile, resolution, frame rate, audio codec, sample rate, channels, and bitrate. The temporary file is removed after inspection.

### `stream_health_checker/live.py`

For a live playlist, this module fetches the playlist, waits for its target duration, fetches again, and compares media sequence numbers. A sequence that stayed the same or moved backward is considered stalled. The wait function can be replaced in tests so tests do not pause for a real target duration.

### `stream_health_checker/diagnosis.py`

This module turns raw results into `Finding` objects. Every finding has a check name, severity, suspected layer, message, and evidence. It does not decide how to print or save the finding; output modules consume the same structured result.

### `stream_health_checker/runbook.py` and `RUNBOOK.md`

The Markdown runbook is the source of symptoms, manual verification commands, likely causes, suggested next steps, post-fix verification, and escalation criteria. The loader validates required sections and selects the relevant section for each actionable finding.

### `stream_health_checker/reports.py`

The console summary groups findings by check and displays the highest severity for that check. The report writer uses the same findings to create Markdown and JSON files, including optional case context, a customer update draft, internal handoff, and runbook-derived next steps, recovery checks, and escalation criteria.

### `lab/`

`make_stream.sh` starts the FFmpeg test stream and local HTTP server. `break_it.sh` applies a missing segment, stalled playlist, malformed playlist, or response delay. `stop_stream.sh` stops recorded lab processes and restores a backed-up playlist after the corruption scenario.

## Likely interview questions

1. **Why write a custom playlist parser?**  
   The checker needs only a small, known set of tags. A minimal parser keeps dependencies low and makes the parsing behavior easy to explain and test.

2. **How do you distinguish a master playlist from a media playlist?**  
   A master playlist has `#EXT-X-STREAM-INF` declarations; the parser associates each declaration with its following URI. Media playlists contain `#EXTINF` segment durations and segment URIs.

3. **How are network timings measured?**  
   The tool times DNS resolution and a separate TCP connect preflight, then measures the HTTP GET and overall elapsed time with `time.perf_counter()`.

4. **Why are the DNS and connect values not exact parts of the HTTP request?**  
   `requests` does not expose a stable public API for each socket phase. Separate preflight probes avoid relying on private internals, but can differ from the connection used by the GET.

5. **How does the tool decide a stream is stalled?**  
   It fetches a live media playlist, waits one target duration, fetches it again, and treats a media sequence that did not increase as stalled.

6. **Why inspect only one segment with ffprobe?**  
   Probing a single successfully downloaded segment keeps the check quick while still revealing representative audio/video encoding details. The current implementation selects from the highest-bandwidth reachable variant.

7. **How are declared and actual codecs compared?**  
   Common HLS codec identifiers such as `avc1` and `mp4a` are mapped to ffprobe names such as `h264` and `aac`; resolution is compared as width-by-height.

8. **How do findings turn into a ticket next step?**  
   The diagnosis engine assigns a layer and severity. The report layer maps actionable findings to a section in `RUNBOOK.md` and copies its suggested step and escalation criteria.

9. **What do the exit codes mean?**  
   `0` is healthy, `1` means warnings, `2` means at least one critical finding, and `3` indicates usage or dependency errors.

10. **What would you improve next?**  
    I would add broader HLS tag coverage, DASH support, exportable Prometheus metrics, and alert integrations, while keeping probes bounded and testable.
