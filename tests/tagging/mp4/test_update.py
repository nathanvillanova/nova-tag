import struct
from pathlib import Path
from typing import cast
from unittest.mock import MagicMock, call

import mutagen
import mutagen.mp4
import pytest

from novatag.errors import novatagError
from novatag.file_types.mp4.atom_inspection import _collect_item_list_details
from novatag.file_types.mp4.atom_inspection import read_item_list_container_info
from novatag.file_types.mp4.atom_inspection import read_item_list_text_values
from novatag.file_types.mp4.constants import Mp4Mapping
from novatag.file_types.mp4.update import _modify_mp4_file
from novatag.file_types.mp4.update import _to_artwork
from novatag.file_types.mp4.update import update_metadata
from novatag.metadata import Artwork
from novatag.metadata import Song
from novatag.mime_type import MimeType


def test_modify_mp4_file(test_song: Song):
    mock_mp4_file = _mocked_mp4_file()
    updated_mock_mp4_file = _modify_mp4_file(mock_mp4_file, test_song)

    assert updated_mock_mp4_file[Mp4Mapping.ARTIST] == [test_song.artist]
    assert updated_mock_mp4_file[Mp4Mapping.TITLE] == test_song.title
    assert updated_mock_mp4_file[Mp4Mapping.ALBUM_NAME] == test_song.album_name
    assert updated_mock_mp4_file[Mp4Mapping.GENRE] == test_song.genres
    assert [
        bytes(value).decode("utf-8")
        for value in updated_mock_mp4_file[Mp4Mapping.ARTISTS]
    ] == test_song.artists
    assert [
        bytes(value).decode("utf-8")
        for value in updated_mock_mp4_file[Mp4Mapping.ALBUM_ARTISTS]
    ] == test_song.album_artists
    test_song.artist_ids = ["artist-mbid-1", "artist-mbid-2"]
    test_song.album.album_artist_ids = ["album-artist-mbid"]
    updated_mock_mp4_file = _modify_mp4_file(mock_mp4_file, test_song)
    assert [
        bytes(value).decode("utf-8")
        for value in updated_mock_mp4_file[Mp4Mapping.MUSICBRAINZ_ARTIST_ID]
    ] == test_song.artist_ids
    assert [
        bytes(value).decode("utf-8")
        for value in updated_mock_mp4_file[Mp4Mapping.MUSICBRAINZ_ALBUM_ARTIST_ID]
    ] == test_song.album_artist_ids
    assert updated_mock_mp4_file[Mp4Mapping.RELEASE_DATE] == [test_song.release_year]
    test_song.album.original_release_date = "2019-05-31"
    test_song.album.original_release_year = "2019"
    updated_mock_mp4_file = _modify_mp4_file(_mocked_mp4_file(), test_song)
    assert [
        bytes(value).decode("utf-8")
        for value in updated_mock_mp4_file[Mp4Mapping.ORIGINAL_DATE]
    ] == ["2019-05-31"]
    assert [
        bytes(value).decode("utf-8")
        for value in updated_mock_mp4_file[Mp4Mapping.ORIGINAL_YEAR]
    ] == ["2019"]
    assert updated_mock_mp4_file[Mp4Mapping.DISC_NUMBER] == [
        (test_song.disc_number, test_song.disc_total)
    ]
    assert updated_mock_mp4_file[Mp4Mapping.TRACK_NUMBER] == [
        (test_song.track_number, test_song.track_total)
    ]
    assert updated_mock_mp4_file[Mp4Mapping.RATING] == [1]
    assert updated_mock_mp4_file[Mp4Mapping.MEDIA_TYPE] == [1]
    assert updated_mock_mp4_file[Mp4Mapping.ALBUM_ARTIST] == test_song.album_artist
    assert updated_mock_mp4_file[Mp4Mapping.COPYRIGHT] == test_song.copyright
    assert updated_mock_mp4_file[Mp4Mapping.COMPILATION] == test_song.compilation
    assert updated_mock_mp4_file[Mp4Mapping.CONTENT_ID] == [test_song.content_id]
    assert Mp4Mapping.ARTWORK not in updated_mock_mp4_file


