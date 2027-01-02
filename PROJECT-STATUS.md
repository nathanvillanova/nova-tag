# Nova Tag — Project Status

**Last updated:** 2027-01-02  
**Project identity:** NovaTag (Python package, CLI, runtime identity and executable)  
**Desktop application title:** Nova Tag | Enhanced Apple Music Tagging  
**Active branch:** `main`  
**Release state:** Development; album matching, artist-credit reconciliation, international storefront discovery, MP3 artwork verification and explicit-content reconciliation have passed automated validation and real-library acceptance tests. Portable/release acceptance remains in progress.

## 1. Identity refactor

The application package and internal identity have been renamed to `novatag`.

- Python package: `src/novatag/`
- Python distribution: `novatag`
- CLI command: `novatag`
- Import namespace: `novatag`
- Plugin entry-point groups: `novatag.file_types` and `novatag.commands`
- Runtime environment variable: `NOVATAG_DATA_DIR`
- Portable executable: `NovaTag.exe`
- Desktop window title: `Nova Tag | Enhanced Apple Music Tagging`

There is no settings/data migration requirement for this single-user project. The current source tree is intended to contain only the new project identity. The Windows validation workflow runs a repository-wide tracked-file identity check.

## 2. Current implementation

Nova Tag's core tagging, artwork, review and Lidarr source workflows are implemented.

- Apple Music catalogue search, edition selection and track matching.
- MP3 and M4A tagging, artist-credit policy, genres, release dates and explicit-content metadata. Track and album artist credits are reconciled across Apple Music, existing embedded tags and MusicBrainz. Richer individual credits are retained; display tags are expanded only when they omit known artists. Combined credits are expanded only when they uniquely match known whole artist names, and album-wide evidence is used to complete missing track credits without blindly splitting genuine compound names.
- Album matching compares core titles and ignores recognized trailing release descriptors, while also comparing title variants to infer additional parenthetical, bracketed or separated descriptive suffixes. Minor spelling/wording differences can be accepted only when the album title, artist, year, exact track count, unique positions and at least 90% of comparable durations independently corroborate the edition. Meaningful title differences are not automatically excused. A wrong track count receives a stronger score penalty so an otherwise similar expanded/shortened edition ranks clearly below the exact-count match.
- Artist credits from Apple Music, existing embedded tags and MusicBrainz are merged rather than replaced. The richer set of individual track artists and album artists wins. ARTIST/ARTISTS and ALBUMARTIST/ALBUMARTISTS are expanded into individual values only when the display credit omits one or more known individual identities; complete display credits remain unchanged when their structured tags already contain the same artists.
- M4A read-back verification accepts the 8-byte signed integer representation Mutagen uses for large Apple catalogue IDs, as well as the usual 4-byte form.
- FLAC conversion to AAC M4A 400 kbps or ALAC.
- Static cover-art embedding and optional Apple Music animated artwork retrieval/conversion.
- Persistent processing state and user preferences.
- Lidarr import monitoring, event handling, deferred FIFO queueing, user-controlled resumption and diagnostic logging.
- Optional MusicBrainz artist-credit enrichment using release IDs already embedded in files. MusicBrainz is supplementary: Lidarr's existing MusicBrainz-derived tags and Nova Tag's Apple Music tagging remain usable when the lookup service is unavailable.
- MusicBrainz requests within one Nova Tag process are serialized and spaced by at least 1.1 seconds. Transient HTTP/network failures use exponential backoff; HTTP `Retry-After` seconds or dates are respected. This cannot coordinate with Lidarr or other applications sharing the public IP, so MusicBrainz enrichment remains best-effort and must never block album tagging.
- Windows dependency management and portable packaging.

The desktop application title is exactly **Nova Tag | Enhanced Apple Music Tagging**. The Python package and CLI use the compact identifier `novatag`.

## 3. MusicBrainz reliability

