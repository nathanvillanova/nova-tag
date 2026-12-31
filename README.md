# Nova Tag | Enhanced Apple Music Tagging

Nova Tag is a Windows desktop application for reviewing and preparing music albums with Apple Music catalogue metadata. It supports a manual desktop workflow and an optional Lidarr post-import integration.

## Current capabilities

- Apple Music album/edition search, track matching and metadata review.
- MP3 and M4A tagging, including artist-credit policy, genres, release dates and explicit-content metadata.
- FLAC conversion to M4A (AAC 400 kbps or ALAC) before final tagging.
- Static cover-art embedding and optional Apple Music animated artwork retrieval/conversion to WebP.
- MusicBrainz enrichment, persistent edition approvals and completed-album state.
- Lidarr import monitoring, event handling, deferred FIFO queueing, user-controlled resumption and diagnostic logging.
- Windows dependency management and portable packaging/build tooling.

The core source workflows and automated regression suite are in place. The album matcher intentionally compares normalized track-title cores, allowing Apple catalogue suffixes such as featured credits to differ from local title formatting. A separate local-tag coverage issue remains: missing ALBUM/ALBUMARTIST values are not consistently represented as incomplete evidence. The latest GitHub Actions run on the current code revision passed unit and integration test tasks on Python 3.12, 3.13, 3.14 and 3.15; the corresponding Prek run also passed.

**Release status:** Nova Tag is not yet a stable release. Before final portable acceptance, close the local album-metadata coverage issue, then validate clean-folder/relocated-folder operation and the packaged Lidarr hand-off.

## Documentation

- [Current project status](PROJECT-STATUS.md) — authoritative implementation state, evidence, remaining work and project rules.
- [Documentation index](docs/README.md) — current reference documents and historical/specification guidance.
- [Portable release checklist](docs/PORTABLE-RELEASE-CHECKLIST.md) — remaining packaging and acceptance gate.
- [Historical records](docs/history/) — dated records of superseded project states and completed milestones.

The root status file is the only source of truth for current project state. Test plans and design documents describe requirements or test matrices; they are not proof that every listed case has passed.

## Licence

Nova Tag is licensed under the [MIT License](LICENSE).