def test_modify_mp4_file_writes_individual_artist_values_in_standard_artist_atom(
    test_song: Song,
):
    test_song.artist = "Chase & Status"
    test_song.artist_values = ["Chase & Status", "Suku"]
    updated = _modify_mp4_file(_mocked_mp4_file(), test_song)
    assert updated[Mp4Mapping.ARTIST] == ["Chase & Status", "Suku"]


def test_modify_mp4_file_with_cover(test_song: Song):
    artwork = Artwork(b"artwork-value", MimeType.JPEG)
    mock_mp4_file = _mocked_mp4_file()
    mock_mp4_file[Mp4Mapping.ARTWORK] = [
        mutagen.mp4.MP4Cover(
            b"old-cover-1", imageformat=mutagen.mp4.MP4Cover.FORMAT_JPEG
        ),
        mutagen.mp4.MP4Cover(
            b"old-cover-2", imageformat=mutagen.mp4.MP4Cover.FORMAT_PNG
        ),
    ]
    updated_mock_mp4_file = _modify_mp4_file(mock_mp4_file, test_song, artwork)

    assert updated_mock_mp4_file[Mp4Mapping.ARTWORK] == [
        mutagen.mp4.MP4Cover(
            artwork.content, imageformat=mutagen.mp4.MP4Cover.FORMAT_JPEG
        )
    ]
    assert updated_mock_mp4_file[Mp4Mapping.ARTIST] == [test_song.artist]


def test_metadata_updating(monkeypatch, test_song: Song):
    mock_mp4_file = MagicMock()
    monkeypatch.setattr(
        "novatag.file_types.mp4.update.read_metadata_raw", lambda *args: mock_mp4_file
    )

    result = update_metadata(Path("dummy.m4a"), test_song)

    assert mock_mp4_file.save.call_args == call()
    assert result == mock_mp4_file


def test_metadata_updating_with_artwork(monkeypatch, test_song: Song):
    artwork = Artwork(b"artwork-value", MimeType.JPEG)
    mock_mp4_file = MagicMock()
    monkeypatch.setattr(
        "novatag.file_types.mp4.update.read_metadata_raw", lambda *args: mock_mp4_file
    )
    mock_modify_mp4_file = MagicMock()
    monkeypatch.setattr(
        "novatag.file_types.mp4.update._modify_mp4_file", mock_modify_mp4_file
    )

    result = update_metadata(Path("dummy.m4a"), test_song, artwork)

    assert mock_modify_mp4_file.call_args == call(
        mock_mp4_file, test_song, artwork, remove_unsynced_lyrics=True
    )
    assert mock_mp4_file.save.call_args == call()
    assert result == mock_mp4_file


def test_metadata_updating_file_read_error(monkeypatch, test_song):
    def _raise(*args):
        raise novatagError("read-error")

    monkeypatch.setattr("novatag.file_types.mp4.update.read_metadata_raw", _raise)

    with pytest.raises(novatagError, match="read-error"):
        update_metadata(Path("dummy.m4a"), test_song)


def test_metadata_updating_file_save_error(monkeypatch, test_song):
    mock_mp4_file = MagicMock()
    mock_mp4_file.save.side_effect = mutagen.MutagenError("save-error")
    monkeypatch.setattr(
        "novatag.file_types.mp4.update.read_metadata_raw", lambda *args: mock_mp4_file
    )

    with pytest.raises(novatagError, match="save-error"):
        update_metadata(Path("dummy.m4a"), test_song)
    assert mock_mp4_file.save.call_args == call()


def test_to_artwork_with_jpg():
    artwork = Artwork(b"artwork-value", MimeType.JPEG)

    mp4_artwork = _to_artwork(artwork)

    assert mp4_artwork == mutagen.mp4.MP4Cover(
        b"artwork-value", imageformat=mutagen.mp4.MP4Cover.FORMAT_JPEG
    )


