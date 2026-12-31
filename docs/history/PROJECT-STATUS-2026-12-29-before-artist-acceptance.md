# Nova Tag — Historical Project Status

**Last updated:** 2026-12-29  
**Project state:** Source implementation in final validation; artist-credit rule implemented, real-album confirmation pending  
**Latest source-code change reviewed:** Preserve MusicBrainz artist ID alignment during credit normalization  
**Status document:** Snapshot of project status before the artist-credit acceptance milestone

Nova Tag's core tagging workflow and both artwork workflows are implemented, and static/animated artwork are user-confirmed working. The latest real-world Lidarr test indicates that the Lidarr integration is now operational end-to-end. The track-title artist-credit rule and its regression coverage are updated; current-branch test execution and real-album confirmation remain pending. The portable Windows build remains deferred until the source and focused tests are complete.

## Current state at a glance

| Area | State | Notes |
|---|---|---|
| Apple Music metadata matching and tagging | Core workflow working; focused artist-credit acceptance pending | Verify the implemented title-derived contributor rule on a real album. |
| Static artwork | Complete; user-confirmed | Retrieval and embedding are working. |
| Animated artwork | Complete; user-confirmed | Conversion and playback are working. Previous Windows validation covered 1024×1024 animated WebP, 391 frames at 30 fps. |
| Manual desktop workflow | Working; final validation ongoing | GUI, review flow, processing logs and copy-log actions are implemented. |
| Lidarr integration | User-reported operational end-to-end | The latest live test was reported as successful. The next Lidarr album test was planned after the tagging defect was fixed. |
| Track-title artist-credit rule | Implemented; automated re-test and real-world acceptance pending | Preserves a complete combined ARTIST display when ARTISTS already contains the same contributors; otherwise writes the full individual contributor list to both tags. Title-derived credits are appended after catalogue credits. MusicBrainz IDs are deduplicated only when their positional mapping to names is complete; partial ID lists are retained unchanged. |
| Portable Windows application | Packaging foundation exists; final build pending | Build only after source fixes and focused acceptance tests. |
| Release | Not ready | Do not describe the project as released or stable until full validation and portable acceptance are complete. |

## Completed and confirmed

### Metadata and artwork

- Apple Music catalogue matching and metadata writing have succeeded on real albums.
- Metadata readback safeguards verify that standard `ARTIST` values and structured `ARTISTS` contributor values agree in content and order.
- Existing richer artist and genre metadata is preserved where appropriate.
- FLAC inputs are converted to ALAC M4A before tagging.
- The artist-credit policy preserves a complete combined `ARTIST` display only when it represents exactly the contributors in `ARTISTS`; if `ARTISTS` has additional contributors or a title credit adds a missing contributor, both tags are written as the full individual list.
- MusicBrainz artist IDs are kept paired with names when deduplicating known repeated identities. When the ID list is partial and cannot be mapped positionally to every name, the IDs are retained unchanged rather than independently deduplicated or shifted.
- Static artwork retrieval/embedding and animated artwork conversion/playback are user-confirmed working.

### Lidarr integration

The latest real-world Lidarr test was reported as operational. The integrated source includes:

- Lidarr event handling and imported-track path validation;
- connection discovery/testing and GUI setup/diagnostics;
- a shared album-processing path for manual and Lidarr-triggered work;
- history polling, event deduplication and recovery;
- a durable FIFO queue for deferred imports;
- explicit per-album consent and separation of fresh imports from previously deferred work;
- cancellation and safe handling of interrupted processing;
- visible processing state and timestamped, copyable diagnostic logs;
- a MusicBrainz-tag readiness check for imported tracks.

**MusicBrainz readiness rule:** inspect every supported audio track for at least one embedded MusicBrainz tag field. If every track has one, continue immediately. If any track has no MusicBrainz field or cannot be inspected, wait exactly six seconds once and then continue. Do not require particular MusicBrainz identifiers, wait for a quiet period, or ask the user to approve missing tags.

The next album run was intended to validate the tagging fix while exercising the Lidarr handoff again. Do not automatically move accepted albums into the main music library or change Lidarr monitoring state.

## Open work

### 1. Confirm the implemented track-title artist-credit rule on a real album

The source implementation extracts explicit artists from `feat.`, `featuring`, `ft.` and supported remix-title forms. Missing title-derived names are appended after existing structured catalogue artist credits, without duplicating names already present. If the combined `ARTIST` display already represents every contributor in `ARTISTS`, it is preserved. If `ARTISTS` contains any contributor absent from `ARTIST`, or a title-derived contributor must be added, both `ARTIST` and `ARTISTS` are normalized to the complete individual list. MusicBrainz IDs remain attached to their known contributors; no IDs are invented for title-only credits.

Regression coverage covers extraction, ordering, duplicate prevention, preservation of complete combined display credits, extra contributors present only in `ARTISTS`, title-derived additions, same-name distinct MBID identities, safe rejection of ambiguous credits, and preservation of partial MusicBrainz ID lists. The motivating real-world example is JOYRYDE — *BRAVE*, including the track *Focus (feat. Roger Montgomery)*. Real-album confirmation remained pending at the time of this snapshot.

### 2. Run current automated and Windows acceptance tests

- The latest user-reported full Windows test run before the latest updates was **454 collected: 445 passed, 9 failed, 0 skipped**. Those failures prompted test expectation corrections and the current MusicBrainz ID-alignment safeguard. No full test run had yet been reported for the current development head.
- The continuous-integration service had no recorded run for the then-current development head. The latest listed workflow run was older and concluded with failure. Therefore the current head had no verified green CI result at the time.
- Run the full Windows test suite after pulling the final tagging fix, then repeat the real-album tagging check and the next Lidarr album test.
- Distinguish automated test results from user-confirmed real-world behaviour; do not claim the latest code passes until the run is actually completed.

### 3. Build and validate the portable application

After the tagging defect is fixed and source/test acceptance is complete:

1. Build the consolidated portable Windows application.
2. Test startup from a clean folder and a different/relocated folder.
3. Validate manual tagging and the Lidarr handoff from the portable build.
4. Confirm bundled runtime/dependencies and Lidarr handoff work outside the development environment.
5. Prepare release notes and checksums only after acceptance succeeds.

## Immediate next steps

1. Run the full Windows test suite against the current development head after pulling the latest changes.
2. Confirm the next real album's artist tags and MusicBrainz IDs.
3. Test another Lidarr album and inspect its tagging results.
4. Build and validate the portable Windows application.
5. Only then prepare a beta/release candidate.

## Development and safety rules

- Keep this file as a historical snapshot. The root project status document is the authoritative current status.
- Use the project's designated development branch for coordinated source work; do not silently switch repository accounts or workspaces.
- Keep routine development source-first. Do not rebuild or distribute the portable executable for every code change.
- Use copied/staged albums for testing. Do not alter or delete original music as part of development or acceptance.
- Deferred Lidarr imports must remain idle until explicitly resumed. Cancellation must not silently restart processing.
- Nova Tag must not move albums into the main music library or change Lidarr monitoring state automatically.
- Distinguish implemented code, automated test coverage, user-confirmed real-world behaviour and final release acceptance.
