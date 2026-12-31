# Nova Tag | Enhanced Apple Music Tagging — Metadata interoperability test plan

**Status:** Synthetic-fixture and independent-reader test matrix. It is not an execution report and must not be read as proof that every listed field is interoperable across ExifTool, Mp3tag and Navidrome. Current real-file evidence and known validation limits are recorded in [PROJECT-STATUS.md](../PROJECT-STATUS.md).
**Scope:** Synthetic MP3/M4A files only. Never use the user's music library as a reproduction fixture.

## 1. Purpose

Prove that metadata written by Nova Tag is represented correctly on disk and interpreted consistently by independent software. A successful Mutagen save or Nova Tag's own atom parser is not enough. The test must detect the class of defect where the writer and verifier agree with each other while ExifTool and Mp3tag display different values.

## 2. Canonical semantic contract

| Field | Intended meaning | Required representation/check |
|---|---|---|
| TITLE | Full selected Apple track title, including required featured-credit suffix | One standard MP4 title value; exact external-reader readback |
| ARTIST | Preserve a complete composite display credit exactly. If ARTIST is lead-only while structured credits/ARTISTS contain multiple participants, write separate ARTIST values for every participant in ARTISTS order. | Exact standard ©ART values and their order; independent-reader interpretation must match the applicable case |
| ARTISTS | Individual track artist identities in credited order | Separate values in one Nova Tag freeform field; no punctuation-based splitting |
| ALBUMARTIST | Complete display album-artist credit | One standard aART value |
| ALBUMARTISTS | Individual album-artist identities | Separate values in one freeform field |
| GENRE | Individual genre labels | Multiple distinct values, not a joined semicolon string |
| YEAR | Chosen original release year/date according to the product policy | Standard ©day value, verified through external readers |
| ORIGINALDATE / ORIGINALYEAR | Original release date/year retained as separate custom fields | Exactly one canonical field/atom for each value; no stale case variants |
| ITUNESADVISORY | Explicitness/advisory mapping | Correct MP4 rtng data type and value |
| Lyrics | No embedded unsynchronised/plain lyrics by default | Remove ©lyr and legacy freeform aliases; preserve external synced .lrc sidecars |
| Artwork | Static embedded cover only | Valid decodable JPEG/PNG, correct MIME/type and pixel data; no animated artwork in audio |

The ARTIST rule is conditional, not a universal single-string rule. Preserve a correct composite ARTIST exactly, including its punctuation and spelling. When ARTIST is only the lead artist but structured credits establish multiple participating artists, ARTIST must contain separate values for every participant in the same order as ARTISTS. ARTISTS always contains the individual identities. Never split names using punctuation; do not reconstruct an already-correct composite string. If the structured credit set is incomplete or ambiguous, stop for review rather than guess.

### Artist-credit decision matrix

Test these distinct input cases and assert the corresponding output rule:

1. **Apple ARTIST is already a complete composite credit** (for example, it contains the lead and featured artist). Preserve that ARTIST value exactly: same spelling, order, punctuation and form. Do not rebuild it from MusicBrainz join phrases. ARTISTS still contains each individual identity in credited order.
2. **Apple ARTIST contains only the lead artist, but structured MusicBrainz credits/ARTISTS contain multiple participants.** Write separate standard ARTIST values for every participating artist, in exactly the same order as ARTISTS. Include featured and cameo artists.
3. **A legitimate artist name contains punctuation** (for example, an ampersand in a band name). Keep it as one identity. Never split on ampersands, commas, slashes, the word "feat.", or other punctuation heuristics.
4. **Two distinct MusicBrainz identities have the same credited display name.** Preserve both identity records and their credited order; do not deduplicate by name alone.
5. **MusicBrainz credits are missing, contradictory or incomplete.** Do not silently retain a lead-only ARTIST as if it were complete and do not invent missing identities. Require review/correction before writing.
6. **Existing standard ARTIST already has multiple separate values.** Preserve every value and order. If ARTISTS is absent, use these already-separated values as the structured identity fallback; if ARTISTS exists but conflicts, require review. Never reduce a multi-value ARTIST tag to its first value.
7. **Album artist differs from track credits.** ALBUMARTISTS comes only from album-artist credits; it must not be inferred from track ARTISTS. Apply the established album-artist-last rule to ARTISTS only where required, without duplicates.

For each case, compare the model, serialized standard ©ART values, freeform ARTISTS values, Mutagen, ExifTool, Mp3tag and Navidrome. A successful result must satisfy the applicable branch of the user's rule; there is no universal requirement that ©ART always be one value or always be multiple values.

## 3. Synthetic M4A fixture matrix

Generate actual playable M4A files with a short synthetic audio stream and valid image artwork. Apply controlled metadata mutations to produce these cases:

1. **Complete composite ARTIST:** preserve the existing complete display value exactly; ARTISTS carries the separate identities.
2. **Lead-only ARTIST with multiple structured credits:** write separate ©ART values for all participants in ARTISTS order; test the MP4 atom layout and reader interoperability. Include the legacy representation only as a regression/control fixture, not as the universal canonical output.
3. **Repeated same-key atoms:** two ©ART atoms in one ItemList, both identical; then a conflicting pair.
4. **Duplicate metadata hierarchy:** two ilst atoms in one meta, two meta hierarchies under udta, multiple udta atoms, and multiple top-level moov atoms. Include both identical and conflicting values.
5. **Container ordering:** valid metadata in the first hierarchy and conflicting metadata in a later hierarchy, then reverse the order. The verifier must not silently inspect only the first.
6. **Title and dates:** featured suffix, Unicode punctuation, ©day, ORIGINALDATE and ORIGINALYEAR; include stale case-variant freeform names.
7. **Genres:** two or more individual genres and an input catalogue value containing a semicolon-separated list.
8. **Lyrics:** standard ©lyr plus freeform LYRICS/UNSYNCEDLYRICS in Apple and non-Apple namespaces; verify removal without touching synced sidecars.
9. **Advisory and binary atoms:** rtng, compilation, media kind, track/disc positions and content ID with correct data types and payload sizes.
10. **Artwork:** valid JPEG and PNG, invalid bytes labelled as JPEG, truncated images, oversized dimensions, duplicate covr atoms and pre-existing unrelated artwork.

For malformed or duplicate structures, the expected result is deterministic rejection or an explicitly documented resolution policy. Never report success after silently choosing one conflicting metadata hierarchy.

## 4. Independent reader matrix

Run each canonical and adversarial fixture through:

- Nova Tag's raw atom inspector (diagnostic only; not an independent acceptance oracle).
- Mutagen reopen/readback.
- FFprobe metadata inspection where the field is exposed.
- ExifTool readback.
- Mp3tag on Windows, recording the exact standard tag values shown.
- Navidrome import/scan for the target metadata behaviour before making compatibility claims.

Record tool versions, fixture SHA-256, exact field output and any unsupported fields. A reader not exposing a field is recorded as unsupported, not treated as proof that the value is correct. The acceptance decision must rely on the agreed target-reader set, not just one parser.

## 5. MP3 coverage

Generate synthetic MP3s and verify all written ID3 fields after closing and reopening the file. Include multiple TXXX frames with case-variant descriptions, multiple APIC frames, USLT lyrics, TXXX lyrics aliases, SYLT synced lyrics, Unicode text and duplicate managed frames.

Explicitness is a separate unresolved product-policy decision for MP3. Do not invent a custom ID3 advisory mapping. First specify the intended representation and target readers; until then, report MP3 explicitness as unsupported/not implemented rather than claiming it was verified.

### FLAC-to-ALAC conversion integrity

For each synthetic FLAC fixture, decode the source and converted ALAC to the same canonical PCM representation and compare the resulting content hashes. Also verify duration, sample rate, channel count/layout, bit depth/sample format where available, and complete decoder success. Extract the attached cover from the ALAC output, decode it as an image and compare the decoded pixels with the source cover. A successful FFprobe header read or the presence of a video/attached-picture stream is not sufficient. Inject conversion timeout, truncated output, decode error, artwork corruption and later-track failure; assert that all FLAC originals remain and no partial final M4A is published.

## 6. End-to-end album scenario

Use a synthetic two-disc or multi-track album with:
- at least one lead-plus-featured artist credit;
- distinct ARTISTS and ALBUMARTISTS values;
- multiple genres;
- original release date/year;
- explicit and non-explicit tracks;
- valid cover art;
- one track containing embedded unsynchronised lyrics and an external synced .lrc sidecar;
- Unicode titles and filenames.

Run the full pipeline on disposable staging data: inspect, select a fixed synthetic catalogue response, enrich from a fixed MusicBrainz fixture, convert a FLAC input to ALAC where applicable, tag staged outputs, independently inspect every output, commit, reopen final paths, rename and persist completion state. Inject failures after each track write, verification, rename, and state-store operation. A failure must not leave a partially modified album that is reported as successful or silently skipped on retry.

## 7. Acceptance criteria

A test passes only when all of the following hold:

- The expected semantic values are present in the saved file, not just in the in-memory Song model.
- No conflicting duplicate managed metadata hierarchy exists.
- ARTIST satisfies the conditional rule: preserve a complete composite exactly, or write separate values in ARTISTS order when the original ARTIST is lead-only and structured credits establish multiple participants; ARTISTS retains individual identities.
- Every required title/date/genre/advisory/position/identifier value matches the agreed contract.
- No unwanted embedded unsynchronised lyrics remain; external synced sidecars are unchanged.
- Embedded artwork can be extracted and decoded, and its content matches the intended source image.
- Independent readers agree on the target display values, or any documented reader limitation is explicitly accepted before release.
- Any failed check prevents album completion and triggers deterministic rollback/recovery.
- A retry after injected failure does not collide with abandoned outputs or overwrite unrelated files.

## 8. Reporting template

For each fixture, record: fixture ID, SHA-256, container mutation, writer version, reader/tool versions, raw atom inventory, semantic values per reader, artwork decode result, lyrics result, pass/fail, and defect reference. Store only synthetic data and privacy-safe logs in the public development workspace.

## 9. Current limitations

This plan is not evidence that the current implementation passes. The observed real-file disagreement has not yet been reproduced from a synthetic fixture, so the exact title/year/genre/duplicate-date root causes remain open. The multi-value standard ARTIST writer/verifier assumption and first-container-only verifier limitation are confirmed source-level defects in the current design.