MusicBrainz enrichment is an optional supplementary lookup. Lidarr has already applied MusicBrainz metadata to imported tracks, and Nova Tag reads the embedded release ID to retrieve structured individual artist credits. If the lookup fails, Nova Tag keeps the metadata already present and continues Apple Music tagging; a failed enrichment is not a failed album operation.

The request client now serializes requests within the Nova Tag process, uses a conservative 1.1-second minimum interval (including failed attempts), applies exponential backoff to transient HTTP and network errors, and honours valid `Retry-After` values in either seconds or HTTP-date format. The process-local limiter cannot coordinate with Lidarr or other clients behind the same public IP. The request-pacing regression tests passed on Python 3.12–3.15, and the Windows validation suite passed. Portable build acceptance remains separate.

## 4. Recent album-processing fixes

The 2027-01-01 Dune: Part Three test exposed two independent issues:

- Lidarr supplied the core title “Dune: Part Three”, while Apple Music appended “Original Motion Picture Soundtrack”. Album comparison now ignores a wider set of recognized release descriptors (including Single, EP and soundtrack labels), not just this Dune-specific wording. The normalizer preserves meaningful parenthetical title text.
- The Apple catalogue track ID exceeded the 32-bit range. Mutagen saved the M4A integer atom using its supported 8-byte representation, but Nova Tag's independent read-back check incorrectly forced a 4-byte conversion. Verification now decodes the serialized integer at its actual supported width.
- The next Dune run selected the correct edition and matched all 16 tracks, but the artist safety check stopped because existing `ARTIST` (`Timothée Chalamet`) and `ARTISTS` (`Timothée Chalamet & Hans Zimmer`) values did not reconcile. The previous workaround preserved both fields unchanged, leaving Hans Zimmer out of the individual artist list. Album-wide reconciliation now uses Apple catalogue track credits, the album artist and repeated track-level evidence to complete missing names. It never blindly splits an ampersand: combined values are expanded only when there is one unique decomposition into known complete artist names. An album artist is added to missing track credits only when independently credited on at least half the album (and at least two tracks). The 2027-01-02 real-album retest succeeded: tracks 7 and 16 had their missing artist credits completed, and Nova Tag verified all 16 M4A files before publishing them. Track 16 was confirmed to contain both Timothée Chalamet and Hans Zimmer.

Regression tests cover the Dune title suffix, large Apple catalogue ID, missing standard ARTIST credit and missing structured ARTISTS credit. The title/ID fixes are in commit `d1141789f10fa5bbcd016d84021133b1f141f74c`; album-wide artist reconciliation is in commit `cb14cdb7bf23dcaab20687ce40d8d9465f30a96f`. The reconciliation no longer uses the preservation-only workaround.

## 5. Wanda Sá matching and richer-credit correction

The 2027-01-02 Wanda Sá — *Swingueira* test exposed two artist-credit issues:

- Apple Music returned Wanda Sá, while MusicBrainz supplied Wanda Sá and Roberto Menescal. The candidate had matching album title, all 13 track titles and positions, and all 13 comparable durations, but the artist-display difference downgraded the score and forced manual selection. Complete core evidence now makes this a full match; a low-scoring alternative cannot force a manual choice.
- Artist credits from Apple Music, existing embedded tags and MusicBrainz are merged. The richest individual track and album artist sets are retained. ARTIST/ARTISTS and ALBUMARTIST/ALBUMARTISTS are expanded only when the display credit omits known contributors. When the display is already complete and the structured tags contain the same artists, the display is left unchanged. Both MP3 and M4A writers and read-back verification support multi-value ALBUMARTIST output.

Regression coverage includes a full match despite differing album-artist credits, automatic selection with a weak alternative, richer MusicBrainz/existing credits, conditional track and album display expansion, and preservation of complete combined display credits. The full Python test matrix passed on 3.12–3.15, Prek passed, and Windows validation passed, including the one-file executable smoke test. The dedicated portable build passed in run `53281155594`; artifact `NovaTag-Windows-Portable` (ID `18459580965`) expires 2027-01-09. The code is committed through `4ae94a9d`.

