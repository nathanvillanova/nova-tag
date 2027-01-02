import pytest

from novatag.errors import novatagError
from novatag.metadata import find_song
from novatag.store.constants import StoreKey
from novatag.store.data_parser import _find_album
from novatag.store.data_parser import _find_songs
from novatag.store.data_parser import extract_by_key
from novatag.store.data_parser import extract_songs
from novatag.store.data_parser import to_album
from novatag.store.data_parser import to_song
from novatag.types import DiscNumber
from novatag.types import TrackNumber
from tests.conftest import assert_dummy_test_album
from tests.conftest import assert_dummy_test_song
from tests.conftest import dummy_album


def test_extract_songs(test_metadata):
    songs = extract_songs(test_metadata)

    assert len(songs) == 14

    song = find_song(songs, disc=DiscNumber(1), track=TrackNumber(3))

    assert song is not None
    assert song.album_artist == "Example Lead Artist"
    assert song.copyright == "℗ 2026 Example Records"

    assert song.collection_id == 20001
    assert song.album_name == "Synthetic Test Album"
    assert song.media_kind == "song"
    assert song.disc_number == 1
    assert song.track_number == 3
    assert song.title == "Synthetic Track 03"


def test_extract_songs_using_invalid_metadata_with_format_error():
    with pytest.raises(novatagError, match="format error"):
        extract_songs("")


@pytest.mark.parametrize(
    "json_str",
    [
        '{"test":[], "resultCount": 0}',
        '{"results":[], "test": 0}',
        '{"results":[], "resultCount": 0}',
    ],
)
def test_extract_songs_using_invalid_metadata_with_empty_results(json_str: str):
    with pytest.raises(novatagError, match="results empty"):
        extract_songs(json_str)


def test_find_album(album_metadata_as_json_obj):
    album = _find_album(album_metadata_as_json_obj)

    assert_dummy_test_album(album)


def test_find_album_using_invalid_metadata():
    with pytest.raises(novatagError, match="No album found"):
        _find_album([])
    with pytest.raises(novatagError, match="No album found"):
        _find_album([{"collectionType": "Not Album"}])


def test_to_album(album_metadata_as_json_obj):
    album = to_album(album_metadata_as_json_obj[0])

    assert_dummy_test_album(album)


def test_to_album_using_invalid_metadata():
    with pytest.raises(novatagError):
        to_album({"invalid-key": "value"})


def test_find_songs(song_metadata_as_json_obj, test_album):
    songs = _find_songs(song_metadata_as_json_obj, test_album)

    assert len(songs) == 2

    song = find_song(songs, disc=DiscNumber(2), track=TrackNumber(3))
    assert_dummy_test_song(song)


def test_find_songs_using_invalid_metadata():
    test_album = dummy_album()

    assert _find_songs([], test_album) == []
    assert _find_songs([{"something": "not song"}], test_album) == []
    assert _find_songs([{"kind": "not song"}], test_album) == []


def test_to_song(song_metadata_as_json_obj, test_album):
    song = to_song(test_album, song_metadata_as_json_obj[0])

    assert_dummy_test_song(song)


def test_to_song_using_invalid_metadata(test_album):
    with pytest.raises(novatagError):
        to_song(test_album, {"invalid-key": "value"})


def test_extract_by_key():
    assert extract_by_key(StoreKey.MEDIA_KIND, {"kind": "song"}) == "song"


def test_extract_by_key_using_invalid_metadata():
    with pytest.raises(novatagError, match="Unknown metadata key"):
        extract_by_key("invalid-key", {"kind": "song"})  # type: ignore[ty:invalid-argument-type]
    with pytest.raises(novatagError, match="Metadata key not found"):
        extract_by_key(StoreKey.MEDIA_KIND, {"invalid-key": "song"})


def test_to_song_reads_optional_composer_and_genre_names(test_album):
    song = to_song(
        test_album,
        {
            "kind": "song",
            "trackNumber": 1,
            "trackCount": 1,
            "discNumber": 1,
            "discCount": 1,
            "trackCensoredName": "Track",
            "artistName": "Artist A feat. Artist B",
            "releaseDate": "2025-01-01T00:00:00Z",
            "primaryGenreName": "R&B/Hip-Hop",
            "genreNames": ["R&B", "Hip-Hop"],
            "collectionCensoredName": "Album",
            "trackId": 10,
            "collectionId": 20,
            "trackExplicitness": "notExplicit",
            "composerName": "Composer A",
        },
    )
    assert song.composer_name == "Composer A"
    assert song.genres == ["R&B", "Hip-Hop"]


def test_to_song_prefers_uncensored_apple_track_name(test_album):
    song = to_song(
        test_album,
        {
            "kind": "song",
            "trackNumber": 1,
            "trackCount": 1,
            "discNumber": 1,
            "discCount": 1,
            "trackCensoredName": "Shut Up",
            "trackName": "Shut Up (feat. Suku)",
            "artistName": "Chase & Status",
            "releaseDate": "2019-05-31T07:00:00Z",
            "primaryGenreName": "Drum And Bass",
            "collectionCensoredName": "RTRN II JUNGLE",
            "trackId": 10,
            "collectionId": 20,
            "trackExplicitness": "notExplicit",
        },
    )

    assert song.title == "Shut Up (feat. Suku)"


