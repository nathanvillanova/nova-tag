# Nova Tag — Implementation architecture

**Document type:** As-built source map  
**Source revision reviewed:** `60487fe5b9f415e72fc06a91f5a870418d081fbc`  
**Current project status:** [PROJECT-STATUS.md](../PROJECT-STATUS.md)

This document describes the current repository structure. It is not a guarantee that every aspiration in the older transaction/design proposals has been implemented. For the remaining release gates, see [PORTABLE-RELEASE-CHECKLIST.md](PORTABLE-RELEASE-CHECKLIST.md).

## 1. Product shape

Nova Tag is a Windows-first desktop application with manual album-folder and individual-track review workflows, plus an optional Lidarr post-import integration. The desktop GUI is implemented with Tkinter. The product-facing executable is `NovaTag.exe`; the Python source and import namespace remain `novatag` for compatibility with the inherited project structure.

The application handles MP3 and M4A metadata. FLAC inputs can be converted to M4A before tagging, with AAC 400 kbps or ALAC available in the GUI. Apple's legacy iTunes Search/Lookup API supplies collection-level release data and track-level title, artist, collection, position, duration and recording IDs. Album folders are matched against complete collection tracklists; an individual file is searched directly in Apple's song catalogue, scored independently, and then verified against the exact Apple track ID returned by the parent collection lookup. Recording-version checks keep remixes, live versions, acoustic/instrumental versions and other identified variants distinct. The parser accepts Album, Single, EP, Compilation, Live and Remix collection types when Apple returns those types. Apple Music supplies artwork; MusicBrainz provides structured artist-credit enrichment and Lidarr readiness evidence.

The app does not automatically move accepted albums into the main Navidrome library and does not change Lidarr monitoring state.

## 2. Source map

| Area | Main source files | Responsibility |
|---|---|---|
| Desktop UI and runtime | `gui.py`, `gui_runtime.py`, `gui_logging.py` | Tkinter workflow, background processing, user feedback and logs. |
| Album and track review/orchestration | `commands/review.py`, `commands/review_command.py`, `action.py`, `process.py` | Album-folder and individual-file inspection, catalogue matching, review/approval and shared processing path. |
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

Manual album and individual-track workflows share the finalization engine but use different discovery gates:

1. Album mode inspects a folder and searches Apple Music for candidate collections.
2. Individual-track mode accepts one MP3, M4A or FLAC file and searches Apple's song index across the configured and additional storefronts.
3. Album candidates are scored against the complete ordered tracklist. Individual recordings are scored against title, track artist, duration and recording-version evidence; the parent collection's full track count is not required to match one local file.
4. Individual-track candidates must match the Apple track ID returned by the parent collection lookup. Matching only a disc/track position is not sufficient.
5. When automatic selection is not decisive, the user selects from the candidates that pass the safety checks. A version mismatch is not offered as a valid alternative.
6. Enrich artist identities from structured sources where available and apply the conditional artist-credit policy.
7. Prepare metadata and artwork; convert FLAC inputs to M4A when selected/required.
8. Apply tags and supported artwork to the target file or files, reopen/read back metadata and publish validated outputs.
9. Album approval/completion state remains collection-scoped. Individual-file runs do not mark the entire parent album as completed.

Local metadata coverage note: album-folder inspection prefers consistent ALBUMARTIST values and uses track ARTIST values when album-artist values are absent. Individual-file inspection retains the file's track ARTIST separately so compilations can be matched against the actual recording artist. The existing album-folder mixed-coverage limitation remains: incomplete ALBUMARTIST coverage is not yet reconciled across all files.

Featured-artist annotations may differ between local and Apple titles. Recording-defining labels such as Remix, Live, Acoustic, Instrumental, Karaoke, Demo, Radio Edit, Extended Mix and Remastered are compared separately and must agree. Clean/explicit labels remain part of the existing content-rating logic, not recording identity. This prevents core-title normalization from treating a different recording as the same track.

This is a functional overview, not a claim that the entire multi-file operation is a fully atomic journaled transaction. The more ambitious rollback/crash-recovery contract remains documented separately as a proposal in [PROCESSING-TRANSACTION-DESIGN.md](PROCESSING-TRANSACTION-DESIGN.md).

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

- Album edition approval and completion snapshots are stored in SQLite by `ProcessingStateStore`. Individual-track runs deliberately do not mark a parent collection as completed.
- Lidarr monitor cursor and deferred queue data are persisted separately as JSON state.
- The GUI conversion-quality preference is persisted separately.
- The existing `novatag` import namespace, CLI entry point and package metadata are intentionally retained. Renaming them would be a separate compatibility and state-migration project, not a prerequisite for the Nova Tag portable build.

## 8. Packaging architecture

The one-folder build is defined by `NovaTag.spec` and `tools/build_windows_portable.py`. The build script requires Windows, builds `dist/NovaTag/NovaTag.exe`, bundles the managed FFmpeg directory under `Dependencies`, checks both FFmpeg executables, and performs a GUI startup smoke test.

The self-extracting launcher in `tools/portable_bootstrap.py` is packaged by the beta-release workflow. It extracts the payload beside the launcher without overwriting existing files, then starts the application. The manual Windows build workflow and beta-release workflow are separate.

A successful build/smoke test is not a substitute for clean-folder and relocated-folder acceptance. See [PORTABLE-RELEASE-CHECKLIST.md](PORTABLE-RELEASE-CHECKLIST.md).