The MP3 artwork verification now identifies the expected front-cover image by its payload and canonical MIME type, while allowing unrelated embedded pictures (for example, a back cover) to remain. Regression tests cover JPEG MIME aliases and reject an incorrect front cover.

## 6. Track-title annotations and international storefront discovery

The 2027-01-02 *Apoteose ao Samba* test exposed two catalogue matching gaps:

- Track-title comparison ignores recognized descriptive additions such as “Medley”, “Pot-Pourri”/“Potpourri”, featured-artist credits and version labels. Pairwise comparison also infers additional bracketed/parenthetical/separated suffixes when removing the tail produces the same core title. Minor spelling/wording differences are measured rather than treated as automatic failures; they are accepted only with exact album identity, exact track count, unambiguous positions, matching year/artist and at least 90% comparable-duration agreement. This preserves the Apple title as the tag value while allowing catalogue spelling to improve local tags.
- Apple Music discovery is no longer US-only. It searches the supplied storefront first and also checks Brazil, Portugal, the US, UK, Spain and Saudi Arabia; artist catalogue discovery prioritizes the supplied storefront, Brazil and Portugal. Candidate track listings are retrieved from the storefront where each candidate was found.
- Direct Apple Music URLs continue to use the storefront in the URL (for example, `/sa/`) and validate the full track list after annotation normalization. A rejection now reports the local and Apple title at each mismatching disc/track position rather than only a generic failure.

Regression tests cover Medley/Pot-Pourri annotations in prefixes, suffixes and extended labels, meaningful title words, multi-storefront discovery and Saudi-storefront URL validation. Manual Apple Music URL validation uses the same normalizer as automatic edition scoring, so it cannot reintroduce a stricter title check. Python 3.12–3.15 tests, Prek, Windows full validation and the one-file portable smoke test passed at commit `c759e73a`. The dedicated portable artifact is `NovaTag-Windows-Portable`, artifact ID `18459297917`, from run `53283223715`; it expires 2027-01-09. The *Apoteose ao Samba* real-library retest subsequently passed on 2027-01-02; see section 11.

## 7. Validation and packaging

The identity refactor was completed in commit `f9386be173769b4555972d992b8e629e550b08d0`.

- The package builds as `novatag`.
- Imports from `novatag.gui` and `novatag.cli` passed.
- The `novatag --help` CLI check passed.
- The first complete Windows test attempt reported 450 passed and 9 failed. Those nine tests require FFmpeg/FFprobe, which were not installed in that temporary validation job; this was a CI setup omission, not an import or package-rename failure.
- A dedicated Windows validation workflow now installs the managed FFmpeg/FFprobe dependency, runs the complete test suite and Prek, checks all tracked files for the former identifier, builds the one-file executable and smoke-tests the portable/Lidarr paths.
- The existing Linux test matrix and Prek workflows are also being rerun after the refactor.
- Previous validated source commit: `c921c7a991f0484956d2c3ed33d1872e102410f4`.
- For that commit, Python 3.12–3.15 tests, Prek, Windows full validation, one-file portable build and smoke test all passed.
- Windows validation artifact: `NovaTag-Windows-Portable`, run `53218452825`, artifact ID `18431684311`.
- Dedicated portable build artifact: `NovaTag-Windows-Portable`, run `53218452919`, artifact ID `18432678009`.
- Automated validation and the real Dune album retest both passed. The portable log confirms 16/16 files were verified and published successfully, including completed artist credits on tracks 7 and 16.
- Track and album artist reconciliation now merges Apple Music, existing embedded tags and MusicBrainz credits. The display fields are expanded to individual values only when needed to preserve all known artist identities.

## 8. Portable application design

