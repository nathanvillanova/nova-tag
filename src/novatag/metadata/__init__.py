from collections.abc import Iterable

from .album import Album  # noqa: F401
from .artwork import Artwork  # noqa: F401
from .song import Song
from novatag.types import DiscNumber
from novatag.types import TrackNumber


def find_song(
    songs: Iterable[Song], disc: DiscNumber | None, track: TrackNumber | None
) -> Song | None:
    for song in songs:
        if song.disc_number == disc and song.track_number == track:
            return song
    return None  # TODO raise?
