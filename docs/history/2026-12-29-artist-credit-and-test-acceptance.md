# Historical milestone — 2026-12-29

This note records the validation items that were open in the previous project status and are now completed. It is historical context, not a list of current goals.

## Artist-credit rule acceptance

**Previously open:** Confirm the implemented title-derived artist-credit rule on a real album.

**Resolution:** On 2026-12-29, the JOYRYDE — *BRAVE* validation album was processed successfully. Roger Montgomery was added individually to both `ARTIST` and `ARTISTS` on tracks 7 and 15. The real-album test confirmed the intended behaviour.

## Full Windows test suite

**Previously open:** Pull the corrected filename assertion and rerun the complete test suite.

**Resolution:** The corrected test was run in the Windows development environment and completed with:

```text
455 passed in 4.29s
```

The previous single failure was a stale assertion expecting the original filename after a successful review. The test now checks the finalized filename derived from the updated Apple Music title and verifies that the old filename is absent.

## Status transition

These items are recorded as completed in the project status document. The remaining major goal at the time was portable Windows packaging and acceptance testing.