The intended distribution is one actual application executable: `dist/NovaTag.exe`. It is not an outer launcher that extracts a second application executable.

- FFmpeg/FFprobe and required support resources are bundled inside the one-file application and extracted internally at runtime as needed.
- Writable application state and the Lidarr Custom Script are stored in `RuntimeData` beside the executable.
- The executable itself is Nova Tag; there is no second Nova Tag application EXE.
- The build smoke test checks first launch, persistence across relaunch, a single-EXE distribution and headless Lidarr event/API paths.

## 9. Remaining acceptance work

1. Confirm clean-folder launch and moving the portable folder to another location.
2. Validate representative album processing, conversion, static artwork and animated artwork in the latest portable build.
3. Validate the packaged Lidarr hand-off, Task Scheduler wake-up, permissions and actual configured Windows process identity under the latest build.
4. Inspect the final `NovaTag.exe` and record its SHA-256.
5. Publish release notes and the executable checksum only after acceptance.

## 10. Project rules

- The designated repository and `main` branch are authoritative.
- Do not create backups automatically; ask first when a separate backup is genuinely relevant.
- Use copied/staged albums for tests. Never run destructive tests against the user's only copy of real music.
- Deferred Lidarr work remains idle until explicitly resumed.
- Do not move accepted albums into the main music library or change Lidarr monitoring state automatically.
- Distinguish source implementation, automated test coverage, user-confirmed behaviour and portable/release acceptance in all status claims.


## 8. Apple Music content-rating reconciliation

Apple exposes collection-level explicitness separately from each track's explicitness. Nova Tag now reads both values instead of relying exclusively on `trackExplicitness`.

- Collection-level values are collected from the album result and track lookup rows. Any explicitly rated track makes the aggregate album rating explicit, even when the collection itself is marked clean.
- Track-level explicit ratings always take precedence over a clean collection rating.
- Track-specific ratings remain authoritative when present. The collection rating is used only when an individual track has no usable rating.
- Conflicts are logged with disc, track, title, collection rating and track rating so incorrect catalogue data is visible during diagnosis.
- The collection is not treated as wholly clean when any track is explicitly rated.

Regression tests cover explicit track versus clean collection conflicts, collection-level fallback for missing track ratings, and conflicting collection values. Apple documents album and song content ratings separately and describes explicit/clean alternates in its Music API. This is a general catalogue-consistency safeguard, not a Malibu-specific exception.


## 9. January 2 acceptance fixes — Apoteose diagnostics and explicit ratings

Commit `4475ef5de648df9c78c19b837ce62315a400970e` includes the Apple Music collection/track content-rating reconciliation and the Apoteose one-track near-match verification fix.

- The Apoteose candidate selector and the later manual-selection verification now use the same acceptance helper. A strong 13/14 match is eligible only when all 14 positions are present and unambiguous, album title/artist/year match, and at least 90% of comparable durations agree. The candidate must also clear the score and ranking-margin thresholds.
- Candidate diagnostics include each mismatching disc/track position, raw local and Apple titles, and normalized core titles. Missing Apple positions are identified explicitly. Direct URL rejection includes the same detail.
- The earlier mismatch-diagnostics test failure was an outdated expected normalized title. The normalizer correctly removes the Medley annotation, so the expected core value was corrected. The latest Windows full validation passed all 488 tests; the stale assertion is no longer failing.
- Apple collection explicitness is now modelled separately from per-track explicitness. An explicit track remains explicit when the collection is marked clean; missing track ratings can use the collection value; any explicit track makes the aggregate album rating explicit. Catalogue conflicts are logged with track positions and names.
- Prek passed. Windows validation passed, including the 488-test suite, identity check, and executable smoke test. The dedicated one-file portable build succeeded; artifact `NovaTag-Windows-Portable`, ID `18460818815`, from run `53287642137`, expires 2027-01-09.
- Python 3.14 and 3.15 matrix jobs passed. Python 3.12 and 3.13 were still at the FFmpeg installation step when this status was recorded; do not mark the full matrix green until those jobs complete.

