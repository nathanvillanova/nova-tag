import json
import re
from collections.abc import Iterable
from collections.abc import Mapping
from typing import Any

from .constants import COLLECTION_TYPE_KEY
from .constants import KIND_KEY
from .constants import StoreKey
from .constants import VALID_COLLECTION_TYPE_FOR_ALBUM
from .constants import VALID_KIND_VALUES_FOR_SONG
from novatag.errors import novatagError
from novatag.metadata import Album
from novatag.metadata import Song
from novatag.metadata.genre import genre_values
from novatag.types import DiscNumber
from novatag.types import TrackNumber


def extract_songs(metadata_json: str) -> list[Song]:
    try:
        itunes_data = json.loads(metadata_json)
    except json.JSONDecodeError:
        raise novatagError("Apple Music/iTunes Store metadata results format error")

    if "results" not in itunes_data or not itunes_data["results"]:
        raise novatagError("Apple Music/iTunes Store metadata results empty")

    return _find_songs(itunes_data["results"], _find_album(itunes_data["results"]))


def _find_album(music_data: Iterable[Mapping[str, Any]]) -> Album:
    for item in music_data:
        if (
            COLLECTION_TYPE_KEY in item
            and item[COLLECTION_TYPE_KEY] == VALID_COLLECTION_TYPE_FOR_ALBUM
        ):
            return to_album(item)
    raise novatagError("No album found in metadata")


def _find_songs(music_data: Iterable[Mapping[str, Any]], album: Album) -> list[Song]:
    return [
        to_song(album, item)
        for item in music_data
        if KIND_KEY in item and item[KIND_KEY] == VALID_KIND_VALUES_FOR_SONG
    ]


def to_album(item: Mapping[str, Any]) -> Album:
    return Album(
        album_artist=extract_by_key(StoreKey.ALBUM_ARTIST, item),
        copyright=extract_by_key(StoreKey.COPYRIGHT, item),
        artwork_url=extract_by_key(StoreKey.ARTWORK_URL, item),
        release_date=str(item.get("releaseDate", "") or ""),
    )


def _has_feature_credit(value: str) -> bool:
    """Return whether a title explicitly contains a featured-artist credit."""
    return bool(re.search(r"\b(?:feat(?:uring)?|ft)\.?\s", value, re.IGNORECASE))


def _track_title(item: Mapping[str, Any]) -> str:
    """Prefer the Apple title field that retains an explicit featured credit."""
    track_name = str(item.get("trackName") or "")
    censored_name = str(item.get("trackCensoredName") or "")
    if (
        censored_name
        and _has_feature_credit(censored_name)
        and not _has_feature_credit(track_name)
    ):
        return censored_name
    return track_name or censored_name


def to_song(album: Album, item: Mapping[str, Any]) -> Song:
    try:
        _ = extract_by_key(StoreKey.COLLECTION_ARTIST, item)
    except novatagError:
        is_compilation = False
    else:
        is_compilation = True

    return Song(
        album=album,
        track_number=TrackNumber(extract_by_key(StoreKey.TRACK_NUMBER, item)),
        track_total=extract_by_key(StoreKey.TRACK_TOTAL, item),
        disc_number=DiscNumber(extract_by_key(StoreKey.DISC_NUMBER, item)),
        disc_total=extract_by_key(StoreKey.DISC_TOTAL, item),
        title=_track_title(item) or extract_by_key(StoreKey.TITLE, item),
        artist=extract_by_key(StoreKey.ARTIST, item),
        release_date=extract_by_key(StoreKey.RELEASE_DATE, item),
        genre=extract_by_key(StoreKey.GENRE, item),
        album_name=extract_by_key(StoreKey.ALBUM_NAME, item),
        content_id=extract_by_key(StoreKey.CONTENT_ID, item),
        collection_id=extract_by_key(StoreKey.COLLECTION_ID, item),
        # TODO convert to enum?
        rating=extract_by_key(StoreKey.RATING, item),
        # TODO convert to enum?
        media_kind=extract_by_key(StoreKey.MEDIA_KIND, item),
        compilation=is_compilation,
        genres=genre_values(
            item.get("genreNames") or extract_by_key(StoreKey.GENRE, item)
        ),
        composer_name=str(item.get("composerName", "") or ""),
    )


def extract_by_key(key: StoreKey, item: Mapping[str, Any]) -> Any:
    if not isinstance(key, StoreKey):
        raise novatagError(f"Unknown metadata key: {key}")
    if key not in item:
        raise novatagError(f"Metadata key not found in metadata: {key}")
    return item[key]
