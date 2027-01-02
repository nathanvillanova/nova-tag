# Nova Tag | Enhanced Apple Music Tagging — Album transaction design (proposal)

**Status:** Design proposal/reference only. This document describes a desired safety model, not a claim that the current application implements every journal, rollback, crash-recovery or independent-reader guarantee below. Consult [IMPLEMENTATION-ARCHITECTURE.md](IMPLEMENTATION-ARCHITECTURE.md) for the as-built source map and [PROJECT-STATUS.md](../PROJECT-STATUS.md) for current evidence.
**Scope:** Windows desktop application on one PC, normally used by one current user. Lidarr is configured to run its import handling only after import. GUI, Lidarr, timers and other launchers may still invoke the same album workflow.

This document translates the source audit into a concrete safety model. It deliberately avoids requiring users to manage backup copies. Temporary rollback material is internal transaction state and is removed only after a successful, verified commit.

## 1. Non-negotiable guarantees

1. Never modify or delete an original audio file while preparing or verifying replacements.
2. Never overwrite an existing destination, user backup, artwork sidecar or unrelated file without explicit approval.
3. Never report album success based only on a successful writer call, an in-memory object, or a subprocess exit code.
4. A failed or interrupted run must leave either the original album intact, a fully committed and verified result, or a clearly identified recovery-required state. It must not silently guess.
5. A retry must recognise and safely resume or roll back an interrupted transaction. It must not collide with its own abandoned temporary outputs.
6. All formats use the same transaction boundary: MP3, M4A and FLAC-to-ALAC conversion.
7. Optional artwork generation failure must not invalidate otherwise correct audio metadata, but must be reported accurately.
8. A completed record must be based on the actual committed files and a versioned verification result.

## 2. Transaction phases

| Phase | Work | Original files |
|---|---|---|
| DISCOVERED | Inspect album, validate paths/formats, calculate track/filename plan and detect collisions. | Read only |
| APPROVED | Resolve Apple Music edition and persist the approved catalogue identity. | Read only |
| PREPARING | Enrich metadata, convert FLAC if required, write tags and artwork to staged copies. | Read only |
| PREPARED | Reopen every staged output and verify all required metadata, audio properties and artwork. | Read only |
| COMMITTING | Move originals into transaction rollback storage and publish staged outputs using a journaled per-file sequence. | Temporarily retained in rollback storage |
| COMMITTED | Reopen final destination paths and verify the committed album again; persist completion record. | Retained until verification and completion record are durable |
| CLEANUP | Remove transaction rollback material and temporary artifacts after durable success. | Removed only now |
| RECOVERY_REQUIRED | An ambiguous filesystem/database state needs explicit recovery; do not process again automatically. | Preserve all recoverable files |

A transaction ID is unique per attempt. The journal records the album path, selected edition, source-file inventory/fingerprints, planned outputs, phase, per-file operations, verification result, application/finalization revision and timestamps.

## 3. Staging and filesystem commit

- Stage outputs on the same volume as the album so publication can use filesystem renames rather than cross-volume copies.
- Staging names/directories must be clearly application-owned, collision-resistant and excluded from the audio-file collector. The Windows visibility/indexing behaviour of the chosen staging location must be tested before implementation.
- Build the complete output plan before writing: source-to-destination mapping, final names, extension changes, case-insensitive Windows collisions, reserved names, illegal characters and existing destination conflicts.
- Reject or safely transform Windows reserved device basenames (including names with extensions) and validate the complete destination path against the supported Windows path-length policy before staging. Never discover an invalid destination only after metadata has been written.
- Reject file symlinks/reparse points by default, or prove that each resolved target remains within the selected album root before reading or writing it. A track path supplied by Lidarr must not allow the transaction to modify an unrelated file outside the album folder. Test file symlinks, directory junctions, broken links and paths that resolve outside the album root.
- Detect case-only renames using the exact stored path spelling, not Windows path equality alone. On case-insensitive NTFS, publish a case-only rename through a unique same-directory temporary name and journal both steps; failure injection must prove rollback and recovery.
- Prepare all outputs independently. A later track failure removes only this transaction's staging files; it never deletes or alters source tracks.
- Before each commit filesystem operation, persist the intended operation in the journal. After the operation, persist its observed result. Recovery must inspect both paths and their fingerprints because a crash can occur between the filesystem operation and the journal update.
- Commit one file at a time with a deterministic rollback mapping. If a commit operation fails, roll back already-published files while the originals are still retained. If rollback cannot be proven complete, stop in RECOVERY_REQUIRED.
- After all files are published, reopen and verify every final path and the complete album directory inventory. Persist the durable completion record and transaction COMMITTED state before emitting any user-visible album-complete/success message. If the state database write fails, do not report completion; retain rollback/recovery material and enter a deterministic recoverable state.
- Success logging is the final step after final-path verification and durable completion-state persistence. A log line printed before a failed SQLite write is a false-success defect.
- Do not claim that a multi-file album commit is literally atomic: ordinary filesystems do not provide one atomic operation across many files. The goal is a journaled, recoverable transaction with no silent data loss.

