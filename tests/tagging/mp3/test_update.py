import json

import subprocess

import pytest
import mutagen.id3
import mutagen.mp3

from novatag.commands.review import _verify_mp4_metadata
from novatag.commands.tag.action import TagAction
from novatag.file_types.mp3.update import _modify_mp3_file
from novatag.file_types.mp3.update import update_metadata
from novatag.metadata import Song
from novatag.store.dependencies import resolve_executable


def test_mp3_unsynchronised_lyrics_are_removed_but_synced_lyrics_are_kept():
    tags = mutagen.id3.ID3()
    tags.add(
        mutagen.id3.USLT(
            encoding=3,
            lang="eng",
            desc="",
            text="unsynchronised lyric text",
        )
    )
    tags.add(
        mutagen.id3.SYLT(
            encoding=3,
            lang="eng",
            format=2,
            type=1,
            desc="",
            text=[("synchronised lyric", 1000)],
        )
    )
    tags.add(
        mutagen.id3.TXXX(
            encoding=3,
            desc="UNSYNCEDLYRICS",
            text=["legacy unsynchronised lyric text"],
        )
    )

    from novatag.file_types.mp3.update import _remove_unsynced_lyrics

    _remove_unsynced_lyrics(tags)

    assert not tags.getall("USLT")
    assert not [
        frame
        for frame in tags.getall("TXXX")
        if frame.desc.casefold() == "unsyncedlyrics"
    ]
    assert tags.getall("SYLT")


@pytest.mark.integration
def test_real_mp3_update_removes_embedded_unsynchronised_lyrics(
    tmp_path, test_song: Song
):
    ffmpeg = resolve_executable("ffmpeg")
    ffprobe = resolve_executable("ffprobe")
    assert ffmpeg is not None and ffprobe is not None, (
        "Install FFmpeg and FFprobe with `novatag dependencies install ffmpeg` before running tests."
    )

    path = tmp_path / "track.mp3"
    subprocess.run(  # noqa: S603 - Executable resolved with Nova Tag dependency discovery; arguments are fixed.
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:a",
            "libmp3lame",
            "-y",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    audio = mutagen.mp3.MP3(path)
    assert audio.tags is not None
    audio.tags.add(
        mutagen.id3.USLT(
            encoding=3,
            lang="eng",
            desc="",
            text="unsynchronised lyric text",
        )
    )
    audio.tags.add(
        mutagen.id3.SYLT(
            encoding=3,
            lang="eng",
            format=2,
            type=1,
            desc="",
            text=[("synchronised lyric", 1000)],
        )
    )
    audio.tags.add(
        mutagen.id3.TXXX(
            encoding=3,
            desc="LYRICS",
            text=["legacy unsynchronised lyric text"],
        )
    )
    audio.tags.add(
        mutagen.id3.TXXX(encoding=3, desc="OriginalDate", text=["2019-05-31"])
    )
    audio.tags.add(mutagen.id3.TXXX(encoding=3, desc="OriginalYear", text=["2019"]))
    audio.tags.add(mutagen.id3.TXXX(encoding=3, desc="Artists", text=["Old Artist"]))
    audio.tags.add(
        mutagen.id3.TXXX(encoding=3, desc="Albumartists", text=["Old Album Artist"])
    )
    audio.save()

    test_song.album.original_release_date = "2019-05-31"
    test_song.album.original_release_year = "2019"
    test_song.artist = "Example Artist"
    test_song.artists = ["Example Artist", "Guest Artist"]
    test_song.album.album_artist = "Example Album Artist"
    test_song.album.album_artists = ["Example Album Artist"]
    test_song.genres = ["Drum And Bass", "Electronic"]
    test_song.artist_values = ["Example Artist", "Guest Artist"]
    update_metadata(path, test_song)

    saved = mutagen.mp3.MP3(path)
    assert saved.tags is not None
    assert not saved.tags.getall("USLT")
    assert not [
        frame
        for frame in saved.tags.getall("TXXX")
        if frame.desc.casefold() in {"lyrics", "unsyncedlyrics"}
    ]
    assert saved.tags.getall("SYLT")
    assert saved.tags["TPE1"].text == ["Example Artist", "Guest Artist"]
    assert saved.tags["TXXX:ORIGINALDATE"].text == ["2019-05-31"]
    assert saved.tags["TXXX:ORIGINALYEAR"].text == ["2019"]
    assert str(saved.tags["TDRC"].text[0]) == "2019"

    action = TagAction(
        file=path,
        song=test_song,
        should_backup=False,
        artwork=None,
    )
    verified = _verify_mp4_metadata(action)
    assert verified["title"] == [test_song.title]
    assert verified["artist"] == ["Example Artist", "Guest Artist"]
    assert verified["year"] == ["2019"]
    assert verified["genre"] == ["Drum And Bass", "Electronic"]

    probe = subprocess.run(  # noqa: S603 - Executable resolved with shutil.which; arguments are fixed.
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format_tags=title,date",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    external_tags = json.loads(probe.stdout)["format"]["tags"]
    assert external_tags["title"] == test_song.title
    assert external_tags["date"] == "2019"



def test_mp3_artwork_replaces_every_existing_picture(test_song: Song):
    from novatag.metadata import Artwork
    from novatag.mime_type import MimeType

    tags = mutagen.id3.ID3()
    tags.add(
        mutagen.id3.APIC(
            encoding=3,
            mime="image/jpeg",
            type=mutagen.id3.PictureType.COVER_BACK,
            desc="back cover",
            data=b"old-back-cover",
        )
    )
    tags.add(
        mutagen.id3.APIC(
            encoding=3,
            mime="image/png",
            type=mutagen.id3.PictureType.OTHER,
            desc="additional image",
            data=b"old-extra-image",
        )
    )
    artwork = Artwork(b"apple-cover", MimeType.JPEG)

    _modify_mp3_file(mutagen.mp3.MP3(), test_song, artwork) if False else None
    from mutagen.mp3 import MP3

    audio = MP3()
    audio.tags = tags
    _modify_mp3_file(audio, test_song, artwork)

    covers = audio.tags.getall("APIC")
    assert len(covers) == 1
    assert covers[0].type == mutagen.id3.PictureType.COVER_FRONT
    assert covers[0].data == artwork.content