def test_to_artwork_with_png():
    artwork = Artwork(b"artwork-value", MimeType.PNG)

    mp4_artwork = _to_artwork(artwork)

    assert mp4_artwork == mutagen.mp4.MP4Cover(
        b"artwork-value", imageformat=mutagen.mp4.MP4Cover.FORMAT_PNG
    )


def test_to_artwork_with_unsupported_filetype():
    artwork = Artwork(content=b"artwork-value", mimetype="unknown")  # type: ignore[ty:invalid-argument-type]

    with pytest.raises(novatagError, match="Unknown artwork mime type"):
        _to_artwork(artwork)


def test_update_fails_for_original_file(monkeypatch, test_song: Song):
    mock_mp4_file = MagicMock(tags={"apID": "owner information"})
    monkeypatch.setattr(
        "novatag.file_types.mp4.update.read_metadata_raw", lambda *args: mock_mp4_file
    )

    with pytest.raises(novatagError, match="original iTunes Store file"):
        update_metadata(Path("dummy.m4a"), test_song)


def _mocked_mp4_file() -> MagicMock:
    mocked_dict = MagicMock()
    real_dict: dict = {}
    mocked_dict.__setitem__.side_effect = real_dict.__setitem__
    mocked_dict.__getitem__.side_effect = real_dict.__getitem__
    return mocked_dict


def test_mp4_multivalue_tags_use_one_freeform_atom(test_song: Song):
    tags = mutagen.mp4.MP4Tags()
    tags[Mp4Mapping.ARTISTS.value] = [
        mutagen.mp4.MP4FreeForm(b"Artist One"),
        mutagen.mp4.MP4FreeForm(b"Artist Two"),
    ]
    tags[Mp4Mapping.ALBUM_ARTISTS.value] = [
        mutagen.mp4.MP4FreeForm(b"Album Artist One"),
        mutagen.mp4.MP4FreeForm(b"Album Artist Two"),
    ]

    assert list(tags.keys()).count(Mp4Mapping.ARTISTS.value) == 1
    assert list(tags.keys()).count(Mp4Mapping.ALBUM_ARTISTS.value) == 1
    assert [
        bytes(value).decode("utf-8") for value in tags[Mp4Mapping.ARTISTS.value]
    ] == [
        "Artist One",
        "Artist Two",
    ]
    assert [
        bytes(value).decode("utf-8") for value in tags[Mp4Mapping.ALBUM_ARTISTS.value]
    ] == [
        "Album Artist One",
        "Album Artist Two",
    ]


def test_mp4_multivalue_genre_is_one_standard_atom():
    tags = mutagen.mp4.MP4Tags()
    tags[Mp4Mapping.GENRE.value] = ["R&B", "Hip-Hop"]

    assert list(tags.keys()).count(Mp4Mapping.GENRE.value) == 1
    assert tags[Mp4Mapping.GENRE.value] == ["R&B", "Hip-Hop"]


def test_mp4_freeform_artist_values_serialize_inside_one_atom():
    tags = mutagen.mp4.MP4Tags()
    key = Mp4Mapping.ARTISTS.value
    values = [
        mutagen.mp4.MP4FreeForm(b"Chase & Status"),
        mutagen.mp4.MP4FreeForm(b"Example Guest"),
    ]
    tags[key] = values

    rendered_atom = tags._render(key, tags[key])

    assert rendered_atom.count(b"----") == 1
    assert rendered_atom.count(b"data") == 2
    assert b"Chase & Status" in rendered_atom
    assert b"Example Guest" in rendered_atom


def test_mp4_genres_serialize_inside_one_standard_atom():
    tags = mutagen.mp4.MP4Tags()
    key = Mp4Mapping.GENRE.value
    tags[key] = ["R&B", "Hip-Hop"]

    rendered_atom = tags._render(key, tags[key])

    assert rendered_atom.count("©gen".encode("latin-1")) == 1
    assert rendered_atom.count(b"data") == 2


