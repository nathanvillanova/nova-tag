# Nova Tag — Project Status

**Last updated:** 2026-12-30  
**Project state:** Core workflows implemented; local metadata-coverage hardening and portable release acceptance remain  
**Latest GitHub Actions validation:** Tests and Prek both passed on `b68cb332` (2026-12-29); the later commits are documentation-only

Nova Tag's core tagging, artwork, review and Lidarr source workflows are implemented. The source audit identified one remaining correctness-hardening task in local album metadata inspection before final packaging: retain explicit coverage information for ALBUM and ALBUMARTIST rather than treating a consistent non-empty subset as complete. Featured-artist suffix normalization is intentional: it lets equivalent track titles match when Apple includes a descriptive suffix absent from local tags. After that, the remaining milestone is portable Windows acceptance and the first release.

## 1. Current state

| Area | State | Evidence / qualification |
|---|---|---|
| Apple Music catalogue search and edition selection | Implemented; local metadata-coverage hardening remains | Core-title normalization is intentional; the outstanding issue is incomplete local ALBUM/ALBUMARTIST coverage. |
| Metadata tagging and readback | Implemented; real-album use confirmed | MP3/M4A adapters and verification paths are present. Latest Bicep album log verified required tags on all 10 tracks. |
| Artist-credit policy | Implemented; regression and real-album acceptance | See [artist-credit policy](docs/ARTIST-CREDIT-POLICY.md) and acceptance below. |
| Genre and release-date handling | Implemented; real-album use confirmed | Existing richer genres were preserved in the Bicep run; original release date/year handling is in the metadata model and conversion path. |
| Explicit-content metadata | Implemented for supported MP4 tagging path | Bicep runtime log reports explicitness verification; MP3 advisory interoperability is not claimed as equivalent. |
| FLAC conversion | Implemented | GUI options are AAC 400 kbps and ALAC; FFmpeg/FFprobe are managed dependencies. |
| Static artwork | Implemented; user-confirmed working | Apple artwork retrieval and embedding are part of the review workflow. |
| Animated artwork | Implemented; real-album use confirmed | Adaptive WebP conversion, caching and original MP4 retention are implemented. |
| Manual desktop workflow | Implemented; user-confirmed working | Tkinter GUI, edition review, processing feedback and diagnostic logs. |
| Lidarr source integration | Implemented; user reports development-environment workflow operational | Discovery, API diagnostics, import monitoring, event deduplication, FIFO pending queue, approval/resume controls and scheduled GUI wake-up are present. |
| Lidarr portable acceptance | Pending | Packaged hand-off and final Windows process-identity/permission checks remain. |
| Automated regression tests | Passing | Latest Actions matrix passed unit and integration tasks on Python 3.12–3.15. |
| Prek checks | Passing | Latest run passed; workflow explicitly skips `ty`, so this is not a clean type-check claim. |
| Portable Windows package | Build tooling implemented; final acceptance pending | One-folder PyInstaller build and self-extracting launcher/release workflow exist. |
| Stable release | Not released | Do not call Nova Tag stable until portable acceptance is complete. |

## 2. Latest validation evidence

### Automated tests and CI

The latest commit is `b68cb3327412742dead30e810d9350045d584eb9`.

- Tests workflow: successful. All four Python matrix jobs (3.12, 3.13, 3.14 and 3.15) completed unit-test, integration-test and report steps successfully.
- Prek workflow: successful. The configured workflow skips `ty`; do not interpret this as a passing type-check run.
- Latest recorded local test result in the project work: 457 unit tests and 6 integration tests passed. This is separate from the GitHub Actions evidence above.

### Real album: JOYRYDE — *BRAVE*

Roger Montgomery was added as an individual artist in both `ARTIST` and `ARTISTS` on tracks 7 and 15. This validates the title-derived featured-artist rule in a real tagging workflow.

### Real album: Bicep — *Isles*

The 2026-12-30 runtime log reports successful processing and final verification of all 10 M4A tracks:

- The US Apple Music edition (2021-01-22, 10 tracks) was selected with 100/100 confidence.
- Track titles/positions and comparable durations matched; album, artist and year matched.
- Existing richer genre values were preserved.
- Featured artists were represented individually on applicable tracks.
- Metadata, artist tags, explicitness and embedded artwork were reported verified on all tracks.
- The 100,000-pixel artwork request failed with HTTP 400; the 10,000-pixel request succeeded using the cached Apple artwork resource.
- Adaptive animated-artwork conversion saved a 670×670, 24 FPS WebP at 18.33 MB, below the strict 20 MB ceiling. The original MP4 was retained.

The runtime log confirms successful processing and verification reporting. It does not provide a separate full frame-by-frame duration comparison, so no stronger animation-timing claim is made here.

## 3. Implemented product behaviour

### Local metadata-coverage issue

`inspect_local_album()` reads `album`, `albumartist` and `artist` from every supported audio file. It currently collects only non-empty values before checking consistency. Missing ALBUM values are ignored, and if at least one track has ALBUMARTIST, track-level ARTIST values from files lacking ALBUMARTIST are not reconciled with that subset. The resulting `LocalAlbum` retains one aggregate album/artist value but not the number of files that supplied it. Partial coverage can therefore look complete.

The next hardening task is to preserve per-file coverage (or equivalent counts/missing-value state), distinguish a genuinely absent album artist such as a compilation from incomplete tagging, and ensure the automatic-selection gate uses sufficient evidence.

### Intentional track-title normalization

