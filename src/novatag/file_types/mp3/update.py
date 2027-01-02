from datetime import datetime
from pathlib import Path

import mutagen.id3
import mutagen.mp3

from .constants import Mp3Mapping
from .read import read_metadata_raw
from novatag.errors import novatagError
from novatag.metadata import Artwork
from novatag.metadata import Song
from novatag.tag_id import TagId


def update_metadata(
    file: Path,
    song: Song,
    artwork: Artwork | None = None,
    *,
    remove_unsynced_lyrics: bool = True,
) -> mutagen.mp3.MP3:
    mp3_file = read_metadata_raw(file)

    if mp3_file.tags is None:
        mp3_file.add_tags()

    _modify_mp3_file(
        mp3_file,
        song,
        artwork,
        remove_unsynced_lyrics=remove_unsynced_lyrics,
    )
    # TODO error handling
    try:
        mp3_file.save()
    except Exception as e:
        raise novatagError(e)
    else:
        if remove_unsynced_lyrics:
            _verify_unsynced_lyrics_removed(file)
        if song.album.original_release_date or song.album.original_release_year:
            _verify_original_release_tags(file, song)
        return mp3_file


def _update_txxx_values_casefold(tags, description: str, values: list[str]) -> None:
    for frame in list(tags.getall("TXXX")):
        if frame.desc.casefold() == description.casefold():
            tags.delall(frame.HashKey)
    clean_values = list(
        dict.fromkeys(value.strip() for value in values if value.strip())
    )
    if clean_values:
        tags.add(mutagen.id3.TXXX(encoding=3, desc=description, text=clean_values))


def _verify_original_release_tags(file: Path, song: Song) -> None:
    tags = mutagen.mp3.MP3(file).tags
    if tags is None:
        raise novatagError("Original release date/year tags are missing after saving.")
    expected_values = {
        "ORIGINALDATE": song.album.original_release_date,
        "ORIGINALYEAR": song.album.original_release_year,
    }
    for description, expected in expected_values.items():
        if not expected:
            continue
        actual = [
            str(value)
            for frame in tags.getall("TXXX")
            if frame.desc.casefold() == description.casefold()
            for value in frame.text
        ]
        if actual != [expected]:
            raise novatagError(
                f"{description} was not preserved: expected {[expected]!r}, "
                f"read back {actual!r}."
            )


def _remove_unsynced_lyrics(tags) -> None:
    """Remove ID3 unsynchronised lyrics while retaining synchronized SYLT frames."""
    tags.delall("USLT")
    for frame in list(tags.getall("TXXX")):
        if frame.desc.casefold() in {"lyrics", "unsyncedlyrics"}:
            tags.delall(frame.HashKey)


def _verify_unsynced_lyrics_removed(file: Path) -> None:
    """Reopen the MP3 and fail if any embedded unsynchronised lyrics remain."""
    saved = mutagen.mp3.MP3(file)
    tags = saved.tags
    if tags is None:
        return
    if tags.getall("USLT"):
        raise novatagError("Embedded unsynchronised ID3 lyrics remain after saving.")
    remaining = [
        frame.desc
        for frame in tags.getall("TXXX")
        if frame.desc.casefold() in {"lyrics", "unsyncedlyrics"}
    ]
    if remaining:
        raise novatagError(
            f"Embedded unsynchronised ID3 lyrics remain after saving: {remaining!r}"
        )


def _to_artwork(artwork: Artwork) -> mutagen.id3.APIC:
    return mutagen.id3.APIC(
        mime=artwork.mimetype.value,
        type=mutagen.id3.PictureType.COVER_FRONT,
        data=artwork.content,
    )


def _modify_mp3_file(
    mp3_file: mutagen.mp3.MP3,
    song: Song,
    artwork: Artwork | None = None,
    *,
    remove_unsynced_lyrics: bool = True,
) -> mutagen.mp3.MP3:
    if remove_unsynced_lyrics:
        _remove_unsynced_lyrics(mp3_file.tags)
    _update_specific_tag(
        mp3_file.tags, Mp3Mapping.ARTIST, song.artist_values or song.artist
    )
    _update_specific_tag(mp3_file.tags, Mp3Mapping.TITLE, song.title)
    _update_specific_tag(mp3_file.tags, Mp3Mapping.ALBUM_NAME, song.album_name)
    _update_multi_value_tag(mp3_file.tags, "ARTISTS", song.artists)
    _update_multi_value_tag(mp3_file.tags, "ALBUMARTISTS", song.album_artists)
    _update_multi_value_tag(mp3_file.tags, "MusicBrainz Artist Id", song.artist_ids)
    _update_multi_value_tag(
        mp3_file.tags, "MusicBrainz Album Artist Id", song.album_artist_ids
    )
    if song.album.original_release_date:
        _update_txxx_values_casefold(
            mp3_file.tags, "ORIGINALDATE", [song.album.original_release_date]
        )
    if song.album.original_release_year:
        _update_txxx_values_casefold(
            mp3_file.tags, "ORIGINALYEAR", [song.album.original_release_year]
        )
    _update_specific_tag(mp3_file.tags, Mp3Mapping.GENRE, song.genres)
    _update_specific_tag(mp3_file.tags, Mp3Mapping.RELEASE_DATE, song.release_year)
    _update_specific_tag(
        mp3_file.tags, Mp3Mapping.DISC_NUMBER, f"{song.disc_number}/{song.disc_total}"
    )
    _update_specific_tag(
        mp3_file.tags,
        Mp3Mapping.TRACK_NUMBER,
        f"{song.track_number}/{song.track_total}",
    )
    _update_specific_tag(
        mp3_file.tags,
        Mp3Mapping.ALBUM_ARTIST,
        song.album_artist_values or song.album_artist,
    )
    _update_specific_tag(mp3_file.tags, Mp3Mapping.COPYRIGHT, song.copyright)
    if song.compilation:
        _update_specific_tag(
            mp3_file.tags, Mp3Mapping.COMPILATION, str(int(song.compilation))
        )
    else:
        _unset_tag(mp3_file.tags, Mp3Mapping.COMPILATION)

    if artwork:
        _update_artwork_tag(mp3_file.tags, Mp3Mapping.ARTWORK, artwork)

    return mp3_file


def extract_year(date: str) -> str:
    return str(datetime.strptime(date, "%Y-%m-%dT%H:%M:%SZ").year)


def _update_specific_tag(tags, tag_id: TagId, value):
    try:
        tag = tags[tag_id]
    except KeyError:
        tags.add(mutagen.id3.Frames[tag_id](encoding=3, text=value))
    else:
        tag.encoding = 3
        tag.text = value


def _update_multi_value_tag(tags, description: str | TagId, values: list[str]) -> None:
    """Write one ID3 TXXX frame containing multiple values."""
    for frame in list(tags.getall("TXXX")):
        if frame.desc.casefold() == str(description).casefold():
            tags.delall(frame.HashKey)
    clean_values = list(
        dict.fromkeys(value.strip() for value in values if value.strip())
    )
    if clean_values:
        tags.add(mutagen.id3.TXXX(encoding=3, desc=str(description), text=clean_values))


def _update_artwork_tag(tags, tag_id: TagId, artwork: Artwork):
    # Remove every APIC frame, including back covers and frames with descriptions.
    tags.delall("APIC")
    tags.add(_to_artwork(artwork))


def _unset_tag(tags, tag_id: TagId):
    tags.delall(tag_id)