def test_to_album_reads_release_date_from_album_lookup():
    album = to_album(
        {
            "artistName": "Chase & Status",
            "copyright": "℗ 2019 Chase & Status",
            "artworkUrl100": "https://example.com/cover.jpg",
            "releaseDate": "2019-05-31T07:00:00Z",
        }
    )

    assert album.release_date == "2019-05-31T07:00:00Z"


def test_to_song_prefers_featured_credit_from_censored_title_when_needed(test_album):
    song = to_song(
        test_album,
        {
            "kind": "song",
            "trackNumber": 1,
            "trackCount": 1,
            "discNumber": 1,
            "discCount": 1,
            "trackCensoredName": "Shut Up (feat. Suku)",
            "trackName": "Shut Up",
            "artistName": "Chase & Status",
            "releaseDate": "2019-05-31T07:00:00Z",
            "primaryGenreName": "Dance",
            "collectionCensoredName": "RTRN II JUNGLE",
            "trackId": 10,
            "collectionId": 20,
            "trackExplicitness": "notExplicit",
        },
    )

    assert song.title == "Shut Up (feat. Suku)"


def test_to_album_reads_collection_explicitness():
    album = to_album(
        {
            "artistName": "Artist",
            "copyright": "Copyright",
            "artworkUrl100": "cover",
            "collectionExplicitness": "explicit",
        }
    )
    assert album.content_rating == "explicit"


def test_track_explicit_rating_overrides_clean_collection_and_logs_conflict(
    caplog, test_album
):
    test_album.content_rating = "cleaned"
    song = to_song(
        test_album,
        {
            "kind": "song",
            "trackNumber": 1,
            "trackCount": 1,
            "discNumber": 1,
            "discCount": 1,
            "trackCensoredName": "Explicit Track",
            "artistName": "Artist",
            "releaseDate": "2025-01-01T00:00:00Z",
            "primaryGenreName": "Rock",
            "collectionCensoredName": "Album",
            "trackId": 10,
            "collectionId": 20,
            "trackExplicitness": "explicit",
        },
    )
    from novatag.store.data_parser import _log_content_rating_conflicts

    _log_content_rating_conflicts([song], test_album.content_rating)
    assert song.rating == "explicit"
    assert "collection is clean but track is explicit" in caplog.text


def test_missing_track_rating_falls_back_to_collection_rating(test_album):
    test_album.content_rating = "explicit"
    song = to_song(
        test_album,
        {
            "kind": "song",
            "trackNumber": 1,
            "trackCount": 1,
            "discNumber": 1,
            "discCount": 1,
            "trackCensoredName": "Track",
            "artistName": "Artist",
            "releaseDate": "2025-01-01T00:00:00Z",
            "primaryGenreName": "Rock",
            "collectionCensoredName": "Album",
            "trackId": 10,
            "collectionId": 20,
        },
    )
    assert song.rating == "explicit"


def test_collection_rating_is_resolved_from_track_lookup_rows():
    from novatag.store.data_parser import _collection_content_rating

    assert (
        _collection_content_rating(
            [
                {"collectionExplicitness": "cleaned"},
                {"collectionExplicitness": "explicit"},
                {"collectionExplicitness": "notExplicit"},
            ]
        )
        == "explicit"
    )


def test_any_explicit_track_prevents_clean_album_classification(caplog):
    import json

    from novatag.store.data_parser import extract_songs

    payload = {
        "results": [
            {
                "collectionType": "Album",
                "artistName": "Artist",
                "copyright": "Copyright",
                "artworkUrl100": "cover",
                "collectionExplicitness": "cleaned",
            },
            {
                "kind": "song",
                "trackNumber": 1,
                "trackCount": 1,
                "discNumber": 1,
                "discCount": 1,
                "trackCensoredName": "Explicit Track",
                "artistName": "Artist",
                "releaseDate": "2025-01-01T00:00:00Z",
                "primaryGenreName": "Rock",
                "collectionCensoredName": "Album",
                "trackId": 10,
                "collectionId": 20,
                "trackExplicitness": "explicit",
            },
        ]
    }

    songs = extract_songs(json.dumps(payload))

    assert songs[0].rating == "explicit"
    assert songs[0].album.content_rating == "explicit"
    assert "collection is clean but track is explicit" in caplog.text



@pytest.mark.parametrize(
    "release_type", ["Album", "Single", "EP", "Compilation", "Live", "Remix"]
)
def test_find_album_accepts_supported_music_release_types(release_type):
    album = _find_album(
        [
            {
                "collectionType": release_type,
                "artistName": "Artist",
                "copyright": "Copyright",
                "artworkUrl100": "cover",
            }
        ]
    )
    assert album.album_artist == "Artist"
