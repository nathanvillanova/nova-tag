import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from novatag.store import album_search

class FakeAudio:
    def __init__(self, tags, length=180.0):
        self.tags = tags
        self.info = SimpleNamespace(length=length)

def test_inspect_local_album_reads_tags_and_duration(tmp_path, monkeypatch):
    (tmp_path / "01 - First.mp3").touch()
    (tmp_path / "02 - Second.mp3").touch()
    fake = {
        "01 - First.mp3": FakeAudio(
            {
                "title": ["First"],
                "albumartist": ["Artist"],
                "album": ["Record"],
                "originaldate": ["2020-06-01"],
                "tracknumber": ["1"],
                "discnumber": ["1"],
            },
            181.25,
        ),
        "02 - Second.mp3": FakeAudio(
            {
                "title": ["Second"],
                "albumartist": ["Artist"],
                "album": ["Record"],
                "originaldate": ["2020-06-01"],
                "tracknumber": ["2/10"],
                "discnumber": ["1/1"],
            },
            182.0,
        ),
    }
    monkeypatch.setattr(
        album_search, "MutagenFile", lambda path, easy: fake[Path(path).name]
    )
    result = album_search.inspect_local_album(tmp_path)
    assert result.artist == "Artist"
    assert result.album == "Record"
    assert result.year == 2020
    assert [
        (t.title, t.disc_number, t.track_number, t.duration_ms) for t in result.tracks
    ] == [("First", 1, 1, 181250), ("Second", 1, 2, 182000)]

def test_inspect_local_album_rejects_reparse_entries(tmp_path, monkeypatch):
    linked = tmp_path / "01 - Linked Track.mp3"
    linked.touch()
    original_lstat = Path.lstat

    def fake_lstat(path):
        if path == linked:
            return SimpleNamespace(
                st_mode=stat.S_IFLNK,
                st_file_attributes=getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400),
            )
        return original_lstat(path)

    monkeypatch.setattr(Path, "lstat", fake_lstat)

    with pytest.raises(ValueError, match="symbolic link or Windows reparse point"):
        album_search.inspect_local_album(tmp_path)

def test_inspect_local_album_falls_back_to_disc_track_filename(tmp_path, monkeypatch):
    file = tmp_path / "2-03 - Track.mp3"
    file.touch()
    monkeypatch.setattr(
        album_search,
        "MutagenFile",
        lambda path, easy: FakeAudio(
            {"artist": ["Artist"], "album": ["Album"], "title": ["Track"]}
        ),
    )
    result = album_search.inspect_local_album(tmp_path)
    assert result.tracks[0].disc_number == 2
    assert result.tracks[0].track_number == 3

def test_inspect_local_album_rejects_conflicting_album_metadata(tmp_path, monkeypatch):
    (tmp_path / "01 - A.mp3").touch()
    (tmp_path / "02 - B.mp3").touch()
    items = [
        FakeAudio(
            {"albumartist": ["Artist A"], "album": ["Album"], "tracknumber": ["1"]}
        ),
        FakeAudio(
            {"albumartist": ["Artist B"], "album": ["Album"], "tracknumber": ["2"]}
        ),
    ]
    monkeypatch.setattr(
        album_search,
        "MutagenFile",
        lambda path, easy: items[0 if Path(path).name.startswith("01") else 1],
    )
    with pytest.raises(ValueError, match="conflicting album artist"):
        album_search.inspect_local_album(tmp_path)

def test_discover_album_editions_searches_and_ranks(tmp_path, monkeypatch):
    (tmp_path / "01 - First.mp3").touch()
    monkeypatch.setattr(
        album_search,
        "MutagenFile",
        lambda path, easy: FakeAudio(
            {
                "artist": ["Artist"],
                "album": ["Album"],
                "title": ["First"],
                "tracknumber": ["1"],
                "discnumber": ["1"],
            }
        ),
    )
    candidate = album_search.AlbumCandidate(
        123, "Album", "Artist", 1, "2020-01-01", "US", "https://example.test", {}
    )
    monkeypatch.setattr(
        album_search,
        "search_album_candidates",
        lambda term, country, limit, **kwargs: [candidate],
    )
    monkeypatch.setattr(album_search, "search_artist_ids", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        album_search, "search_track_album_candidates", lambda *args, **kwargs: []
    )
    monkeypatch.setattr(
        album_search,
        "lookup_album_tracks",
        lambda collection_id, country: [
            {
                "discNumber": 1,
                "trackNumber": 1,
                "trackName": "First",
                "trackTimeMillis": 180000,
            }
        ],
    )
    local, ranked = album_search.discover_album_editions(tmp_path)
    assert local.search_term == "Artist Album"
    assert ranked[0].candidate.collection_id == 123
    assert ranked[0].matched_tracks == 1

