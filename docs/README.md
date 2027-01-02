# Documentation index

This folder contains current product contracts, implementation references, test matrices and dated historical records. The root [PROJECT-STATUS.md](../PROJECT-STATUS.md) is the only authoritative source for current project state.

## Current documents

- [Artist-credit policy](ARTIST-CREDIT-POLICY.md) — current semantic contract for `ARTIST`, `ARTISTS`, album-artist credits and identity preservation.
- [Implementation architecture](IMPLEMENTATION-ARCHITECTURE.md) — map of the current source modules and how the application is assembled.
- [Lidarr integration test plan](LIDARR-INTEGRATION-TEST-PLAN.md) — integration behaviour and remaining packaged-Windows acceptance checks.
- [Album matching test plan](ALBUM-MATCHING-TEST-PLAN.md) — regression scenarios for catalogue edition matching and review decisions.
- [Metadata interoperability test plan](METADATA-INTEROPERABILITY-TEST-PLAN.md) — synthetic-file and independent-reader test matrix; not a claim that every reader/case has passed.
- [Processing transaction design](PROCESSING-TRANSACTION-DESIGN.md) — proposed safety/transaction design. Treat it as a design reference, not a description of fully implemented guarantees.
- [Portable release checklist](PORTABLE-RELEASE-CHECKLIST.md) — final Windows package and release acceptance.

## Reading status correctly

- The root status document records what is implemented and what has actually been tested.
- A product policy defines expected behaviour; it does not by itself prove implementation.
- A test plan lists cases to run; it is not an execution report. Check the root status for the latest evidence and known gaps.
- The transaction design is explicitly a proposal. Do not infer that every journal, crash-recovery or independent-reader guarantee in it is implemented merely because the document exists.
- Historical records under [history](history/) preserve earlier project states. They must not be used as current instructions.

## Historical records

Use `docs/history/YYYY-MM-DD-short-description.md`. The date is when the milestone was completed or the record was superseded, not when it was moved into the archive. Keep historical records for context, but label them clearly and update links when moving or renaming files.

## Maintenance rules

1. Keep one authoritative current project status at the repository root.
2. Update status evidence and release gates when implementation or acceptance changes.
3. Keep product contracts focused on durable behaviour; keep dated test results in the status/history records.
4. Preserve useful design history, but clearly separate proposals from implemented behaviour.
5. Do not leave obsolete branch instructions or completed milestones presented as active work.
