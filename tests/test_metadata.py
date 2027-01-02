from novatag.metadata import Album
from novatag.metadata import find_song
from novatag.metadata import Song
from novatag.types import DiscNumber
from novatag.types import TrackNumber
from tests.conftest import dummy_song


def test_album():
    album = Album(
        album_artist="Album Artist",
        copyright="℗ 2010 Album Copyright",
        artwork_url="cover-url",
    )
    assert album.album_artist == "Album Artist"
    assert album.copyright == "℗ 2010 Album Copyright"
    assert album.artwork_url == "cover-url"
    assert album.album_artists == ["Album Artist"]


def test_song():
    song = Song(
        album=Album(
            album_artist="Album Artist",
            copyright="℗ 2010 Album Copyright",
            artwork_url="cover-url",
        ),
        collection_id=12345,
        artist="Track Artist",
        album_name="Test Album Namè",
        media_kind="song",
        disc_number=DiscNumber(2),
        disc_total=3,
        track_number=TrackNumber(3),
        track_total=12,
        title="Track (feat. Other & $Artist) [Bonus Track]",
        genre="Test Genré",
        content_id=98765,
        rating="explicit",
        release_date="2010-01-01T07:00:00Z",
        compilation=True,
    )

    assert song.album_artist == "Album Artist"
    assert song.artists == ["Track Artist"]
    assert song.album_artists == ["Album Artist"]
    assert song.genres == ["Test Genré"]
    assert song.copyright == "℗ 2010 Album Copyright"
    assert song.collection_id == 12345
    assert song.artist == "Track Artist"
    assert song.album_name == "Test Album Namè"
    assert song.media_kind == "song"
    assert song.disc_number == 2
    assert song.disc_total == 3
    assert song.track_number == 3
    assert song.track_total == 12
    assert song.title == "Track (feat. Other & $Artist) [Bonus Track]"
    assert song.genre == "Test Genré"
    assert song.content_id == 98765
    assert song.rating == "explicit"
    assert song.release_date == "2010-01-01T07:00:00Z"
    assert song.compilation
    assert song.artwork_url == "cover-url"
    assert song.track_number_padded == "2-03"


def test_find_song():
    first_song = dummy_song(disc=1, track=2)
    second_song = dummy_song(disc=3, track=4)
    songs = [first_song, second_song]

    assert find_song(songs, disc=DiscNumber(3), track=TrackNumber(4)) == second_song


def test_find_song_not_matching():
    assert find_song([], disc=DiscNumber(3), track=TrackNumber(4)) is None
    assert (
        find_song(
            [dummy_song(disc=3, track=4)],
            disc=DiscNumber(3),
            track=TrackNumber(2),
        )
        is None
    )
    assert (
        find_song(
            [dummy_song(disc=3, track=4)],
            disc=DiscNumber(1),
            track=TrackNumber(4),
        )
        is None
    )


def test_compound_artist_display_name_is_not_split():
    album = Album(
        album_artist="Chase & Status",
        copyright="",
        artwork_url="",
    )
    song = dummy_song()
    song.artist = "Chase & Status"
    song.artists = ["Chase & Status"]

    assert album.album_artists == ["Chase & Status"]
    assert song.artists == ["Chase & Status"]


def test_structured_artist_and_genre_values_are_preserved():
    album = Album(
        album_artist="Primary Album Artist feat. Guest",
        copyright="",
        artwork_url="",
        album_artists=["Primary Album Artist", "Guest"],
    )
    song = dummy_song()
    song.album = album
    song.artist = "Primary Artist feat. Guest"
    song.artists = ["Primary Artist", "Guest"]
    song.genres = ["R&B", "Hip-Hop"]

    assert song.artist == "Primary Artist feat. Guest"
    assert song.artists == ["Primary Artist", "Guest"]
    assert song.album_artist == "Primary Album Artist feat. Guest"
    assert song.album_artists == ["Primary Album Artist", "Guest"]
    assert song.genres == ["R&B", "Hip-Hop"]


def test_compound_genres_use_only_controlled_mappings():
    from novatag.metadata.genre import genre_values

    assert genre_values("R&B/Hip-Hop") == ["R&B", "Hip-Hop"]
    assert genre_values("Hip-Hop/Rap") == ["Hip-Hop", "Rap"]
    assert genre_values("R&B/Soul") == ["R&B", "Soul"]
    assert genre_values("Singer/Songwriter") == ["Singer/Songwriter"]
    assert genre_values("Christian & Gospel") == ["Christian & Gospel"]
    assert genre_values("Chase & Status") == ["Chase & Status"]


def test_genre_values_deduplicate_without_reordering():
    from novatag.metadata.genre import genre_values

    assert genre_values(["R&B/Hip-Hop", "Hip-Hop", "Electronic"]) == [
        "R&B",
        "Hip-Hop",
        "Electronic",
    ]


def test_additional_explicit_genre_separators_are_supported():
    from novatag.metadata.genre import genre_values

    assert genre_values("Genre One/ Genre Two") == ["Genre One", "Genre Two"]
    assert genre_values("Genre One / Genre Two") == ["Genre One", "Genre Two"]
    assert genre_values("Genre One | Genre Two") == ["Genre One", "Genre Two"]
    assert genre_values("Singer/Songwriter") == ["Singer/Songwriter"]
    assert genre_values("R&B/Hip-Hop") == ["R&B", "Hip-Hop"]


def test_semicolon_separated_genres_become_individual_values():
    from novatag.metadata.genre import genre_values

    assert genre_values("Drum And Bass; Electronic") == [
        "Drum And Bass",
        "Electronic",
    ]
    assert genre_values(["Electronic; Drum And Bass", "Electronic"]) == [
        "Electronic",
        "Drum And Bass",
    ]


def test_song_release_year_prefers_album_release_date():
    song = dummy_song()
    song.album.release_date = "2019-05-31T07:00:00Z"
    song.release_date = "2023-11-10T08:00:00Z"

    assert song.release_year == "2019"
