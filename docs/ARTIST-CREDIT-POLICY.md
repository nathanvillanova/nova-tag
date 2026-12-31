# Nova Tag | Enhanced Apple Music Tagging — Artist-credit policy

**Status:** Active product contract. The implementation and regression coverage are present; real-album acceptance is recorded in [PROJECT-STATUS.md](../PROJECT-STATUS.md). This document defines required semantic behaviour and edge cases; it is not a substitute for the test evidence in the status record.

## 1. Source-of-truth responsibilities

Artist metadata has two different jobs and must not be collapsed into one field:

- **ARTIST:** the display credit used by music players and library scanners. Preserve a correct composite credit exactly, or expose all individual participants as separate values when the source ARTIST is lead-only.
- **ARTISTS:** the structured individual identities, in credited order. This field is the identity list, not a string-parsing aid.

MusicBrainz recording/track artist credits and already-valid ARTISTS tags are structured identity sources. Each identity should retain its MusicBrainz ID when available. Apple Music's artist string is a display credit; it must not erase richer structured identities.

## 2. Mandatory conditional ARTIST rule

Apply these rules per track, in this order:

### Case A — ARTIST already contains the complete composite credit

If the existing/selected ARTIST is a correct composite display credit that represents every participating artist, preserve it exactly:
- Preserve spelling, case, punctuation, order, spacing and credit wording.
- Examples include `Artist A & Artist B`, `Artist A, Artist B`, and `Artist A feat. Artist B`.
- Do not replace it with a newly joined string.
- Do not normalize its punctuation to match MusicBrainz join phrases.
- ARTISTS still contains each separate identity in credited order.

### Case B — ARTIST contains only one participant, but structured credits contain multiple participants

When ARTIST is just one credited artist and the trusted structured ARTISTS/credit list contains two or more participating artists:
- Write a separate standard ARTIST value for every participating artist.
- The order must exactly match ARTISTS.
- Include featured and cameo artists.
- Do not retain only the lead artist.
- Do not join the identities into a new punctuation-based composite string.
- Do not split any artist name by punctuation.

Example: Apple ARTIST is `Lead Artist`; structured ARTISTS is `[Lead Artist, Guest Artist]`. Standard ARTIST must become `[Lead Artist, Guest Artist]`, and ARTISTS remains `[Lead Artist, Guest Artist]`.

### Case C — ARTIST and structured credits cannot be reconciled confidently

If ARTIST matches neither a single structured identity nor a complete composite containing the structured names, do not guess. This can occur with aliases, different credited-name forms, incomplete MusicBrainz data or contradictory sources.

- Keep all original files untouched.
- Mark the album/track as requiring manual review.
- Show the conflicting display and structured credits clearly.
- Allow a user-approved correction, then persist the chosen result for retries.
- Never silently accept a lead-only display as a complete credit or discard a structured participant.

## 3. Existing multi-value ARTIST fallback

An existing standard ARTIST tag may already contain multiple separate values. Those values are not a composite string and must not be collapsed to the first value.

- If ARTISTS is present, preserve and validate it as the structured identity list. Compare the existing standard ARTIST values with it; a mismatch in count, identity or order requires review rather than silently discarding either list.
- If ARTISTS is absent but standard ARTIST contains multiple separate values, those values may seed ARTISTS in the same order, because the boundaries are already explicit in the tag representation. Preserve each value exactly and enrich IDs from a trusted source where available.
- If ARTIST contains only one value and ARTISTS is absent, do not split punctuation to create identities. Use trusted structured MusicBrainz credits or require review.
- If ARTISTS and MusicBrainz disagree, apply the documented source-priority/reconciliation rule and stop when the conflict cannot be resolved safely.

The implementation must read every standard ARTIST value, not just the first one, during preservation and reconciliation.

The final artist-policy application step must also be identity-aware when deduplicating. It must not collapse two credits with different MusicBrainz IDs merely because their credited display names are identical. Keep name/ID associations intact as a single ordered identity record; do not deduplicate the names and IDs independently. If repeated names have no IDs and cannot be distinguished safely, require review.

## 4. How to recognise a complete composite without splitting punctuation

Do not parse ARTIST by splitting on ampersands, commas, slashes, the word “feat.”, plus signs or any other punctuation.

Use a conservative coverage check against the ordered structured identity list:
1. Match each structured credited name as a complete name span in the ARTIST display text, in credited order.
2. Require distinct, non-overlapping occurrences for distinct identities, including two identities that happen to share the same display name.
3. Preserve the original ARTIST string byte-for-byte/text-for-text when coverage is complete.
4. If any identity cannot be matched unambiguously, enter Case C and request review.

The matching helper may normalize case and repeated whitespace for comparison only. It must not rewrite the preserved ARTIST value. It must respect whole-name boundaries so a short artist name is not accepted merely because it occurs inside a longer unrelated name. Where names overlap or aliases make coverage ambiguous, fail closed and request review.

If ARTIST exactly matches one structured identity and there are additional identities, Case B applies. If it is not an exact single-identity match and full composite coverage cannot be proven, Case C applies.

## 5. Building the structured identity list