Real-library acceptance remains pending for *Apoteose ao Samba* and *Malibu* using this portable. The Swingueira MP3 artwork fix already passed the user's real-library retest (13/13 tracks verified and published).


## 11. January 2 real-library acceptance — Apoteose ao Samba

The user's 2027-01-02 portable retest of Mauro Diniz — *Apoteose ao Samba* (Apple Music catalogue ID 1443361282, Brazil storefront) completed successfully.

- Nova Tag automatically selected the correct 14-track Brazilian edition with a score of 97.1/100.
- The diagnostic identified the sole title difference precisely: disc 1, track 11 — local `Lua do Meus Sonhos`; Apple Music `Lua Dos Meus Sonhos`. This minor wording variation did not prevent the strong edition match.
- The candidate had 13/14 track-title matches at the correct positions and 13/14 comparable duration matches. The unified automatic/manual acceptance gate allowed the candidate and metadata retrieval proceeded.
- Apple Music artist credits and MusicBrainz enrichment were reconciled with existing metadata. Album-wide evidence completed missing artist credits on seven tracks.
- All 14 MP3 files were staged, their saved tags verified, and the validated files published. Metadata, artist tags, year, genres and embedded artwork passed verification; album finalization completed successfully.
- The new mismatch diagnostics proved useful in the real run by naming the exact disc/track position and showing both raw and normalized title values. No further source change was needed for this test.

Real-library acceptance also passed for Wanda Sá — *Swingueira*: all 13 MP3 tracks were verified and published, including embedded artwork. Dune: Part Three previously passed its 16-track M4A retest, including artist-credit reconciliation. These are user-confirmed runtime results, distinct from automated test coverage.

The Malibu explicit-rating change is included in the same portable build but still requires a real-library retest. The Python 3.12 and 3.13 matrix jobs were still pending at the last recorded CI check; Python 3.14/3.15 and Windows validation passed. Do not mark the entire matrix green until the remaining jobs are confirmed.


## 12. January 2 real-library acceptance — Malibu content rating

The user's 2027-01-02 Malibu test completed successfully as a tagging operation, but Apple Music's supplied content rating did not match the album's commonly understood explicit status.

- The 16-track US edition (catalogue ID 1074098515) scored 95.6/100. A 17-track edition scored 95.0/100 and matched all 16 local durations, but had one extra catalogue track. Nova Tag correctly left the close candidates for manual selection rather than silently choosing between them.
- After the user removed the existing ITUNESADVISORY values, Nova Tag wrote value 2. The repository mapping defines 0 as notExplicit, 1 as explicit and 2 as cleaned (clean). This confirms the value was actively written, not merely retained from the old files.
- The selected catalogue result supplied a clean classification; the log did not show an explicit track rating for this edition. The user also reports that Apple Music's public album page does not mark these tracks explicit.
- All 16 M4A tracks passed the final metadata, explicitness and artwork verification, and album finalization completed. The per-track verification log currently does not print the actual ITUNESADVISORY value, so the user's independent tag check was needed to identify the written value.
- The user considers this a one-off catalogue-data limitation and does not want a second explicitness-detection method implemented at this stage. Revisit only if another concrete case demonstrates the same problem. Do not add a Malibu-specific exception or infer explicitness solely from an album's reputation.
- This is a successful processing test, not confirmation that the catalogue's clean rating is factually correct.


## 13. January 2 track-title matching robustness

The GOLDEN failure review identified that the correct 11-track edition was ranked first but rejected because two Apple catalogue titles carried “Explicit Ver.” and “Clean Ver.” suffixes. The previous one-mismatch gate also risked blocking future albums with more than one small spelling difference.