def test_mp4_musicbrainz_id_values_serialize_inside_one_atom(test_song: Song):
    from novatag.file_types.mp4.update import _modify_mp4_file

    test_song.artist_ids = ["artist-mbid-one", "artist-mbid-two"]
    test_song.album.album_artist_ids = ["album-artist-mbid"]
    tags = mutagen.mp4.MP4Tags()
    _modify_mp4_file(cast(mutagen.mp4.MP4, tags), test_song)

    artist_key = Mp4Mapping.MUSICBRAINZ_ARTIST_ID.value
    album_artist_key = Mp4Mapping.MUSICBRAINZ_ALBUM_ARTIST_ID.value
    artist_atom = tags._render(artist_key, tags[artist_key])
    album_artist_atom = tags._render(album_artist_key, tags[album_artist_key])

    assert artist_atom.count(b"----") == 1
    assert artist_atom.count(b"data") == 2
    assert album_artist_atom.count(b"----") == 1
    assert album_artist_atom.count(b"data") == 1


def test_mp4_writer_splits_combined_genre_values_at_serialization_boundary(
    test_song: Song,
):
    test_song.genres = ["Drum And Bass; Electronic"]

    updated = _modify_mp4_file(_mocked_mp4_file(), test_song)

    assert updated[Mp4Mapping.GENRE] == ["Drum And Bass", "Electronic"]


def test_mp4_year_is_rendered_as_a_standard_text_value(test_song: Song):
    tags = mutagen.mp4.MP4Tags()
    tags[Mp4Mapping.RELEASE_DATE.value] = [test_song.release_year]

    rendered_atom = tags._render(
        Mp4Mapping.RELEASE_DATE.value, tags[Mp4Mapping.RELEASE_DATE.value]
    )

    assert b"\xa9day" in rendered_atom
    assert test_song.release_year.encode("utf-8") in rendered_atom


def test_modify_mp4_file_removes_embedded_unsynchronised_lyrics_by_default(
    test_song: Song,
):
    tags = mutagen.mp4.MP4Tags()
    tags[Mp4Mapping.LYRICS.value] = ["old embedded lyrics"]
    tags["----:com.apple.iTunes:UNSYNCEDLYRICS"] = [
        mutagen.mp4.MP4FreeForm(b"legacy unsynchronised lyrics")
    ]
    tags["----:com.apple.iTunes:LYRICS"] = [
        mutagen.mp4.MP4FreeForm(b"legacy lyrics field")
    ]
    tags["----:org.example:UNSYNCEDLYRICS"] = [
        mutagen.mp4.MP4FreeForm(b"other namespace lyrics")
    ]
    tags["----:com.apple.iTunes:UNSYNCED LYRICS"] = [
        mutagen.mp4.MP4FreeForm(b"legacy spaced lyrics field")
    ]

    _modify_mp4_file(cast(mutagen.mp4.MP4, tags), test_song)

    assert Mp4Mapping.LYRICS.value not in tags
    assert "----:com.apple.iTunes:UNSYNCEDLYRICS" not in tags
    assert "----:com.apple.iTunes:LYRICS" not in tags
    assert "----:org.example:UNSYNCEDLYRICS" not in tags
    assert "----:com.apple.iTunes:UNSYNCED LYRICS" not in tags


def test_modify_mp4_file_can_preserve_embedded_lyrics_when_explicitly_requested(
    test_song: Song,
):
    tags = mutagen.mp4.MP4Tags()
    tags[Mp4Mapping.LYRICS.value] = ["existing lyrics"]

    _modify_mp4_file(
        cast(mutagen.mp4.MP4, tags),
        test_song,
        remove_unsynced_lyrics=False,
    )

    assert tags[Mp4Mapping.LYRICS.value] == ["existing lyrics"]


