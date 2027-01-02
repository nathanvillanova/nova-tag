from pathlib import Path
from typing import Final

import mutagen.mp4

from .constants import Mp4Mapping
from .read import read_metadata_raw
from novatag.errors import novatagError
from novatag.file_types.mp4.id3_atoms import remove_id32_unsynced_lyrics
from novatag.metadata import Artwork
from novatag.metadata import Song
from novatag.metadata.genre import genre_values
from novatag.mime_type import MimeType
from novatag.store.constants import ITEM_KIND_MAPPING
from novatag.store.constants import RATING_MAPPING
from novatag.store.constants import to_item_kind
from novatag.store.constants import to_rating

ARTWORK_FORMATS: Final = {
    MimeType.JPEG: mutagen.mp4.MP4Cover.FORMAT_JPEG,
    MimeType.PNG: mutagen.mp4.MP4Cover.FORMAT_PNG,
}


def update_metadata(
    file: Path,
    song: Song,
    artwork: Artwork | None = None,
    *,
    remove_unsynced_lyrics: bool = True,
) -> mutagen.mp4.MP4:
    mp4_file = read_metadata_raw(file)

    if mp4_file.tags is None:
        mp4_file.add_tags()

    if is_itunes_bought_file(mp4_file):
        raise novatagError("original iTunes Store file")

    _modify_mp4_file(
        mp4_file,
        song,
        artwork,
        remove_unsynced_lyrics=remove_unsynced_lyrics,
    )
    # TODO error handling
    try:
        mp4_file.save()
        if remove_unsynced_lyrics and file.is_file():
            remove_id32_unsynced_lyrics(file)
    except Exception as e:
        raise novatagError(e)
    else:
        return mp4_file


def _normalise_freeform_name(value: str) -> str:
    """Normalise freeform field labels across case and separator variants."""
    return "".join(character for character in value.casefold() if character.isalnum())


def _clean_values(values: list[str]) -> list[str]:
    """Return unique, non-empty values while preserving source order."""
    return list(dict.fromkeys(value.strip() for value in values if value.strip()))


def _to_mp4_freeform_values(values: list[str]) -> list[mutagen.mp4.MP4FreeForm]:
    """Encode multi-value iTunes freeform tags inside one MP4 atom."""
    return [
        mutagen.mp4.MP4FreeForm(value.encode("utf-8"))
        for value in _clean_values(values)
    ]


def _to_artwork(artwork: Artwork) -> mutagen.mp4.MP4Cover:
    try:
        image_format = ARTWORK_FORMATS[artwork.mimetype]
    except KeyError:
        raise novatagError(f"Unknown artwork mime type: {artwork.mimetype}")
    else:
        return mutagen.mp4.MP4Cover(artwork.content, imageformat=image_format)


def _modify_mp4_file(
    mp4_file: mutagen.mp4.MP4,
    song: Song,
    artwork: Artwork | None = None,
    *,
    remove_unsynced_lyrics: bool = True,
) -> mutagen.mp4.MP4:
    if remove_unsynced_lyrics:
        # The standard iTunes lyrics atom and this legacy freeform field both
        # contain embedded, unsynchronised lyrics. Synced .lrc sidecars are
        # external files and are deliberately untouched.
        for key in list(mp4_file.keys()):
            if key == Mp4Mapping.LYRICS.value:
                del mp4_file[key]
                continue
            if key.casefold().startswith("----:") and _normalise_freeform_name(
                key.rsplit(":", 1)[-1]
            ) in {"lyrics", "unsyncedlyrics"}:
                del mp4_file[key]

    managed_freeform_fields = {
        "artists",
        "albumartists",
        "musicbrainzartistid",
        "musicbrainzalbumartistid",
        "originaldate",
        "originalyear",
    }
    for key in list(mp4_file.keys()):
        if (
            key.casefold().startswith("----:com.apple.itunes:")
            and _normalise_freeform_name(key.rsplit(":", 1)[-1])
            in managed_freeform_fields
        ):
            del mp4_file[key]

    mp4_file[Mp4Mapping.ARTIST.value] = song.artist_values or [song.artist]
    mp4_file[Mp4Mapping.TITLE.value] = song.title
    mp4_file[Mp4Mapping.ALBUM_NAME.value] = song.album_name
    mp4_file[Mp4Mapping.GENRE.value] = _clean_values(
        genre_values(song.genres or song.genre)
    )
    mp4_file[Mp4Mapping.ARTISTS.value] = _to_mp4_freeform_values(song.artists)
    mp4_file[Mp4Mapping.ALBUM_ARTISTS.value] = _to_mp4_freeform_values(
        song.album_artists
    )
    mp4_file[Mp4Mapping.MUSICBRAINZ_ARTIST_ID.value] = _to_mp4_freeform_values(
        song.artist_ids
    )
    mp4_file[Mp4Mapping.MUSICBRAINZ_ALBUM_ARTIST_ID.value] = _to_mp4_freeform_values(
        song.album_artist_ids
    )
    if song.album.original_release_date:
        mp4_file[Mp4Mapping.ORIGINAL_DATE.value] = _to_mp4_freeform_values(
            [song.album.original_release_date]
        )
    if song.album.original_release_year:
        mp4_file[Mp4Mapping.ORIGINAL_YEAR.value] = _to_mp4_freeform_values(
            [song.album.original_release_year]
        )
    mp4_file[Mp4Mapping.RELEASE_DATE.value] = [song.release_year]
    mp4_file[Mp4Mapping.DISC_NUMBER.value] = [(song.disc_number, song.disc_total)]
    mp4_file[Mp4Mapping.TRACK_NUMBER.value] = [(song.track_number, song.track_total)]
    mp4_file[Mp4Mapping.RATING.value] = [RATING_MAPPING[to_rating(song.rating)]]
    mp4_file[Mp4Mapping.MEDIA_TYPE.value] = [
        ITEM_KIND_MAPPING[to_item_kind(song.media_kind)]
    ]
    mp4_file[Mp4Mapping.ALBUM_ARTIST.value] = (
        song.album_artist_values or song.album_artist
    )
    mp4_file[Mp4Mapping.COPYRIGHT.value] = song.copyright
    mp4_file[Mp4Mapping.COMPILATION.value] = song.compilation
    mp4_file[Mp4Mapping.CONTENT_ID.value] = [song.content_id]

    if artwork:
        # Replace the complete cover list with the single Apple Music image.
        mp4_file.pop(Mp4Mapping.ARTWORK.value, None)
        mp4_file[Mp4Mapping.ARTWORK.value] = [_to_artwork(artwork)]

    # command.append(f'--xID "{track[]}"')
    # if track.genre in GENRE_MAP:
    #     command.append(f'--geID "{GENRE_MAP[track.genre]}"')
    # native tag writing for the following isn't supported by AtomicParsley yet
    # command.append(f'--atID "{track.artist_id}"')
    # command.append(f'--plID "{track.collection_Id}"')

    return mp4_file


BLACKLIST: Final[list[str]] = [
    Mp4Mapping.OWNER_NAME,
    Mp4Mapping.USER_MAIL,
]


def is_itunes_bought_file(mp4_file: mutagen.mp4.MP4) -> bool:
    if not mp4_file.tags:
        return False

    return any(item in mp4_file.tags for item in BLACKLIST)