`_normalize_track_title()` deliberately removes parenthetical/bracketed annotations and featured suffixes before core-title comparison. This tolerates differences between local title formatting and Apple's catalogue title; it does not assert that featured-artist strings are identical. The existing test where Apple supplies a featured suffix absent locally is valid and should remain. Album/artist identity, exact disc/track position, track count and available duration evidence provide the surrounding edition checks. Do not treat suffix asymmetry alone as a mismatch or release blocker.

### Tagging and artist credits

1. Preserve an already-complete composite `ARTIST` display credit exactly, including spelling, punctuation and order.
2. If `ARTIST` is lead-only while trusted structured credits establish multiple participants, write each participant as a separate `ARTIST` value in the same order as `ARTISTS`.
3. Never split names using punctuation or infer individual artists from a display string.
4. Include valid featured/cameo contributors and avoid losing identities already present in structured tags.
5. If identity mapping is ambiguous, require review rather than guess.

Album-artist identities remain separate from track-artist identities. Do not derive `ALBUMARTISTS` from track `ARTISTS`.

### Conversion and artwork

- The GUI offers AAC 400 kbps and ALAC conversion options for FLAC inputs.
- FFmpeg/FFprobe are resolved through the managed dependency layer; the portable build bundles them.
- Static artwork is embedded in supported audio files.
- Animated Apple Music artwork is an optional sidecar workflow. Conversion uses an adaptive size/frame-rate strategy to stay under the 20,000,000-byte limit, with a minimum 640-pixel short edge and no upscaling. The source MP4 is retained as `cover-animated-original.mp4`; the generated WebP is stored separately.
- Animated artwork relies on an undocumented Apple endpoint. Failure of this optional path must not invalidate otherwise successful audio tagging.

### Lidarr integration

The source implementation includes local Lidarr configuration discovery and API diagnostics; import event monitoring and history discovery; event deduplication and FIFO ordering; a persistent deferred queue; explicit user-controlled resumption; a MusicBrainz readiness rule; a Windows Task Scheduler wake-up bridge; and diagnostic logging.

The MusicBrainz readiness rule is exact: if every supported track has at least one readable embedded MusicBrainz field, continue immediately. If any are missing/unreadable, wait once for six seconds and then continue; there is no polling or second readiness check.

Previously deferred work remains idle until explicitly resumed. Nova Tag must not move accepted albums into the main music library or change Lidarr monitoring state automatically.

The source/development workflow has been reported operational by the user. The portable executable's exact hand-off and configured Windows service identity still need final acceptance.

## 4. Packaging state

The repository contains:

- `NovaTag.spec`: PyInstaller one-folder application definition.
- `tools/build_windows_portable.py`: Windows-only one-folder build, FFmpeg/FFprobe bundling and GUI startup smoke test.
- `tools/portable_bootstrap.py`: self-extracting launcher that safely extracts the application payload beside itself and starts `NovaTag.exe`.
- `.github/workflows/build-windows.yml`: manually triggered one-folder build artifact workflow.
- `.github/workflows/beta-release.yml`: manual/tag-triggered beta workflow that runs tests, builds the payload, creates a self-extracting EXE and publishes a prerelease for matching beta tags.

The presence of these scripts is not final portable acceptance. Clean-folder startup, relocation, persistence, dependency and packaged Lidarr tests remain. See [PORTABLE-RELEASE-CHECKLIST.md](docs/PORTABLE-RELEASE-CHECKLIST.md).

## 5. Remaining work and milestone

One targeted source-level hardening task remains before final packaging: preserve local ALBUM/ALBUMARTIST tag coverage and distinguish incomplete tags from legitimate compilation/no-album-artist cases. The intentional featured-suffix normalization is not a defect and should remain unchanged.

After the coverage fix:

1. Run the full regression suite and Prek.
2. Run the final portable Windows build from the intended `main` release commit.
3. Test first launch in a new empty folder without relying on the development `.venv` or system Python.
4. Test moving the portable folder and verify that application state and managed dependencies behave as documented.
5. Validate manual album processing, conversion, static artwork and animated artwork in the portable build.
6. Validate the packaged Lidarr hand-off, Task Scheduler wake-up, permissions and actual configured process identity.
7. Prepare final release notes and SHA-256 checksum, then publish the first release after acceptance.

## 6. Repository and development rules

- The designated repository and `main` branch are authoritative.
- Use `main` as the sole active development branch.
- Preserve the existing `novatag` Python import namespace and CLI/package metadata for now. The desktop product/executable is Nova Tag; changing the underlying package name is a separate compatibility/migration decision and is not required for portable packaging.
- Do not create backups automatically before every code change. Assess risk and ask first when a separate backup is genuinely relevant.
- Do not rebuild the portable executable for routine source-only changes; build it for packaging and acceptance.
- Use copied/staged albums for tests. Never use destructive tests against the user's only copy of real music.
- Deferred Lidarr work remains idle until explicitly resumed. Cancellation must not silently restart processing.
- Do not move accepted albums into the main library or change Lidarr monitoring state automatically.
- Distinguish source implementation, automated test coverage, user-confirmed behaviour and portable/release acceptance in all status claims.

## 7. Related intake workflow — Soularr (separate project)

A separate intake workflow may be used alongside Nova Tag. Its repository, local configuration and filesystem locations are intentionally not identified in this public project status document.

Example local paths shown in public-facing documentation or examples must use fictional placeholders, such as:
- Input folder: `<MOCK_INPUT_DIRECTORY>`
- Completed folder: `<MOCK_COMPLETED_DIRECTORY>`
- Staging folder: `<MOCK_STAGING_DIRECTORY>`