def test_independent_mp4_atom_reader_reads_every_standard_and_freeform_value(
    tmp_path,
):
    import struct

    from novatag.file_types.mp4.atom_inspection import read_item_list_data_atoms
    from novatag.file_types.mp4.atom_inspection import read_item_list_data_values
    from novatag.file_types.mp4.atom_inspection import read_item_list_text_values

    def atom(name: bytes, payload: bytes) -> bytes:
        return struct.pack(">I4s", len(payload) + 8, name) + payload

    def data_box(value: str) -> bytes:
        return atom(b"data", struct.pack(">II", 1, 0) + value.encode("utf-8"))

    def binary_box(data_type: int, value: bytes) -> bytes:
        return atom(b"data", struct.pack(">II", data_type, 0) + value)

    def freeform(name: str, values: list[str]) -> bytes:
        return atom(
            b"----",
            atom(b"mean", b"\x00\x00\x00\x00com.apple.iTunes")
            + atom(b"name", b"\x00\x00\x00\x00" + name.encode())
            + b"".join(data_box(value) for value in values),
        )

    item_list = atom(
        b"ilst",
        atom(b"\xa9ART", data_box("Chase & Status") + data_box("Suku"))
        + atom(b"\xa9gen", data_box("Drum And Bass") + data_box("Electronic"))
        + atom(b"\xa9day", data_box("2019"))
        + atom(b"rtng", binary_box(21, b"\x01"))
        + atom(b"cpil", binary_box(21, b"\x00"))
        + atom(b"cnID", binary_box(21, (123).to_bytes(4, "big")))
        + atom(b"stik", binary_box(21, b"\x01"))
        + atom(b"trkn", binary_box(0, struct.pack(">4H", 0, 1, 12, 0)))
        + atom(b"disk", binary_box(0, struct.pack(">3H", 0, 1, 2)))
        + atom(b"covr", binary_box(13, b"artwork"))
        + freeform("ARTISTS", ["Chase & Status", "Suku"]),
    )
    meta = atom(b"meta", b"\x00\x00\x00\x00" + atom(b"hdlr", b"") + item_list)
    moov = atom(b"moov", atom(b"udta", meta))
    duplicate_item_list = atom(
        b"ilst", atom(b"\xa9ART", data_box("Conflicting Duplicate Artist"))
    )
    duplicate_meta = atom(
        b"meta", b"\x00\x00\x00\x00" + atom(b"hdlr", b"") + duplicate_item_list
    )
    duplicate_moov = atom(b"moov", atom(b"udta", duplicate_meta))
    ftyp = atom(b"ftyp", b"M4A \x00\x00\x00\x00M4A ")
    path = tmp_path / "atom-inspection.m4a"
    path.write_bytes(ftyp + moov + duplicate_moov)

    values = read_item_list_text_values(path)

    assert values["\xa9ART"] == [
        "Chase & Status",
        "Suku",
        "Conflicting Duplicate Artist",
    ]
    assert values["\xa9gen"] == ["Drum And Bass", "Electronic"]
    assert values["\xa9day"] == ["2019"]
    assert values["----:com.apple.iTunes:ARTISTS"] == ["Chase & Status", "Suku"]
    assert "rtng" not in values
    assert "covr" not in values

    raw_atoms = read_item_list_data_atoms(path)
    assert raw_atoms["\xa9ART"] == [
        [(1, b"Chase & Status"), (1, b"Suku")],
        [(1, b"Conflicting Duplicate Artist")],
    ]
    assert raw_atoms["\xa9gen"] == [[(1, b"Drum And Bass"), (1, b"Electronic")]]
    assert raw_atoms["----:com.apple.iTunes:ARTISTS"] == [
        [(1, b"Chase & Status"), (1, b"Suku")]
    ]
    raw_values = read_item_list_data_values(path)
    assert raw_values["rtng"] == [(21, b"\x01")]
    assert raw_values["covr"] == [(13, b"artwork")]
    assert raw_values["trkn"] == [(0, struct.pack(">4H", 0, 1, 12, 0))]


def test_independent_mp4_atom_reader_rejects_truncated_atom(tmp_path):
    from novatag.file_types.mp4.atom_inspection import Mp4AtomError
    from novatag.file_types.mp4.atom_inspection import read_item_list_text_values

    path = tmp_path / "truncated.m4a"
    path.write_bytes(b"\x00\x00\x00\x20moov")
    with pytest.raises(Mp4AtomError, match="Invalid size"):
        read_item_list_text_values(path)