Priority:
1. Preserve an existing valid ARTISTS list and its MusicBrainz IDs when it is complete and consistent.
2. Otherwise use MusicBrainz recording-level artist credits, then track-level credits, preserving credited order, credited names, join phrases as source evidence and IDs.
3. Do not infer identity boundaries from Apple display punctuation.
4. Do not deduplicate distinct MusicBrainz IDs just because their display names match. Deduplicate only repeated occurrences of the same identity under a documented rule.
5. If MusicBrainz is unavailable, use a previously verified local structured list if available. If no trustworthy individual list exists, require review rather than fabricating ARTISTS.

Featured/cameo artists are participants and belong in ARTISTS. Composer and producer relationships are not track-artist identities and must not be added to ARTISTS.

## 6. Album artist fields

- ALBUMARTIST preserves the intended album display credit, including an already-correct composite exactly.
- ALBUMARTISTS contains only individual album-artist identities from album-level credits. Never populate it from track-level ARTISTS.
- When the established Navidrome artist-link policy requires the album artist to appear in the track ARTISTS list, append it last, without duplicating an existing identity.
- Preserve MusicBrainz album-artist IDs and the identity ordering.

## 7. Required serialization and interoperability tests

For MP4 and MP3, test both Case A and Case B as separate expected outcomes. Verify after closing and reopening the file:
- Standard ARTIST values and order.
- Individual ARTISTS values and order.
- MusicBrainz IDs and association/order.
- The exact display text preserved in Case A.
- No dropped or duplicated featured/cameo artists.
- Names containing ampersands, commas, slashes, apostrophes, Unicode and repeated display names.
- Aliases and ambiguous coverage correctly stop for review.
- ExifTool, Mp3tag and Navidrome interpret the saved standard ARTIST values as intended.

Do not infer success from Mutagen's in-memory values or Nova Tag's own raw-atom parser alone. A test passes only when the on-disk representation and independent-reader output satisfy the correct conditional branch.

## 8. Current implementation gap

The inspected source already has a partial implementation of Case B: it populates multiple standard ARTIST values when the Apple ARTIST string exactly matches one structured identity and there are additional identities. It preserves a composite Apple display string when that string does not match an individual identity.

The gap is the classification boundary: the current code does not prove that a non-matching ARTIST string actually contains every structured artist, nor does it stop when the display string and structured credits cannot be reconciled. It can therefore preserve an ambiguous or incomplete display value without requesting review. This must be fixed with the conservative Case A/B/C decision procedure and tested with synthetic fixtures before real-library use.


## 9. Existing test coverage and required additions

The inspected source test suite already has focused tests for two simple cases:
- A lead-only ARTIST exactly matches one structured identity and expands to separate ARTIST values for the full structured list.
- A composite ARTIST is left unchanged rather than split on punctuation.

Those tests do not yet prove that a composite actually contains every structured identity, nor do they cover aliases, partial composites, overlapping names, duplicate display names with distinct IDs, or a non-matching ambiguous ARTIST. The current review validation also mainly checks that a title containing a featured marker has at least two structured identities; it does not perform the full Case A/B/C reconciliation described above.

Required tests before changing the implementation:
1. Complete composite credit with ampersand, comma and feat. forms: exact display preservation plus complete ARTISTS identities.
2. Lead-only exact match with two or more identities: separate ARTIST values in ARTISTS order.
3. Single identity whose name itself contains punctuation: never split it.
4. Two identities with the same credited name but distinct MusicBrainz IDs: preserve both identities and require two distinct occurrences if the display credit is to be accepted as composite.
5. Composite missing one structured participant: reject and require review.
6. Alias or spelling mismatch that cannot be reconciled: reject and require review.
7. A failed Case C decision occurs before conversion or any tag write; all source files remain byte-for-byte unchanged.
8. Reopen saved MP3/M4A files and compare the ARTIST and ARTISTS values with ExifTool, Mp3tag and Navidrome where applicable.
9. Existing standard ARTIST has multiple values but ARTISTS is absent: preserve all values and seed ARTISTS in the same order.
10. Existing standard ARTIST and ARTISTS are both present but disagree in order or membership: require review and do not silently discard values.
11. Two distinct artist identities have the same credited display name but different MusicBrainz IDs: retain both ordered identities, both IDs and both serialized values; verify that no later normalization/deduplication collapses them.
12. Repeated same-name credits without IDs: classify as ambiguous and require review rather than silently deduplicating.


### Duplicate-name identity caveat

The inspected MusicBrainz parser correctly retains same-named credits when they have distinct MusicBrainz IDs, and a focused test covers that case. Its fallback for credits without IDs deduplicates by case-insensitive credited name. If two distinct participants have the same credited name but the source supplies no IDs, the parser cannot safely distinguish them and may collapse them. The corrected workflow must surface that situation as ambiguous rather than treating name-only deduplication as proof that the identity list is complete.


A further preservation gap exists in the current review code: it reads the full standard ARTIST value list but uses only the first value when restoring existing display credit. If the file has multiple standard ARTIST values but no ARTISTS freeform field, the other values can be lost instead of being used as the ordered identity fallback described above. Add tests for multi-value ARTIST with missing ARTISTS, conflicting ARTIST/ARTISTS lists and matching IDs before relying on preservation.