- The annotation recognizer now includes explicit/clean version labels.
- Pairwise title comparison can infer a descriptive trailing addition from its structure (parentheses, brackets or a separated suffix) when removing that tail yields the same core title. This avoids relying only on a growing hard-coded vocabulary.
- Non-identical core titles are compared for spelling similarity. Minor variations are accepted only when album title, album artist, release year, exact track count, unambiguous track positions and at least 90% of comparable durations all corroborate the same edition. A genuinely different song title or weak duration evidence remains a rejection.
- Similar title variations contribute proportionally to candidate score instead of being treated as full mismatches. Apple Music's original title remains the metadata source, so accepted spelling corrections are written to the files.
- A track-count mismatch now loses 10 points per missing/extra track (rather than 5), ensuring a one-track or expanded edition ranks meaningfully below an exact-count candidate. Automatic selection still requires exact track count.
- Regression tests now cover the GOLDEN 11-track shape with explicit/clean Seven variants, wrong-count alternatives, inferred arbitrary parenthetical additions, multiple minor spelling differences, and rejection of a genuinely different title when duration evidence is weak.

Implementation commits: `1637890d` (corroborated variation gate and count penalty), `fc8e3eec` and `51e66891` (pairwise suffix inference), `9ad3ba0e` (weighted title scoring), and `a44b9162` / `2c0dc51e` / `b95faa19` / `4fa33b92` / `025ba75f` / `4ba9ec0b` / `c9e7432b` (regression tests and formatting).

**Validation status:** Python 3.12, 3.13, 3.14 and 3.15 test matrix passed on commit `c9e7432b`. Prek passed. Windows validation passed the identity check, complete test suite, repository quality checks and one-file executable smoke test. The dedicated portable build/smoke-test workflow also passed. Windows validation artifact: `NovaTag-Windows-Portable`, ID `18466219364`, run `53300219676`; dedicated portable artifact: ID `18465419564`, run `53300219684`. Both expire 2027-01-09. No real-library GOLDEN retest has been performed yet.


## 14. January 2 real-library acceptance — GOLDEN and single-cover enforcement

The user's 2027-01-02 GOLDEN retest succeeded with the portable build.

- Nova Tag automatically selected the correct US 11-track edition (Apple catalogue ID 1709554767), scoring 100/100. All 11 titles and positions, all 11 comparable durations, album title, album artist and release year matched.
- The Apple catalogue's `Seven (Explicit Ver.)` and `Seven (Clean Ver.)` titles were applied to tracks 3 and 11. The 11 M4A files passed saved-tag and embedded-artwork verification and were published successfully.
- Apple artwork retrieval first received HTTP 400 for the 100000px request, then succeeded using the 10000px request. This confirms the existing size fallback worked. Animated artwork was also downloaded and saved separately as `cover-animated.webp`; this sidecar is separate from the single static cover embedded in each audio file.
- The log reported successful processing and finalization. It did not enumerate the number of embedded covers per file, which prompted a stricter writer-side and read-back invariant.

Single embedded cover enforcement:
- MP3 writing now deletes every ID3 APIC frame (front, back, other and described frames) before adding the one Apple Music front cover.
- MP3 read-back verification now fails unless the file contains exactly one APIC frame and that frame matches the downloaded Apple image.
- M4A writing explicitly removes the existing `covr` atom before assigning a one-item Apple Music cover list. Existing MP4 verification already checks for exactly one raw `covr` entry containing exactly one image matching the downloaded bytes.
- Regression tests seed files with multiple existing pictures/covers and verify replacement leaves only the Apple image.
- If Apple artwork retrieval fails, tagging is aborted before files are changed; existing embedded covers remain untouched.

Implementation commits: `aa83c496` (MP3 writer), `71c8de5c` (MP4 writer), `71727bb1` / `06fde82e` (writer regression tests), and `e1fee46e` / `bc55e60d` (test fixture and strict MP3 read-back verification).

Automated validation for this single-cover change is pending. The GOLDEN real-library run predates this latest enforcement change; a fresh portable build and a representative multi-cover retest are still required before marking the new invariant user-verified.


