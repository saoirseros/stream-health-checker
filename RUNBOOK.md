# Stream Health Checker Runbook

Use the commands below from a Linux host with network access to the stream. Replace placeholders with the affected URLs and host names. Check with the service owner before restarting production services.

## Playlist unreachable

### Symptoms
- The playlist returns a non-200 HTTP status, times out, or cannot be fetched.

### Linux commands to verify manually
- `curl -I --max-time 10 "$PLAYLIST_URL"`
- `dig "$STREAM_HOST"`
- `ping -c 4 "$STREAM_HOST"`
- `traceroute "$STREAM_HOST"`
- `tail -n 100 /var/log/nginx/access.log`

### Likely cause
- The origin is down, the playlist path is wrong, a firewall blocks access, or the CDN cannot reach the origin.

### Suggested next step
- Fetch the URL from both the affected client network and the origin network. Confirm the playlist path and origin health, then compare the origin response with the CDN response.

### Verify after fix
- Re-run the checker from the affected client network and confirm the playlist returns HTTP 200 without timing out.

### Escalation criteria
- Escalate to the CDN or origin on-call if playback is still unavailable after 15 minutes, or immediately if multiple channels are affected.

## Segment 404s

### Symptoms
- One or more media segment requests return HTTP 404 or another HTTP error while the playlist is reachable.

### Linux commands to verify manually
- `curl -I --max-time 10 "$SEGMENT_URL"`
- `curl -fsS "$PLAYLIST_URL" | tail -n 20`
- `tail -n 100 /var/log/nginx/access.log`
- `grep -F "$SEGMENT_PATH" /var/log/nginx/access.log | tail -n 20`

### Likely cause
- The playlist references a segment that was not published, expired from the origin, or was not propagated to the CDN.

### Suggested next step
- Verify that the exact segment path exists at the origin and compare it with the playlist URI. If it exists only at the origin, purge or refresh the affected CDN object.

### Verify after fix
- Re-fetch the playlist and the affected segment from the viewer-facing CDN URL; confirm the segment returns HTTP 200 and is still listed in the playlist.

### Escalation criteria
- Escalate to the origin and CDN teams if new segments continue returning 404 for more than 5 minutes or if viewers cannot resume playback.

## Slow segments

### Symptoms
- Segment downloads take more than 2 seconds, or measured throughput is below the variant's declared bandwidth.

### Linux commands to verify manually
- `curl -o /dev/null -sS -w 'time=%{time_total}s bytes=%{size_download} speed=%{speed_download}B/s\n' "$SEGMENT_URL"`
- `ping -c 4 "$STREAM_HOST"`
- `traceroute "$STREAM_HOST"`
- `ffprobe -v error -show_streams "$SEGMENT_URL"`
- `tail -n 100 /var/log/nginx/access.log`

### Likely cause
- CDN congestion, origin saturation, packet loss, or a variant bitrate that exceeds available delivery capacity.

### Suggested next step
- Compare segment timing and throughput from another network and against a lower-bitrate variant. Check CDN and origin load before changing encoder settings.

### Verify after fix
- Re-run the segment checks from the affected network and confirm download times and throughput remain stable across several newly published segments.

### Escalation criteria
- Escalate to the CDN or network on-call if slow downloads persist for 10 minutes, affect multiple viewers, or cause repeated rebuffering.

## Stalled live playlist

### Symptoms
- The live media sequence does not advance between checks spaced one target duration apart.

### Linux commands to verify manually
- `curl -fsS "$PLAYLIST_URL" | tail -n 20`
- `sleep "$TARGET_DURATION"; curl -fsS "$PLAYLIST_URL" | tail -n 20`
- `tail -n 100 /var/log/encoder/encoder.log`
- `tail -n 100 /var/log/ingest/ingest.log`

### Likely cause
- The encoder stopped publishing, the ingest pipeline is blocked, or the origin is serving a stale playlist.

### Suggested next step
- Check encoder and ingest logs for the last published media sequence. Confirm whether new segments exist at the origin before restarting or failing over the ingest pipeline.

### Verify after fix
- Check the live playlist twice, at least one target duration apart, and confirm the media sequence advances and new segments are reachable.

### Escalation criteria
- Escalate to the live-ingest on-call immediately if the sequence remains stalled for two target durations or the stream is on air.

## Encoding mismatch

### Symptoms
- ffprobe reports missing audio/video, or the inspected codec or resolution differs from the master playlist declaration.

### Linux commands to verify manually
- `ffprobe -v error -show_streams -show_format "$SEGMENT_URL"`
- `curl -fsS "$MASTER_URL" | grep -E 'STREAM-INF|CODECS|RESOLUTION'`
- `tail -n 100 /var/log/encoder/encoder.log`

### Likely cause
- Encoder settings changed unexpectedly, the master playlist is stale, or an audio/video track was not included in the output.

### Suggested next step
- Compare ffprobe output with the encoder profile and master playlist declarations. Correct the encoder configuration or update the manifest, then inspect a newly published segment.

### Verify after fix
- Inspect a newly published segment with ffprobe and confirm its audio/video streams match the master playlist declarations.

### Escalation criteria
- Escalate to the encoding team if the mismatch persists for 10 minutes, affects all variants, or removes audio/video for viewers.

## DNS failure

### Symptoms
- The stream hostname cannot be resolved, or DNS resolution is inconsistent across networks.

### Linux commands to verify manually
- `dig "$STREAM_HOST"`
- `dig @1.1.1.1 "$STREAM_HOST"`
- `getent hosts "$STREAM_HOST"`
- `ping -c 4 "$STREAM_HOST"`
- `traceroute "$STREAM_HOST"`
- `curl -I --max-time 10 "$PLAYLIST_URL"`

### Likely cause
- A DNS record is missing or stale, the resolver is unhealthy, or a recent DNS change has not propagated.

### Suggested next step
- Compare answers from the configured resolver and a public resolver. Verify the authoritative record and TTL, then correct the record or resolver configuration if they disagree.

### Verify after fix
- Resolve the hostname again using the affected network's resolver, then re-run the playlist fetch and confirm it succeeds.

### Escalation criteria
- Escalate to the DNS/network on-call if resolution is still failing after 10 minutes or affects more than one stream hostname.