## 4. Verification contract

Verification compares semantic metadata, not just raw bytes or Mutagen's in-memory representation.

For each final audio file, verify at minimum:
- TITLE, including featured-artist suffix where required.
- ARTIST display credit and individual artist values (ARTISTS).
- ALBUMARTIST display credit and individual album-artist values (ALBUMARTISTS).
- Individual GENRE values (not an accidental joined string).
- YEAR, ORIGINALDATE and ORIGINALYEAR according to the agreed precedence.
- Track/disc positions and totals.
- Explicitness/advisory value.
- Compilation/media-kind fields where applicable.
- Required MusicBrainz IDs and other managed identifiers.
- Lyrics policy: no unwanted embedded unsynchronised/plain lyrics; synced sidecar handling remains separate.
- Embedded static artwork and image validity.

For M4A, inspect the serialized MP4 atoms after save and compare with an independent reader such as ExifTool in release/integration tests. For MP3, reopen the staged/final file and inspect all required ID3 frames, including duplicate TXXX/APIC cases. Do not treat a parser that silently skips undecodable required values as a successful verification.

**MP4 artist serialization must follow the user's conditional metadata contract:** preserve a complete composite standard ©ART credit exactly, including its punctuation, spelling and order. If standard ARTIST contains only the lead artist while structured credits/ARTISTS establish multiple participating artists, write separate standard ©ART values for every participant in the same credited order as ARTISTS (including featured/cameo artists). ARTISTS stores the individual identities. Never split names by punctuation, and never reconstruct a composite credit that is already complete. If the structured credit set is ambiguous or incomplete, require review rather than guessing. Test the exact atom layout and readback with ExifTool, Mp3tag and Navidrome; do not simplify this conditional rule into a universal one-value or multi-value policy. The verifier must enumerate all relevant moov/udta/meta/ilst containers and reject conflicting duplicates instead of checking only the first one.

Audio conversion must verify ALAC codec, duration, sample rate, channels, channel layout and bit depth/sample format where available. FFprobe header inspection alone is not sufficient: fully decode the staged output and compare decoded PCM against the source in a canonical lossless representation (or an equivalently strong lossless-integrity check). Extract and decode the embedded cover image and compare it with the source artwork, not just the presence of an attached-picture stream. Test malformed/truncated source and output files, decode errors, multiple audio streams and artwork corruption. The staged file must also be readable by the metadata writer and independent verification reader.

## 5. Locking and overlapping triggers

Lidarr's import-only trigger reduces routine overlap and is the normal expected deployment. Locking remains a defensive safeguard for GUI, Lidarr, timer or manual invocations that happen to target the same folder.

- Use a per-album operating-system file lock so it is automatically released when a process exits or crashes; do not rely only on a SQLite transaction or an in-memory GUI flag.
- Lock identity is derived from the canonical album path. Different albums can proceed independently.
- If another process owns the lock, return a clear "already processing" result and do not inspect or modify transaction files concurrently.
- A persistent lock filename is not itself evidence of a stale lock; the OS lock state is authoritative.
- Test two simultaneous processes, process termination while holding the lock, Unicode paths and paths on the actual Windows volume.

This is a same-PC resilience feature, not a proposal for a general multi-user or multi-PC deployment architecture.

## 6. Crash recovery and retry

At startup, before a new transaction for an album:
1. Acquire the album lock.
2. Read its transaction journal.
3. Reconcile each planned file operation against source, staged, rollback and destination paths using recorded fingerprints.
4. If the state is unambiguous, either resume the commit or restore the original album according to a deterministic recovery policy.
5. If any file is missing, changed unexpectedly or has an ambiguous identity, preserve all files and require user intervention.
6. Never silently delete unknown files or reuse another transaction's staging directory.

Recovery messages must identify the album, transaction phase, files involved and the safe next action. Do not expose a generic "completed" status for a recovery-required album.

## 7. Completion state

The current name/size/mtime snapshot is insufficient as proof of unchanged output.

A completion record should include:
- Canonical album path and selected catalogue identity.
- Finalization/verification schema revision.
- Final filenames, sizes and SHA-256 hashes.
- Semantic verification summary (required fields passed for every track).
- A stable transaction ID and completion timestamp.

On a later skip check, compare current file inventory and hashes against the completion record. If files differ, re-inspect and require a safe new transaction; do not assume the previous completion still applies.

## 8. Managed dependencies and subprocesses

