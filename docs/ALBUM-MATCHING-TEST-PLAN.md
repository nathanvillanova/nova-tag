# Nova Tag | Enhanced Apple Music Tagging — Album matching and edition-selection test plan

**Status:** Regression test matrix and product acceptance specification. It is not a standalone execution report and does not mean every listed edge case has passed. Current implementation and validation evidence are recorded in [PROJECT-STATUS.md](../PROJECT-STATUS.md); automated matching coverage lives under `tests/store/` and the review/command tests.
**Test data:** Synthetic local audio metadata and fixed Apple API response fixtures only.

## 1. Automatic-selection contract

An edition may be selected automatically only when the evidence is decisive:
- Exact normalized album title and album artist.
- Exact track count.
- Every local track matches one remote track at its exact disc/track position.
- No duplicate local or remote positions.
- All local tracks are accounted for.
- Candidate score meets the configured threshold and has the required margin over the next candidate.
- No unresolved conflict in mandatory album identity or track-position evidence.

Release year and durations are corroborating evidence; they must not override a title/artist/track mismatch. Ambiguous results require manual review and must not modify files.

## 2. Local metadata coverage

Current local inspection reads ALBUM and ALBUMARTIST tags, but ignores missing values when building a consistent non-empty value. This can let one populated track provide album identity for an otherwise incompletely tagged album. Mixed ALBUMARTIST and fallback ARTIST coverage is also not fully reconciled.

Add synthetic fixtures where:
- Every track has the same album title and album artist.
- One or more tracks lack ALBUM or ALBUMARTIST.
- Some tracks have ALBUMARTIST while others have only track ARTIST.
- Only one track has a release year; years conflict; dates are missing or malformed.
- A compilation legitimately has no ALBUMARTIST and different track artists.
- A subset of tracks contains a conflicting value.

Define explicit coverage counts for album title, album artist and year. Do not use partial coverage as if it were complete evidence. If identity coverage is insufficient for the automatic-selection gate, return NEEDS_REVIEW; do not silently infer that missing tags agree with the populated ones. Preserve the compilation exception as an explicit case.

## 3. Track title and featured-suffix normalization

The matcher intentionally compares normalized core titles rather than requiring exact equality of optional title annotations. Apple catalogue titles may include `(feat. Artist)`, version labels or other bracketed presentation details that local files omit. This increases the chance of identifying the correct edition when the recording and track position are otherwise consistent.

Required behaviour:
1. A local core title and Apple core title that match should remain eligible even if only one side includes an optional featured suffix.
2. Keep the full selected Apple title for final tagging; normalization is for matching, not destructive title rewriting.
3. Preserve meaningful version distinctions where they are not merely optional presentation annotations (for example, Live, Remix, Radio Edit and materially different versions).
4. Do not split featured-artist display strings on punctuation or infer identities from title text during core-title comparison. Artist identity enrichment is handled by the separate metadata/artist-credit workflow.

The matcher does not claim to independently prove that two different explicit featured suffixes identify the same contributors. That is a deliberate limitation of the core-title score, not by itself a reason to reject a candidate when artist, album, track count, position and duration evidence support it.

## 4. Position, count and duration cases

Test:
- Single-disc and multi-disc albums with correct positions.
- Missing, malformed, zero, duplicate and out-of-range disc/track positions.
- Duplicate local positions and duplicate Apple positions.
- Bonus tracks, hidden tracks, deluxe editions, EP/album variants and regional editions with different track counts.
- Matching titles at the wrong positions.
- Missing durations, zero durations, and duration differences around the configured tolerance.
- Two candidates with identical core track titles but different optional title annotations.
- Two candidates that tie or fall within the minimum score margin.

Any duplicate or incomplete position map must block automatic selection. Exact title/artist/track evidence outranks year/duration similarity.

## 5. Discovery and URL validation

Use fixed fixtures to cover:
- Artist catalogue lookup, album-term search, broad text search and reverse song search.
- Duplicate collection IDs across search sources.
- Missing or malformed candidate fields.
- Search result pagination/limits and candidate truncation.
- Official Apple Music album URLs with valid storefront/collection IDs.
- Rejection of non-HTTPS, non-Apple hosts, userinfo, explicit ports, artist/song URLs, malformed IDs and deceptive hostnames.
- Network timeout, oversized response, invalid JSON and redirect to an untrusted host.

Every network response must be bounded and validated before JSON parsing. Fixed API URLs and redirect targets must follow an explicit host policy.

## 6. End-to-end acceptance

For a synthetic album, record the candidate list, per-track comparison, album metadata coverage, core-title comparison, local tag coverage, score reasons and selected/cancelled/review-needed result. Assert that:
- Automatic selection occurs only when all mandatory gates pass.
- Incomplete local album identity coverage produces manual review; optional featured-suffix differences alone do not.
- Manual cancellation changes no files.
- Non-interactive Lidarr mode returns NEEDS_REVIEW and changes no files when a decision is required.
- The selected Apple title, structured artist identities and release metadata remain consistent through the later tagging/verification pipeline.


## 7. Confirmed current implementation gap

The source review confirms the following active local-metadata behaviours:

- Local inspection collects only non-empty album title, album-artist and year values before checking consistency. Missing values are ignored; one populated track can supply the album identity used by the candidate scorer.
- If any track has an ALBUMARTIST value, inspection derives the album artist from that subset and does not reconcile it with tracks that have only track-level ARTIST values. This can conceal incomplete or mixed metadata coverage.
- The title normalizer removes optional featured-credit suffixes before core-title scoring. This is intentional and supports matching when Apple supplies a suffix absent locally; do not treat it as an outstanding defect.
- Duplicate local/Apple disc-track positions are already represented as an ambiguity flag and block confident selection. Keep that protection while adding metadata-coverage checks.
- Existing local tests cover ordinary complete tags, conflicting album-artist values and compilation-style missing album artist. They do not yet exercise partially populated album identity, mixed ALBUMARTIST/ARTIST coverage or the complete end-to-end manual-review/no-write result for incomplete coverage.

The remaining repair is to add explicit local metadata-coverage state before the confident-candidate selector can return an automatic choice. A candidate must not pass merely because the non-empty subset happens to agree. No featured-credit comparison change is required for the intended core-title matching policy.