### Single-cover validation follow-up (2027-01-02)

The first CI run exposed one stale MP3 read-back test that still expected a back-cover APIC frame to remain. That expectation contradicted the agreed single-cover invariant. The fixture now contains only the Apple Music image while retaining JPEG MIME-alias coverage. Prek also identified a formatting-only issue in the new MP3 writer test; that whitespace has been corrected. The first portable build passed, but the test suite and Windows validation required a fresh CI run. The follow-up run on commit `df614381ce566aa909bd9cd53669d9b7830cca3f` passed all four workflows: Tests, Windows validation, Prek checks, and Windows portable build.


The validated portable artifact is `NovaTag-Windows-Portable` (artifact ID `18467721347`), produced by Windows portable build run `53302156953` from commit `df614381ce566aa909bd9cd53669d9b7830cca3f`. It expires 2027-01-09. Automated validation is complete; real-library acceptance of the single-cover enforcement remains to be performed with this build.

## 15. January 2 single-track discovery correction

The I Remember (John Summit Remix) investigation identified a discovery gap: the exact Apple Music edition (single ID 1694391509) could be processed when its URL was supplied manually, but automatic reverse-discovery could miss it when Apple's song result exposed a combined track/collection artist credit. The previous search compared only one collection-artist field against the local album artist.

- Local track artist credits are now retained during read-only folder inspection and passed into Apple song-index discovery.
- Song discovery checks both Apple's track artist and collection artist fields, and can match a local artist as one complete identity inside a combined display credit. Exact normalized track-title matching remains required; unrelated artists are filtered out.
- Reverse song discovery now checks the same international storefront set as album text discovery, beginning with the user's selected storefront. It searches both the full local track title and its normalized core title when descriptive annotations such as remix/version labels are present. Results must still match the original local title after annotation normalization and the local artist credit, so the broader query does not admit a different song.
- The album candidate and full edition validation rules are unchanged. This improves candidate discovery only; it does not relax track-count, position, title, duration, ambiguity or manual-URL validation.
- Regression tests cover retaining local track artist metadata, combined Apple artist credits, full-title/core-title search, rejection of a different core track title, and international storefront coverage.
- Implementation is on branch fix/single-track-apple-discovery, latest code commit `da93e4995d3421347401d785cba535e746273a28`. Regression coverage includes local track-artist preservation, combined Apple artist credits, full-title/core-title search, rejection of a different core title, and storefront coverage.
- Validation passed: Python 3.12, 3.13, 3.14 and 3.15 test matrix; Windows full test suite (497 passed); Prek; Nova Tag identity check; managed FFmpeg/FFprobe setup; and the Windows one-file portable build and smoke test.
- Portable artifact: `NovaTag-Windows-Portable`, ID `18488915244`, from Windows validation run `53353633398`. SHA-256: `115601e22bfbde217517a2bb7fd35f88e8e90bf2f6e9c88e08ceb2785fa63e95`. Expires 2027-01-09.
- The pull request remains open and unmerged. Real-library acceptance is still required: test the portable with the folder containing the failed remix case and confirm the automatically selected edition. Do not merge until that test is confirmed.


## 16. January 2 collaborative-release discovery follow-up

The real-folder retest still omitted the correct I Remember (John Summit Remix) Single. The log showed that automatic discovery presented unrelated deadmau5 catalogue releases, while the official Apple Music URL validated the intended one-track edition at 100/100. Apple credits the release to deadmau5 and Kaskade, so it is not present in the exact deadmau5-only artist catalogue results.

- Keep the existing title-only Apple song search and exact normalized title/artist filtering.
- When that search returns no valid candidate, retry the same title with the local artist credit included in an unrestricted song search. This is a general discovery fallback for collaborative releases and catalogue search ranking; it does not add a release ID or URL exception.
- Added a regression test using the real Apple collection ID 1694391509 and combined artist credit. It verifies the fallback query and that the collaborative Single is recovered.
- Full edition validation and automatic-selection confidence rules remain unchanged. The new fallback only improves candidate retrieval.
- CI and portable build validation are pending for this follow-up.