- FFmpeg/FFprobe are Nova Tag-managed dependencies, installed on demand with clear in-app consent. Lidarr does not need a separate FFmpeg installation.
- All FFmpeg/FFprobe calls require bounded timeouts, captured diagnostics, cancellation/termination handling and temporary-file cleanup.
- Updating managed FFmpeg must not delete the working version before the replacement is fully downloaded, authenticated, extracted and feature-validated. Use a recoverable same-volume swap or versioned install directory with rollback.
- The current installer downloads a SHA-256 sidecar from the same provider as the archive. This detects accidental corruption but is not an independent authenticity guarantee if the provider is compromised. Use a signed manifest or a separately trusted/pinned release digest, or explicitly document and accept the provider trust model before release.
- Retain the compressed download cap and archive traversal checks, and add limits for total uncompressed bytes, archive member count, individual file size and path depth before extraction. Reject unexpected file types/layouts. Test malformed archives, oversized expansion and interrupted extraction.
- Verify both tools after installation, including the features Nova Tag actually uses (ALAC encode, WebP animation encode, FFprobe stream/frame inspection).
- The expected deployment is one current-user PC. Verify the actual process context used by the configured Lidarr integration, but do not build a broad multi-user service deployment unless product requirements change.

## 9. Network and user-data safety

- Use explicit network timeouts and bounded response sizes for catalogue and artwork downloads.
- Require HTTPS and validate expected service/CDN hosts, including redirects.
- Validate downloaded image signatures and decoded dimensions before embedding.
- Never log access tokens, private URLs, full local paths unnecessarily, or user-library metadata into public diagnostics.
- Backups and existing artwork sidecars are user data: never silently replace them.

### Motion-artwork network and media validation

- HTTPS alone is not a sufficient trust policy. Validate the host of the initial Apple page/API URL, every redirect target, every HLS master/variant playlist and every media segment against an explicit, reviewed Apple/CDN host policy. Do not rely on urllib's automatic redirect handling without revalidating each destination. Reject unexpected hosts and schemes before passing a URL to FFmpeg.
- Retain bounded HTTP response sizes and timeouts. Define conservative limits for the total motion-video download size and decoded resource use (duration, frame count and dimensions). These limits must fail the optional sidecar operation clearly; they must not silently shorten, resize or lower the quality of an otherwise accepted source stream. The untouched master MP4 remains preserved.
- Validation must go beyond codec name and a frame count greater than one: decode the complete generated WebP with an independent decoder, verify that all frames are readable and that animation timing/loop metadata are present as intended. Capture FFmpeg/FFprobe versions, structured probe output and useful stderr on failure without leaking tokens or private paths.
- Re-probe and decode cached master MP4 files before reuse; file existence and a minimum byte size do not prove a valid video stream. Validate an existing `cover-animated.*` sidecar before reporting it as available. Never overwrite an existing sidecar, even if it is invalid; report the invalid existing file and require an explicit user decision rather than silently replacing it.

## 10. Required tests before implementation is considered safe

### Unit and failure-injection tests
- Failure at every phase and after every journaled filesystem operation.
- Disk full, permission denied, sharing violation, antivirus/file lock, process termination and database write failure.
- Existing destination collision, case-only collision, Unicode/reserved Windows filename and long path.
- Rollback success and rollback failure leading to RECOVERY_REQUIRED.
- Retry after each possible crash point.
- Existing .bak and cover-animated.* preservation.
- FFmpeg timeout, FFprobe timeout, invalid executable output, checksum mismatch and interrupted managed-runtime replacement.

### Real-file integration tests
- Synthetic MP3, M4A and FLAC fixtures with multiple artists, featured credits, individual genres, dates, explicitness, Unicode, artwork and lyrics edge cases.
- Convert FLAC to ALAC, tag staged outputs, independently inspect saved files, commit and re-inspect final paths.
- Verify all expected MP4 atoms and ID3 frames with both project readers and an independent metadata reader.
- Generate a real short animated WebP and independently decode/probe multiple frames.
- Run GUI/Lidarr/timer-equivalent invocations against the same test album and verify lock behaviour.

### Windows release gate
- Run on a clean Windows profile with the self-contained package, no separately installed Python.
- Verify bundled Python/Tcl-Tk and Mutagen/Rich imports.
- Verify on-demand FFmpeg/FFprobe installation and upgrade/rollback.
- Verify paths, Unicode, ACLs, process termination and real filesystem recovery on NTFS.
- Verify the packaged Lidarr integration under the actual configured launch context.

## 11. Explicit non-goals

- No persistent duplicate backup library or manual backup management requirement.
- No mandatory ExifTool runtime dependency.
- No requirement for Lidarr itself to locate or install FFmpeg.
- No general multi-PC or multi-user deployment support in this product phase.
- No automatic move of processed albums into the main Navidrome library.
- No rerunning destructive tests against the user's real music library.

## 12. Implementation gate

This proposal must be reviewed against the remaining source audit and then converted into small implementation milestones. No application source changes should begin until:
- the privacy review permits a deliberate local source transfer into the public workspace;
- the staging location and NTFS commit/recovery behaviour are validated with synthetic files;
- the journal/recovery state machine is specified precisely enough to test every crash boundary;
- the independent verification contract is implemented as tests before relying on success reporting.