def test_mp4_writer_replaces_case_variant_managed_freeform_fields(test_song: Song):
    tags = mutagen.mp4.MP4Tags()
    tags["----:com.apple.iTunes:Artists"] = [mutagen.mp4.MP4FreeForm(b"Old Artist")]
    tags["----:com.apple.iTunes:Albumartists"] = [
        mutagen.mp4.MP4FreeForm(b"Old Album Artist")
    ]
    tags["----:com.apple.iTunes:OriginalDate"] = [
        mutagen.mp4.MP4FreeForm(b"2018-01-01")
    ]
    tags["----:com.apple.iTunes:Original Date"] = [
        mutagen.mp4.MP4FreeForm(b"2017-01-01")
    ]
    tags["----:com.apple.iTunes:Original_Year"] = [mutagen.mp4.MP4FreeForm(b"2017")]

    test_song.artists = ["Lead Artist", "Guest Artist"]
    test_song.album.album_artists = ["Album Artist"]
    test_song.album.original_release_date = "2019-05-31"

    _modify_mp4_file(cast(mutagen.mp4.MP4, tags), test_song)

    assert "----:com.apple.iTunes:Artists" not in tags
    assert "----:com.apple.iTunes:Albumartists" not in tags
    assert "----:com.apple.iTunes:OriginalDate" not in tags
    assert "----:com.apple.iTunes:Original Date" not in tags
    assert "----:com.apple.iTunes:Original_Year" not in tags
    assert [
        bytes(value).decode("utf-8") for value in tags[Mp4Mapping.ARTISTS.value]
    ] == ["Lead Artist", "Guest Artist"]
    assert [
        bytes(value).decode("utf-8") for value in tags[Mp4Mapping.ALBUM_ARTISTS.value]
    ] == ["Album Artist"]
    assert [
        bytes(value).decode("utf-8") for value in tags[Mp4Mapping.ORIGINAL_DATE.value]
    ] == ["2019-05-31"]