## 17. January 2 Apple song-search candidate merge

The artist-assisted song query now always runs alongside the original title-only query, even when the first query returns one or more valid candidates. Both result sets are filtered using the same normalized local track title and artist-credit checks, then merged and deduplicated by Apple collection ID. This ensures downstream edition scoring can compare candidates surfaced by either search rather than prematurely stopping at the first non-empty result set.

- Added regression coverage where the title-only query returns an incomplete candidate set and the artist-assisted query adds the correct collaborative Single while repeating an existing candidate.
- Added explicit deduplication coverage for the same collection appearing in both query responses.
- Exact track-title and local artist-credit filtering remains in place. Edition scoring, track-count/position checks, duration checks, ambiguity handling and manual URL validation are unchanged.
- Validation completed successfully on January 2, 2027: the Python test matrix passed on 3.12, 3.13, 3.14 and 3.15; Prek checks passed; Windows validation, one-file portable build and smoke test passed. Portable artifact: `NovaTag-Windows-Portable`, artifact ID `18488922743`, SHA-256 `58427e69f3496d5e3d99df5cf6a4595092b4ec297cdf8fd7bfb7878ca4072eef` (expires January 9, 2027).



## 18. January 2 DuckDuckGo Apple Music fallback

The second real-folder failure showed that the Apple artist-catalogue enumeration could fill the 50-candidate shortlist with unrelated releases before full track validation. The new fallback addresses both discovery and shortlist quality.

- Added an isolated DuckDuckGo HTML search provider. It runs the user's two queries in order: `Apple Music {main artist} {full release title}`, then `Apple Music {main artist} {core release title}`.
- The provider extracts only official HTTPS `music.apple.com` album/song links, unwraps DuckDuckGo redirect URLs, and deduplicates IDs. Search result snippets are not treated as metadata evidence.
- Every discovered ID is resolved through Apple's iTunes lookup API. Song IDs are first resolved to their collection ID; the collection and full track listing are then retrieved from Apple.
- DuckDuckGo runs only when Apple's initial candidates contain no credible edition (strong score, matching core album title, exact track count, unambiguous positions and acceptable track-title evidence). A search-provider or lookup failure does not interrupt normal Apple discovery.
- Broad artist-catalogue candidates are now ordered by normalized core release-title match before the shortlist limit, preventing unrelated catalogue entries from displacing a likely edition.
- Apple album-artist matching now recognizes the local main artist as one complete identity inside a combined Apple credit (for example, `deadmau5 & Kaskade`), rather than requiring exact whole-string equality. Regression coverage confirms this is a valid artist match.
- All discovered candidates still pass the existing album/track scoring and confidence rules. DuckDuckGo does not select or approve a release.
- Regression tests cover redirect unwrapping, album/song ID extraction, URL host/path validation, duplicate results, snippet URLs, the exact full/core query sequence and recovery of the known collaborative Single through Apple's lookup response.
- Implementation is on `fix/single-track-apple-discovery`. Validation completed successfully on January 2, 2027: Python test matrix 3.12–3.15, Prek, Windows full test suite, repository quality checks, one-file portable build and smoke test all passed. Portable artifact: `NovaTag-Windows-Portable`, artifact ID `18490601944`, SHA-256 `e2c9bbe6ce3ce6d1d9415eeb67ee5248e3e9cba891f06ff040a6d1f5e65cac65` (expires January 9, 2027). The build contains source commit `600a799`; subsequent branch changes only updated Project Status and PR description. Live DuckDuckGo network behaviour and real-library acceptance remain pending. Real-library acceptance is also pending; do not merge PR #2 until the user confirms the new portable finds the correct release.
