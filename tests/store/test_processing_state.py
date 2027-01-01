from pathlib import Path

from novatag.store.album_search import LocalAlbum, LocalTrack
from novatag.store.processing_state import ProcessingStateStore


def _album(folder: Path) -> LocalAlbum:
    first = folder / "01 - First.m4a"
    second = folder / "02 - Second.m4a"
    first.write_bytes(b"first audio")
    second.write_bytes(b"second audio")
    return LocalAlbum(
        folder,
        "Example Artist",
        "Example Album",
        (
            LocalTrack("First", 1, 1, 180000),
            LocalTrack("Second", 1, 2, 200000),
        ),
        (first, second),
        2024,
    )


def test_manual_edition_approval_is_persisted_for_same_album(tmp_path):
    album_folder = tmp_path / "album"
    album_folder.mkdir()
    album = _album(album_folder)
    store = ProcessingStateStore(tmp_path / "state.sqlite3")

    store.save_approval(album, 12345, "US")

    assert store.approved_candidate_id(album, "us") == 12345
    assert store.approved_candidate_id(album, "gb") is None


def test_approval_is_not_reused_for_a_different_album_identity(tmp_path):
    album_folder = tmp_path / "album"
    album_folder.mkdir()
    album = _album(album_folder)
    store = ProcessingStateStore(tmp_path / "state.sqlite3")
    store.save_approval(album, 12345, "US")

    changed = LocalAlbum(
        album.path,
        album.artist,
        "Different Album",
        album.tracks,
        album.audio_files,
        album.year,
    )

    assert store.approved_candidate_id(changed, "US") is None


def test_completed_album_is_skipped_only_while_output_snapshot_matches(tmp_path):
    album_folder = tmp_path / "album"
    album_folder.mkdir()
    album = _album(album_folder)
    store = ProcessingStateStore(tmp_path / "state.sqlite3")

    store.mark_completed(album, 12345, "US")

    assert store.is_completed(album, "us")

    (album_folder / "02 - Second.m4a").write_bytes(b"changed audio")

    assert not store.is_completed(album, "US")


def test_completed_snapshot_uses_finalized_filenames(tmp_path):
    album_folder = tmp_path / "album"
    album_folder.mkdir()
    album = _album(album_folder)
    store = ProcessingStateStore(tmp_path / "state.sqlite3")
    store.mark_completed(album, 12345, "US")

    (album_folder / "01 - First.m4a").rename(album_folder / "01 - Updated.m4a")
    finalized = LocalAlbum(
        album.path,
        album.artist,
        album.album,
        album.tracks,
        (
            album_folder / "01 - Updated.m4a",
            album_folder / "02 - Second.m4a",
        ),
        album.year,
    )

    assert not store.is_completed(finalized, "US")


def test_approval_fingerprint_keeps_durations_attached_to_track_positions(tmp_path):
    album_folder = tmp_path / "album"
    album_folder.mkdir()
    album = _album(album_folder)
    store = ProcessingStateStore(tmp_path / "state.sqlite3")
    store.save_approval(album, 12345, "US")
    changed = LocalAlbum(
        album.path,
        album.artist,
        album.album,
        (
            LocalTrack("First", 1, 1, 200000),
            LocalTrack("Second", 1, 2, 180000),
        ),
        album.audio_files,
        album.year,
    )

    assert store.approved_candidate_id(changed, "US") is None


def test_default_state_database_uses_shared_app_data_override(monkeypatch, tmp_path):
    from novatag.store.processing_state import default_state_database_path

    shared = tmp_path / "shared-runtime"
    monkeypatch.setenv("novatag_DATA_DIR", str(shared))
    assert default_state_database_path() == shared / "processing-state.sqlite3"


def test_previous_finalization_revision_is_eligible_for_reprocessing(tmp_path):
    import sqlite3

    album_folder = tmp_path / "album"
    album_folder.mkdir()
    album = _album(album_folder)
    database = tmp_path / "state.sqlite3"
    store = ProcessingStateStore(database)
    store.mark_completed(album, 12345, "US")
    assert store.is_completed(album, "US")

    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE album_processing SET finalization_revision = 2")

    assert not store.is_completed(album, "US")
