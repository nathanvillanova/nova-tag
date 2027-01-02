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


def test_inspect_local_album_preserves_track_artist_for_song_discovery(
    tmp_path, monkeypatch
):
    (tmp_path / "01 - Remix.mp3").touch()
    monkeypatch.setattr(
        album_search,
        "MutagenFile",
        lambda path, easy: FakeAudio(
            {
                "artist": ["deadmau5"],
                "album": ["I Remember (John Summit Remix)"],
                "title": ["I Remember (John Summit Remix)"],
                "tracknumber": ["1"],
            }
        ),
    )
    result = album_search.inspect_local_album(tmp_path)
    assert result.artist == "deadmau5"
    assert result.tracks[0].artist == "deadmau5"


def test_song_discovery_matches_track_artist_inside_combined_apple_credit(monkeypatch):
    monkeypatch.setattr(
        album_search,
        "_request_json",
        lambda url: {
            "results": [
                {
                    "wrapperType": "track",
                    "trackName": "I Remember (John Summit Remix)",
                    "artistName": "deadmau5 & Kaskade",
                    "collectionArtistName": "deadmau5 & Kaskade",
                    "collectionId": 1694391509,
                    "collectionName": "I Remember (John Summit Remix) - Single",
                    "trackCount": 1,
                    "releaseDate": "2023-10-13T00:00:00Z",
                    "collectionViewUrl": "https://music.apple.com/us/album/i-remember-john-summit-remix-single/1694391509",
                },
                {
                    "wrapperType": "track",
                    "trackName": "I Remember (John Summit Remix)",
                    "artistName": "Unrelated Artist",
                    "collectionArtistName": "Unrelated Artist",
                    "collectionId": 999,
                    "collectionName": "Unrelated Release",
                    "trackCount": 1,
                    "collectionViewUrl": "https://music.apple.com/us/album/unrelated/999",
                },
            ]
        },
    )
    candidates = album_search.search_track_album_candidates(
        "I Remember (John Summit Remix)",
        "deadmau5",
        country="us",
        local_track_artist="deadmau5",
    )
    assert [candidate.collection_id for candidate in candidates] == [1694391509]
    assert candidates[0].title == "I Remember (John Summit Remix) - Single"



def test_track_title_search_terms_include_core_for_remix_annotations():
    assert album_search._track_title_search_terms("I Remember (John Summit Remix)") == (
        "I Remember (John Summit Remix)",
        "I Remember",
    )


def test_song_discovery_uses_core_query_but_keeps_exact_track_filter(monkeypatch):
    requested_urls = []

    def fake_request(url):
        requested_urls.append(url)
        return {
            "results": [
                {
                    "wrapperType": "track",
                    "trackName": "I Remember (John Summit Remix)",
                    "artistName": "deadmau5 & Kaskade",
                    "collectionArtistName": "deadmau5 & Kaskade",
                    "collectionId": 1694391509,
                    "collectionName": "I Remember (John Summit Remix) - Single",
                    "trackCount": 1,
                    "collectionViewUrl": "https://music.apple.com/us/album/i-remember-john-summit-remix-single/1694391509",
                },
                {
                    "wrapperType": "track",
                    "trackName": "I Remember Nothing",
                    "artistName": "deadmau5",
                    "collectionArtistName": "deadmau5",
                    "collectionId": 998,
                    "collectionName": "Unrelated original release",
                    "trackCount": 1,
                    "collectionViewUrl": "https://music.apple.com/us/album/unrelated/998",
                },
            ]
        }

    monkeypatch.setattr(album_search, "_request_json", fake_request)
    candidates = album_search.search_track_album_candidates(
        "I Remember (John Summit Remix)",
        "deadmau5",
        country="us",
        local_track_artist="deadmau5",
        search_term="I Remember",
    )
    assert [candidate.collection_id for candidate in candidates] == [1694391509]
    assert "term=I+Remember" in requested_urls[0]


def test_discovery_searches_song_index_across_storefronts_and_core_titles(
    tmp_path, monkeypatch
):
    (tmp_path / "01 - Remix.mp3").touch()
    monkeypatch.setattr(
        album_search,
        "MutagenFile",
        lambda path, easy: FakeAudio(
            {
                "artist": ["deadmau5"],
                "albumartist": ["deadmau5"],
                "album": ["I Remember (John Summit Remix)"],
                "title": ["I Remember (John Summit Remix)"],
                "tracknumber": ["1"],
            }
        ),
    )
    monkeypatch.setattr(album_search, "search_artist_ids", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        album_search, "lookup_artist_albums", lambda *args, **kwargs: []
    )
    monkeypatch.setattr(
        album_search, "search_album_candidates", lambda *args, **kwargs: []
    )
    calls = []

    def capture_search(title, artist, country="us", limit=50, **kwargs):
        calls.append((title, kwargs.get("search_term"), country))
        return []

    monkeypatch.setattr(album_search, "search_track_album_candidates", capture_search)
    local, ranked = album_search.discover_album_editions(tmp_path)
    assert local.album == "I Remember (John Summit Remix)"
    assert ranked == []
    assert ("I Remember (John Summit Remix)", "I Remember", "gb") in calls
    assert ("I Remember (John Summit Remix)", "I Remember", "us") in calls
    assert {country for _, _, country in calls} >= {"us", "br", "pt", "gb", "es", "sa"}