def test_real_m4a_roundtrip_is_readable_by_ffprobe(test_song: Song, tmp_path):
    import json
    from novatag.store.dependencies import resolve_executable
    import subprocess

    from novatag.file_types.mp4.atom_inspection import read_item_list_text_values

    ffmpeg = resolve_executable("ffmpeg")
    ffprobe = resolve_executable("ffprobe")
    assert ffmpeg is not None and ffprobe is not None, (
        "Install FFmpeg and FFprobe with `novatag dependencies install ffmpeg` before running tests."
    )

    path = tmp_path / "synthetic-roundtrip.m4a"
    subprocess.run(  # noqa: S603 - executable is resolved from PATH; arguments are fixed.
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=stereo",
            "-t",
            "0.25",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )

    test_song.artist = "Lead Artist feat. Guest Artist"
    test_song.artist_values = ["Lead Artist", "Guest Artist"]
    test_song.artists = ["Lead Artist", "Guest Artist"]
    test_song.album.album_artists = ["Album Artist"]
    test_song.genres = ["Drum And Bass", "Electronic"]
    test_song.release_date = "2019-01-01"
    test_song.album.original_release_date = "2019-05-31"
    test_song.album.original_release_year = "2019"

    legacy_tags = mutagen.mp4.MP4(path)
    assert legacy_tags.tags is not None
    legacy_tags.tags["----:com.apple.iTunes:Original Date"] = [
        mutagen.mp4.MP4FreeForm(b"2017-01-01")
    ]
    legacy_tags.tags["----:com.apple.iTunes:Original_Year"] = [
        mutagen.mp4.MP4FreeForm(b"2017")
    ]
    legacy_tags.save()

    update_metadata(path, test_song)

    atom_values = read_item_list_text_values(path)

    def normalise_field_name(key: str) -> str:
        return "".join(
            character
            for character in key.rsplit(":", 1)[-1].casefold()
            if character.isalnum()
        )

    original_date_fields = [
        key
        for key in atom_values
        if key.startswith("----:com.apple.iTunes:")
        and normalise_field_name(key) == "originaldate"
    ]
    original_year_fields = [
        key
        for key in atom_values
        if key.startswith("----:com.apple.iTunes:")
        and normalise_field_name(key) == "originalyear"
    ]
    assert len(original_date_fields) == 1
    assert len(original_year_fields) == 1
    assert atom_values[original_date_fields[0]] == ["2019-05-31"]
    assert atom_values[original_year_fields[0]] == ["2019"]
    assert atom_values["©ART"] == ["Lead Artist", "Guest Artist"]
    assert atom_values["©gen"] == ["Drum And Bass", "Electronic"]
    assert atom_values["©day"] == ["2019"]

    probe = subprocess.run(  # noqa: S603 - executable is resolved from PATH; arguments are fixed.
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format_tags",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    tags = json.loads(probe.stdout)["format"]["tags"]
    artist = str(tags.get("artist", "")).casefold()
    genre = str(tags.get("genre", "")).casefold()
    # FFmpeg/FFprobe versions differ in how they present multi-value atoms:
    # some expose the first value, others join every value with semicolons.
    # The independent atom reader above verifies the complete ordered values.
    assert artist in {"lead artist", "lead artist;guest artist"}
    assert genre in {"drum and bass", "drum and bass;electronic"}
    assert tags.get("date") == "2019"


@pytest.mark.integration
def test_real_m4a_update_removes_id32_unsynchronised_lyrics_and_preserves_other_frames(
    test_song: Song, tmp_path, monkeypatch
):
    import io
    from novatag.store.dependencies import resolve_executable
    import struct
    import subprocess

    from mutagen.id3 import ID3
    from mutagen.id3 import TIT2
    from mutagen.id3 import TXXX
    from mutagen.id3 import USLT

    from novatag.file_types.mp4.id3_atoms import has_id32_unsynced_lyrics

    ffmpeg = resolve_executable("ffmpeg")
    assert ffmpeg is not None, (
        "Install FFmpeg with `novatag dependencies install ffmpeg` before running tests."
    )

    def atom(name: bytes, payload: bytes) -> bytes:
        return struct.pack(">I4s", len(payload) + 8, name) + payload

    def split_atoms(data: bytes) -> list[tuple[bytes, bytes]]:
        result = []
        offset = 0
        while offset < len(data):
            size = struct.unpack_from(">I", data, offset)[0]
            name = data[offset + 4 : offset + 8]
            result.append((name, data[offset + 8 : offset + size]))
            offset += size
        return result

    path = tmp_path / "id32-lyrics.m4a"
    subprocess.run(  # noqa: S603 - executable is resolved from PATH; arguments are fixed.
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=stereo",
            "-t",
            "0.25",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )

    id3 = ID3()
    id3.add(USLT(encoding=3, lang="eng", desc="", text="old unsynchronised lyrics"))
    id3.add(TIT2(encoding=3, text="preserved ID3 title"))
    id3.add(TXXX(encoding=3, desc="UNSYNCEDLYRICS", text=["legacy lyrics"]))
    id3_buffer = io.BytesIO()
    id3.save(id3_buffer)
    language = (0x8000 | (5 << 10) | (14 << 5) | 7).to_bytes(2, "big")
    id32 = atom(b"ID32", b"\x00\x00\x00\x00" + language + id3_buffer.getvalue())

    rebuilt_top_level = []
    for name, payload in split_atoms(path.read_bytes()):
        if name == b"moov":
            rebuilt_moov = []
            for child_name, child_payload in split_atoms(payload):
                if child_name == b"udta":
                    rebuilt_udta = []
                    for meta_name, meta_payload in split_atoms(child_payload):
                        if meta_name == b"meta":
                            meta_children = split_atoms(meta_payload[4:])
                            meta_payload = (
                                meta_payload[:4]
                                + b"".join(
                                    atom(item_name, item_payload)
                                    for item_name, item_payload in meta_children
                                )
                                + id32
                            )
                        rebuilt_udta.append(atom(meta_name, meta_payload))
                    child_payload = b"".join(rebuilt_udta)
                rebuilt_moov.append(atom(child_name, child_payload))
            payload = b"".join(rebuilt_moov)
        rebuilt_top_level.append(atom(name, payload))
    path.write_bytes(b"".join(rebuilt_top_level))

    assert has_id32_unsynced_lyrics(path)
    from novatag.file_types.mp4 import update as mp4_update

    removed_counts = []
    original_remove = mp4_update.remove_id32_unsynced_lyrics

    def track_removal(target):
        count = original_remove(target)
        removed_counts.append(count)
        return count

    monkeypatch.setattr(mp4_update, "remove_id32_unsynced_lyrics", track_removal)
    update_metadata(path, test_song)
    assert removed_counts == [1]
    assert not has_id32_unsynced_lyrics(path)

    from mutagen.mp4 import Atoms

    with path.open("rb") as file:
        atoms = Atoms(file)
        id32_atoms = [
            atom
            for root in atoms.atoms
            for atom in root.findall(b"ID32", recursive=True)
        ]
        assert len(id32_atoms) == 1
        ok, payload = id32_atoms[0].read(file)
    assert ok
    saved_id3 = ID3(fileobj=io.BytesIO(payload[6:]))
    assert not saved_id3.getall("USLT")
    assert not [
        frame
        for frame in saved_id3.getall("TXXX")
        if frame.desc.casefold() in {"lyrics", "unsyncedlyrics"}
    ]
    assert saved_id3.getall("TIT2")[0].text == ["preserved ID3 title"]


def test_atom_inspection_finds_movie_and_track_level_metadata_containers():
    def atom(name: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload) + 8) + name + payload

    movie_ilst = atom(b"ilst", b"movie metadata")
    track_ilst = atom(b"ilst", b"track metadata")
    handler = atom(b"hdlr", bytes(24))
    movie_meta = atom(b"meta", bytes(4) + handler + movie_ilst)
    track_meta = atom(b"meta", bytes(4) + handler + track_ilst)
    movie_udta = atom(b"udta", movie_meta)
    track_udta = atom(b"udta", track_meta)
    track = atom(b"trak", track_udta)
    moov = atom(b"moov", movie_udta + track)

    payload = moov[8:]
    assert [
        item_list for _, _, item_list in _collect_item_list_details(payload, (b"moov",))
    ] == [
        b"movie metadata",
        b"track metadata",
    ]