def test_inspect_local_album_allows_compilations_without_albumartist(
    tmp_path, monkeypatch
):
    (tmp_path / "01 - First.mp3").touch()
    (tmp_path / "02 - Second.mp3").touch()
    items = [
        FakeAudio(
            {
                "artist": ["Artist One"],
                "album": ["Compilation"],
                "tracknumber": ["1"],
            }
        ),
        FakeAudio(
            {
                "artist": ["Artist Two"],
                "album": ["Compilation"],
                "tracknumber": ["2"],
            }
        ),
    ]
    monkeypatch.setattr(
        album_search,
        "MutagenFile",
        lambda path, easy: items[0 if Path(path).name.startswith("01") else 1],
    )
    result = album_search.inspect_local_album(tmp_path)
    assert result.album == "Compilation"
    assert result.artist == ""
    assert result.search_term == "Compilation"

def test_inspect_local_album_ignores_conflicting_track_years(tmp_path, monkeypatch):
    (tmp_path / "01 - First.mp3").touch()
    (tmp_path / "02 - Second.mp3").touch()
    items = [
        FakeAudio(
            {
                "albumartist": ["Artist"],
                "album": ["Album"],
                "originaldate": ["1998-01-01"],
                "tracknumber": ["1"],
            }
        ),
        FakeAudio(
            {
                "albumartist": ["Artist"],
                "album": ["Album"],
                "originaldate": ["2001-01-01"],
                "tracknumber": ["2"],
            }
        ),
    ]
    monkeypatch.setattr(
        album_search,
        "MutagenFile",
        lambda path, easy: items[0 if Path(path).name.startswith("01") else 1],
    )
    result = album_search.inspect_local_album(tmp_path)
    assert result.year is None

def test_inspect_local_album_accepts_individual_audio_file(tmp_path, monkeypatch):
    file = tmp_path / "un-numbered-track.m4a"
    file.touch()
    monkeypatch.setattr(
        album_search,
        "MutagenFile",
        lambda path, easy: FakeAudio(
            {
                "title": ["Track Title"],
                "artist": ["Track Artist"],
                "albumartist": ["Release Artist"],
                "album": ["Parent Release"],
            },
            201.5,
        ),
    )

    result = album_search.inspect_local_album(file)

    assert result.path == tmp_path
    assert result.artist == "Release Artist"
    assert result.album == "Parent Release"
    assert result.audio_files == (file,)
    assert result.tracks[0].title == "Track Title"
    assert result.tracks[0].artist == "Track Artist"
    assert result.tracks[0].track_number == 1
    assert result.tracks[0].duration_ms == 201500

def test_discover_album_editions_uses_song_search_for_individual_file(
    tmp_path, monkeypatch
):
    file = tmp_path / "track.m4a"
    file.touch()
    monkeypatch.setattr(
        album_search,
        "MutagenFile",
        lambda path, easy: FakeAudio(
            {"title": ["Track"], "artist": ["Artist"], "album": ["Release"]}
        ),
    )
    candidate = album_search.AlbumCandidate(
        123,
        "Release",
        "Release Artist",
        8,
        "2024-01-01",
        "US",
        "https://music.apple.com/us/album/release/123",
        {
            "trackId": 456,
            "trackName": "Track",
            "artistName": "Artist",
            "trackNumber": 3,
            "discNumber": 1,
            "trackTimeMillis": 180000,
        },
        track_id=456,
    )
    calls = []
    monkeypatch.setattr(
        album_search,
        "search_track_candidates",
        lambda title, artist, country, limit: (
            calls.append((title, artist, country)) or [candidate]
        ),
    )

    local, ranked = album_search.discover_album_editions(file)

    assert local.audio_files == (file,)
    assert len(calls) == 6
    assert ranked[0].single_track_match
    assert ranked[0].candidate.track_id == 456
