# Nova Tag — Portable Windows release checklist

**Status:** Packaging implementation exists; final portable acceptance is pending.  
**Latest code revision:** `b68cb3327412742dead30e810d9350045d584eb9` (subsequent commits are documentation-only)  
**Authority:** [PROJECT-STATUS.md](../PROJECT-STATUS.md)

This checklist covers the remaining local-metadata source-hardening and portable release gates. Do not mark an item passed merely because a build script or workflow exists. Featured-suffix normalization is intentional and is not a release blocker.

## 1. Pre-packaging source correctness

- [ ] Preserve per-file ALBUM and ALBUMARTIST coverage (including missing values) during local album inspection.
- [ ] Reconcile files with ALBUMARTIST against files that only have track ARTIST instead of silently ignoring the fallback subset.
- [ ] Distinguish incomplete album-artist tagging from a legitimate compilation/no-album-artist case.
- [ ] Add regression coverage for partially populated ALBUM, partially populated ALBUMARTIST, mixed ALBUMARTIST/ARTIST coverage, conflicting values and the review/no-write outcome.
- [ ] Run the full unit/integration suite and Prek after the fix.

Do not change the intentional rule that compares normalized core titles while ignoring optional featured-artist suffix differences. Keep the test where Apple supplies a suffix absent from local titles.

See [ALBUM-MATCHING-TEST-PLAN.md](ALBUM-MATCHING-TEST-PLAN.md).

## 2. Build outputs and workflows

- [x] PyInstaller one-folder definition exists in `NovaTag.spec`.
- [x] Windows build script exists in `tools/build_windows_portable.py`.
- [x] Build script bundles FFmpeg and FFprobe under `Dependencies`, checks both executables and performs a GUI startup smoke test.
- [x] Self-extracting launcher exists in `tools/portable_bootstrap.py`; it rejects unsafe archive paths and refuses to overwrite existing files.
- [x] Manual Windows build workflow exists in `.github/workflows/build-windows.yml`.
- [x] Beta packaging/release workflow exists in `.github/workflows/beta-release.yml`.
- [ ] Run the final packaging workflow from the intended release commit and retain its artifact.
- [ ] Inspect final package contents and record the executable SHA-256.

## 3. Clean-folder and relocation acceptance

Use a disposable Windows test location. Do not test by overwriting an existing application or user-data folder.

- [ ] Launch the self-extracting EXE from a new, empty folder with no project `.venv` and no separately installed Python dependency.
- [ ] Confirm the launcher creates the expected portable application layout and starts the GUI.
- [ ] Confirm FFmpeg and FFprobe resolve from the bundled `Dependencies` directory.
- [ ] Complete a representative copied-album workflow: matching, review, metadata write/readback and finalization.
- [ ] Test FLAC conversion using each supported GUI option (AAC 400 kbps and ALAC).
- [ ] Test static artwork embedding.
- [ ] Test animated artwork generation and confirm the original MP4 is retained and the WebP stays below the strict 20,000,000-byte limit.
- [ ] Close the application and relaunch it; verify expected preferences, approvals and completion state persist.
- [ ] Move the entire portable folder to a different path and repeat launch/state checks.
- [ ] Verify no runtime dependency on the development checkout, developer home directory, system Python or unrelated FFmpeg installation.
- [ ] Verify a second launch is handled safely by the single-instance behaviour.

## 4. Lidarr packaged hand-off

The source/development workflow has been reported operational, but the packaged hand-off still needs a final Windows acceptance pass.

- [ ] Configure the packaged application against the actual local Lidarr instance.
- [ ] Verify local Lidarr discovery and API test without exposing the API key in logs/UI.
- [ ] Verify the managed custom-script launcher is installed at the intended path and can be read/executed by the configured Lidarr identity.
- [ ] Verify the Task Scheduler task exists and wakes the interactive Nova Tag GUI as intended.
- [ ] Trigger a disposable real Lidarr import and confirm the correct album is discovered.
- [ ] Confirm MusicBrainz readiness behaviour: immediate continuation when every supported track has a readable MusicBrainz field; otherwise one six-second fallback delay.
- [ ] Confirm new imports and previously deferred imports follow their distinct approval rules.
- [ ] Confirm FIFO order, deduplication, cancellation and explicit resume behaviour.
- [ ] Confirm the GUI and Lidarr path use the expected shared state directory.
- [ ] Confirm no album is moved into the main Navidrome library and Lidarr monitoring state is not changed automatically.
- [ ] Record the actual Windows process identity and verify required folder, executable and state permissions under that identity.

If packaged service-identity or scheduled-task behaviour differs from the source/development environment, resolve it before claiming portable Lidarr support.

## 5. Release preparation

- [ ] Run the complete test workflow on the final release commit.
- [ ] Run Prek checks; note that the current CI configuration skips `ty`.
- [ ] Confirm no unintended files, test albums, credentials, API keys or private paths are included in the package/release notes.
- [ ] Write user-facing release notes describing supported workflows and known limitations.
- [ ] Publish the executable and SHA-256 checksum.
- [ ] Mark the first release stable only after the clean-folder, relocation and packaged Lidarr acceptance items above pass.

## 6. Known release qualifications

- Animated Apple Music artwork relies on an undocumented/experimental endpoint. It is optional and must not block otherwise successful audio tagging.
- The Python package/import namespace remains `novatag` for compatibility even though the desktop application is Nova Tag.
- The current Prek workflow explicitly skips `ty`; do not claim type-checker success without a separate clean run.
- The transaction design document is a proposal and must not be used to claim full journaled multi-file rollback or crash-recovery guarantees.