def test_serialized_reader_reports_conflicting_movie_and_track_titles(tmp_path):
    def atom(name: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload) + 8) + name + payload

    def metadata(title: str, handler_type: bytes) -> bytes:
        text_data = struct.pack(">II", 1, 0) + title.encode("utf-8")
        data_atom = atom(b"data", text_data)
        title_atom = atom(b"\xa9nam", data_atom)
        item_list = atom(b"ilst", title_atom)
        handler_payload = bytes(8) + handler_type + bytes(12)
        handler = atom(b"hdlr", handler_payload)
        return atom(b"meta", bytes(4) + handler + item_list)

    movie_udta = atom(b"udta", metadata("Movie title", b"mdir"))
    track = atom(b"trak", atom(b"udta", metadata("Track title", b"pict")))
    movie = atom(b"moov", movie_udta + track)
    path = tmp_path / "conflicting-metadata.m4a"
    path.write_bytes(movie)

    assert read_item_list_text_values(path)["\xa9nam"] == [
        "Movie title",
        "Track title",
    ]
    assert read_item_list_container_info(path) == [
        {
            "path": "moov/udta/meta/ilst",
            "handler": "mdir",
            "items": ["©nam"],
            "text_values": {"©nam": ["Movie title"]},
        },
        {
            "path": "moov/trak/udta/meta/ilst",
            "handler": "pict",
            "items": ["©nam"],
            "text_values": {"©nam": ["Track title"]},
        },
    ]
