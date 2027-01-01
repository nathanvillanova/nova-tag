# Nova Tag — Implementation architecture

**Document type:** As-built source map  
**Source revision reviewed:** `b68cb3327412742dead30e810d9350045d584eb9`  
**Current project status:** [PROJECT-STATUS.md](../PROJECT-STATUS.md)

This document describes the current repository structure. It is not a guarantee that every aspiration in the older transaction/design proposals has been implemented. For the remaining release gates, see [PORTABLE-RELEASE-CHECKLIST.md](PORTABLE-RELEASE-CHECKLIST.md).

## 1. Product shape

Nova Tag is a Windows-first desktop application with a manual album-review workflow and an optional Lidarr post-import integration. The desktop GUI is implemented with Tkinter. The product-facing executable is `NovaTag.exe`; the Python source and import namespace remain `novatag` for compatibility with the inherited project structure.

The application handles MP3 and M4A metadata. FLAC inputs can be converted to M4A before tagging, with AAC 400 kbps or ALAC available in the GUI. Apple's legacy iTunes Search/Lookup API supplies collection-level album name/artist/count/date and track-level title/artist/collection/position/duration fields; the newer Apple Music API exposes album attributes and a tracks relationship. Nova Tag's current matcher uses the collection-level identity and track title/position/duration fields; it does not currently use every available per-track collection field as a cross-check. Apple Music supplies artwork; MusicBrainz provides structured artist-credit enrichment and Lidarr readiness evidence.

The app does not automatically move accepted albums into the main Navidrome library and does not change Lidarr monitoring state.

## 2. Source map

| Area | Main source files | Responsibility |
|---|---|---|
| Desktop UI and runtime | `gui.py`, `gui_runtime.py`, `gui_logging.py` | Tkinter workflow, background processing, user feedback and logs. |
| Album review/orchestration | `commands/review.py`, `commands/review_command.py`, `action.py`, `process.py` | Album inspection, catalogue matching, review/approval and processing path. |
| Catalogue and enrichment | `store/album_search.py`, `store/apple_music_cache.py`, `store/musicbrainz.py`, `store/data_parser.py` | Apple Music search/cache, structured MusicBrainz data and catalogue parsing. |
| Metadata model | `metadata/album.py`, `metadata/song.py`, `metadata/genre.py`, `metadata/artwork.py`, `tagged_value.py` | Album/track values, identity lists, genres, artwork and tagged-value handling. |
| Audio tag adapters | `file_types/mp3/*`, `file_types/mp4/*`, `file_tags.py` | MP3/ID3 and MP4 atom read/write paths, including metadata inspection. |
| Audio conversion and dependencies | `store/audio_conversion.py`, `store/dependencies.py`, `process.py` | FLAC-to-M4A conversion, dependency discovery/installation and subprocess execution. |
| Static and motion artwork | `store/download.py`, `store/motion_artwork.py` | Artwork retrieval, caching, validation and animated WebP sidecar generation. |
| Persistent state | `store/processing_state.py`, `lidarr_monitor.py` | SQLite edition approval/completion state plus JSON monitor and pending-queue state. |
| Lidarr connection and hand-off | `lidarr_connection.py`, `lidarr_integration.py`, `lidarr_monitor.py`, `lidarr_scheduler.py`, `Lidarr Custom Script.bat` | Local discovery/API diagnostics, post-import processing, history polling, deduplication, queueing and Windows scheduled wake-up. |
| Single-instance and reporting | `single_instance.py`, `report.py`, `reporting/*`, `logger.py` | Process coordination, summaries and diagnostics. |
| Packaging | `NovaTag.spec`, `tools/build_windows_portable.py`, `tools/portable_bootstrap.py` | PyInstaller one-folder build, bundled FFmpeg/FFprobe and self-extracting launcher. |

Tests mirror these areas under `tests/`, including command, tagging, store, GUI, Lidarr and portable-bootstrap tests. Integration tests are marked separately and run by the CI workflow.

## 3. Main processing path

At a high level, the manual and Lidarr paths converge on the shared album-review/finalization code:

1. Discover the album folder and supported audio files.
2. Read local metadata and search Apple Music for candidate editions.
3. Score candidates using collection-level album identity and track-level core-title, position and duration evidence; optional title annotations (including featured suffixes) are deliberately ignored for core-title matching. Ask the user to select an edition when automatic selection is not decisive.
4. Enrich track artist identities from structured sources where available and apply the conditional artist-credit policy.
5. Prepare metadata and artwork; convert FLAC inputs to M4A when selected/required.
6. Apply tags and supported artwork to the target audio files.
7. Reopen/read back metadata and report the processing outcome.
8. Persist approval/completion information used to avoid unnecessary reprocessing.

