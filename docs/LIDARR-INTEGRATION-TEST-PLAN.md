# Nova Tag | Enhanced Apple Music Tagging — Lidarr integration test plan

**Status:** Current integration reference and packaged-Windows acceptance checklist. The source integration is implemented and the user has reported the development-environment workflow operational. The packaged executable, Task Scheduler hand-off and actual configured Windows process identity still require final acceptance. See [PROJECT-STATUS.md](../PROJECT-STATUS.md) and [PORTABLE-RELEASE-CHECKLIST.md](PORTABLE-RELEASE-CHECKLIST.md).

## 1. Deployment contract

- Lidarr and Nova Tag run on the same Windows PC in the intended current-user context.
- Lidarr invokes the Nova Tag integration after import; it does not need FFmpeg installed or configured.
- Nova Tag owns FFmpeg/FFprobe detection and on-demand installation with user approval.
- The GUI and Lidarr adapter call the same application service and persistent approval/completion store.
- The integration never moves accepted albums into the main Navidrome library or changes Lidarr monitoring state automatically.
- The app must not assume a multi-PC or general multi-user deployment.

## 2. MusicBrainz readiness check

Lidarr's AlbumDownload event is the trigger, but the adapter checks the imported album's embedded tags before starting Nova Tag's review/finalisation engine. It does not use a fixed 60-second startup delay or a filesystem quiet-period/stability timer.

1. Resolve the album folder from the imported track paths and inspect every supported audio file in that folder (MP3, M4A and FLAC).
2. Check whether each track has at least one embedded tag whose field name contains `musicbrainz`.
3. If every track has a MusicBrainz tag and its tags can be read, pass the readiness check and start Nova Tag immediately. No six-second wait is added in this case.
4. If one or more tracks lack a MusicBrainz tag, or their tags cannot be read, log the affected tracks and wait once for six seconds before continuing.
5. The six-second fallback is a grace period, not a second readiness check: after it expires, the adapter continues to Nova Tag. It does not poll for tag arrival, re-check the tracks, monitor file sizes/timestamps, or time out waiting for a quiet period.
6. The fallback delay is currently six seconds in the adapter. The former `novatag_LIDARR_START_DELAY_SECONDS`, `novatag_LIDARR_STABLE_SECONDS`, `novatag_LIDARR_POLL_INTERVAL_SECONDS` and `novatag_LIDARR_STABILITY_TIMEOUT_SECONDS` settings do not describe the current implementation.

This tag-aware gate avoids an unnecessary wait when Lidarr's MusicBrainz tags are already present, while retaining a short fallback when they are not yet readable. It is not a guarantee that another writer has finished or will not start later. Keep Lidarr's **Tag Audio Files with Metadata** setting at **For new downloads only** and do not configure another post-import metadata writer to run concurrently.

## 3. Process identity and permissions

Run the test from the actual configured Lidarr service:
- Record the effective Windows account for the Lidarr process and child script.
- Verify read/write access to the staging album folder and Nova Tag's data directory.
- Verify access to the packaged executable, embedded Python/runtime, Tcl/Tk if the GUI is invoked, and managed FFmpeg/FFprobe.
- Verify that approval/completion state and the MusicBrainz cache are shared with the GUI when both are intended to run as the same user.
- Verify that the process can write transaction staging/rollback files on the same volume as the album.
- If the service runs under a restricted built-in service identity or another account, do not silently create a second data store or broaden the product into a multi-user design. Resolve the service execution context explicitly before claiming support.

The current Lidarr Test event's data-directory write check is insufficient. A successful test must also prove the executable/runtime can start and access a disposable synthetic album under the real process identity.

## 4. Environment and event parsing

Use synthetic paths and controlled environment variables to cover:
- AlbumDownload event with one album folder and multiple track paths.
- Windows environment-variable names (case-insensitive lookup, including uppercase keys when copied into a normal Python dictionary).
- Pipe-delimited paths, Unicode characters, spaces, ampersands and apostrophes.
- Missing/empty event variable, malformed values, nonexistent files, inaccessible files and unsupported extensions.
- Paths spanning multiple parent folders; reject ambiguous events without modifying anything.
- Duplicate paths and repeated event delivery.
- Test event versus actual AlbumDownload event; test event must not claim that media processing was validated.
- Path values containing unsupported delimiters or malformed quoting.
- MusicBrainz readiness gate: all supported audio files tagged means immediate continuation with no sleep; any missing/unreadable track produces exactly one six-second fallback wait before continuation.
- The readiness check examines all supported audio files in the resolved album folder, not only the paths supplied in the event.
- Verify that the fallback does not claim to re-check tag arrival or guarantee that later writes have stopped.

## 5. Non-interactive review behaviour

- No approved edition and decisive automatic match: proceed only if every matching gate passes.
- Ambiguous edition: return NEEDS_REVIEW, show actionable guidance and modify no files.
- Previously approved edition still present and all local evidence unchanged: restore approval and revalidate every track/position.
- Approved collection ID no longer appears in candidate results: do not use stale approval; return NEEDS_REVIEW.
- Manual URL approval from GUI: persist the selected collection ID for later retries.
- User cancellation: no media changes and no false completion record.
- Invalid Apple response, MusicBrainz outage or missing structured artist credits: preserve originals and return a clear result.

## 6. Idempotency and recovery

- Repeated Lidarr event for an unchanged, verified album should not reprocess it.
- Same-size/same-mtime content mutation must invalidate completion using SHA-256 fingerprints.
- Two simultaneous invocations for the same album must serialize on the per-album OS lock.
- Different albums must process independently.
- Process termination at every transaction phase must recover deterministically.
- A failed SQLite completion write must not produce a success log or SUCCESS result.
- Retry after failure must not collide with staged or partially committed outputs.
- No Lidarr event may mark the album complete before final paths and durable state are verified.

## 7. Release acceptance

- GUI and Lidarr produce the same metadata and transaction results for the same synthetic album.
- Actual process identity, permissions and data-directory sharing are verified.
- No dependency on Lidarr's FFmpeg installation or system PATH exists.
- NEEDS_REVIEW and failure exit codes are handled distinctly by Lidarr.
- Test event is accurately described as a runtime/permission test, not a media-processing proof.
- No automatic move to the main Navidrome library or Lidarr unmonitor action occurs.
- A real Lidarr import confirms the MusicBrainz readiness rule behaves as documented and that no later Lidarr tag rewrite occurs.
