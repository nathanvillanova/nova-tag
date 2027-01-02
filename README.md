# Nova Tag | Enhanced Apple Music Tagging

My personal substitute for MusicBrainz Picard.

Nova Tag gathers metadata from the Apple Music catalogue and tags music automatically. It has established rules to be able to properly tag information that the Apple Tool doesn't provide, like individual tags for artists (ARTIST, ARTISTS), and create proper links within Navidrome or your preferred music player.

MusicBrainz's library is truly great and I'm glad it exists. I understand that much of the data library is the result of contributions by users themselves and I'm thankful for all contributions. My issue with MusicBrainz is that there are often inconsistencies with the data present there in comparison to music data from streaming. It's usually not actual 'errors', that's rare, it's more so inconsistencies relating to track titles, album titles, contributing artists, release year (sometimes it's a re-release, or remastered release), etc. I had to constantly edit tags when working with MusicBrainz. With Nova Tag, I can relax and trust it to write tags that are coherent with popular streaming sites, including artist links (ARTISTS tag), high quality artwork and even animated artwork from Apple Music.

This application was built to be implemented in my Lidarr automation. It is placed at the very end, after MusicBrainz tags have been applied by Lidarr. That's when Nova Tag gathers and improves the metadata using the Apple Music catalogue and the application's rules.

Nova Tag can be used: as part of Lidarr's automation; as a standalone application to improve tags for your albums; on top of MusicBrainz Picard to improve metadata, as well as by itself.

I hope this can be helpful to you as it is to me.

Yes. This is 100% a vibe-coded project. I'm not a programmer. I'd hire one but I make 5€ an hour so... not a possibility rn.

I used ChatGPT 6 for this project and put a lot of effort into making it secure, private, and having the code meet standards set by GitHub and the programming community. Of course an actual programmer could even vibe-code this way better than I – or actually coded the thing.

For now, the GUI looks kinda like shit and I apologize for that. It's really ugly. But it's functioning correctly. It works.

Alright. That's about all text that I have personally written for this project. The rest of the text is written by ChatGPT 6 based on my instructions, and the code is entirely written by ChatGPT 6 based on my instructions.

Thank you and enjoy.

## Current capabilities

- Apple Music album/edition search, track matching and metadata review.
- In development: individual MP3, M4A and FLAC track matching against Apple's song catalogue, including exact recording-ID verification and remix/live/version safeguards.
- In development: broader album, single, EP, live, remix and compilation release metadata support where Apple's catalogue supplies the corresponding collection and track data.
- MP3 and M4A tagging, including artist-credit policy, genres, release dates and explicit-content metadata.
- FLAC conversion to M4A (AAC 400 kbps or ALAC) before final tagging.
- Static cover-art embedding and optional Apple Music animated artwork retrieval/conversion to WebP.
- MusicBrainz enrichment, persistent edition approvals and completed-album state.
- Lidarr import monitoring, event handling, deferred FIFO queueing, user-controlled resumption and diagnostic logging.
- Windows dependency management and portable packaging/build tooling.

The NovaTag package and CLI identity refactor is complete. The Windows validation workflow now checks every tracked file for former identity strings, installs the managed FFmpeg/FFprobe dependency, runs the full regression suite and Prek, and builds/smoke-tests the single-EXE portable application. The rename's first Windows test attempt passed 450 tests; nine FFmpeg-dependent tests could not run because the temporary runner had not installed FFmpeg. The corrected validation workflow is being run against the updated project. The album matcher intentionally compares normalized track-title cores, allowing Apple catalogue suffixes such as featured credits to differ from local title formatting.

**Release status:** Nova Tag is not yet a stable release. Before final portable acceptance, close the local album-metadata coverage issue, then validate clean-folder/relocated-folder operation and the packaged Lidarr hand-off.

## Documentation

- [Current project status](PROJECT-STATUS.md) — authoritative implementation state, evidence, remaining work and project rules.
- [Documentation index](docs/README.md) — current reference documents and historical/specification guidance.
- [Portable release checklist](docs/PORTABLE-RELEASE-CHECKLIST.md) — remaining packaging and acceptance gate.
- [Historical records](docs/history/) — dated records of superseded project states and completed milestones.

The root status file is the only source of truth for current project state. Test plans and design documents describe requirements or test matrices; they are not proof that every listed case has passed.

## Licence

Nova Tag is licensed under the [MIT License](LICENSE).