Local metadata coverage note: `inspect_local_album()` reads the ALBUM and ALBUMARTIST tags (and track ARTIST as a fallback), but currently aggregates only non-empty values. Missing values are therefore not retained as explicit incomplete-coverage evidence. If some files have ALBUMARTIST and others fall back to ARTIST, the latter values are not reconciled once any album-artist values exist. This is the remaining matching hardening item.\n\nFeatured-suffix normalization is intentional: `_normalize_track_title()` compares core titles so that optional annotations such as `(feat. Artist)` can differ between local tags and Apple's catalogue without lowering an otherwise valid match. Do not interpret that design choice alone as a defect.\n\nThis is a functional overview, not a claim that the entire multi-file operation is a fully atomic journaled transaction. The more ambitious rollback/crash-recovery contract remains documented separately as a proposal in [PROCESSING-TRANSACTION-DESIGN.md](PROCESSING-TRANSACTION-DESIGN.md).

## 4. Metadata and artist credits

Artist display strings and individual artist identities are separate concepts. The implementation must not infer identities by splitting punctuation.

- Preserve a complete composite `ARTIST` display credit as supplied.
- When the display credit is lead-only but trusted structured credits establish multiple contributors, write individual standard artist values in `ARTISTS` order.
- Preserve featured/cameo contributors and MusicBrainz identity mapping where reliable.
- Keep album-artist identities separate from track-level artist identities.
- Preserve multiple genre values rather than flattening richer genre data into one lossy string.

The full product contract and edge cases are in [ARTIST-CREDIT-POLICY.md](ARTIST-CREDIT-POLICY.md).

## 5. Lidarr workflow

The Lidarr integration is split into distinct responsibilities:

- `lidarr_connection.py` discovers local Lidarr configuration and tests API connectivity without displaying the API key.
- `lidarr_integration.py` handles custom-script environment input and checks MusicBrainz-tag readiness. If all supported tracks have readable MusicBrainz fields, it proceeds immediately; otherwise it applies one six-second fallback delay and then proceeds.
- `lidarr_monitor.py` polls import history, identifies completed album imports, deduplicates events, orders imports FIFO and manages deferred/pending queue state.
- `lidarr_scheduler.py` prepares the managed batch launcher and Windows Task Scheduler wake-up bridge.
- `Lidarr Custom Script.bat` requests the scheduled wake-up; it does not itself tag files or perform album discovery.

Previously deferred work must remain idle until the user explicitly resumes it. Fresh imports can be handled in the intended Lidarr-triggered launch context. The integration does not move accepted albums into the main music library or change Lidarr monitoring status.

Source/development workflow use has been reported operational. Final acceptance of the packaged executable, Task Scheduler context and configured Lidarr process identity remains a release gate.

## 6. Animated artwork

The motion-artwork path uses an undocumented/experimental Apple Music resource and is deliberately optional. It retrieves/caches the source video, retains the original MP4, and generates a separate animated WebP sidecar. The converter uses adaptive encoding attempts to meet the strict 20,000,000-byte ceiling while respecting the minimum output dimension and frame-rate constraints. The latest real-album result is recorded in the root status document.

An animated-artwork retrieval or conversion failure must be reported as an optional-artwork failure rather than represented as successful audio metadata work.

## 7. State and compatibility

- Edition approval and completion snapshots are stored in SQLite by `ProcessingStateStore`.
- Lidarr monitor cursor and deferred queue data are persisted separately as JSON state.
- The GUI conversion-quality preference is persisted separately.
- The existing `novatag` import namespace, CLI entry point and package metadata are intentionally retained. Renaming them would be a separate compatibility and state-migration project, not a prerequisite for the Nova Tag portable build.

## 8. Packaging architecture

The one-folder build is defined by `NovaTag.spec` and `tools/build_windows_portable.py`. The build script requires Windows, builds `dist/NovaTag/NovaTag.exe`, bundles the managed FFmpeg directory under `Dependencies`, checks both FFmpeg executables, and performs a GUI startup smoke test.

The self-extracting launcher in `tools/portable_bootstrap.py` is packaged by the beta-release workflow. It extracts the payload beside the launcher without overwriting existing files, then starts the application. The manual Windows build workflow and beta-release workflow are separate.

A successful build/smoke test is not a substitute for clean-folder and relocated-folder acceptance. See [PORTABLE-RELEASE-CHECKLIST.md](PORTABLE-RELEASE-CHECKLIST.md).
