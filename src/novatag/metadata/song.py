from dataclasses import dataclass, field

from novatag.metadata import Album
from novatag.types import DiscNumber
from novatag.types import TrackNumber
from novatag.utils import generate_padded_track_number
from novatag.metadata.genre import genre_values


@dataclass
class Song:
    album: Album
    track_number: TrackNumber
    track_total: int
    disc_number: DiscNumber
    disc_total: int
    title: str
    artist: str
    release_date: str
    genre: str
    album_name: str
    content_id: int
    collection_id: int
    rating: str
    media_kind: str
    compilation: bool
    artists: list[str] = field(default_factory=list)
    genres: list[str] = field(default_factory=list)
    artist_ids: list[str] = field(default_factory=list)
    composer_name: str = ""
    artist_values: list[str] = field(default_factory=list)
    catalogue_artist: str = ""
    catalogue_artists: list[str] = field(default_factory=list)
    catalogue_artist_ids: list[str] = field(default_factory=list)
    catalogue_album_artist: str = ""
    catalogue_album_artists: list[str] = field(default_factory=list)
    catalogue_album_artist_ids: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        # Never infer individual artists by splitting a display credit.
        if not self.artists and self.artist:
            self.artists = [self.artist]
        if not self.genres and self.genre:
            self.genres = genre_values(self.genre)

    def __str__(self) -> str:
        return f"<{self.__class__.__name__} '{self.track_number_padded} {self.title}'>"

    def __repr__(self) -> str:
        return str(self)

    @property
    def release_year(self) -> str:
        """Return the four-digit release year used by the standard MP4 YEAR atom."""
        source_date = (
            self.album.original_release_date
            or self.album.original_release_year
            or self.album.release_date
            or self.release_date
        )
        year = source_date[:4]
        if len(year) != 4 or not year.isdigit():
            raise ValueError(
                f"Invalid original/selected release date or year: {source_date!r}"
            )
        return year

    @property
    def copyright(self) -> str:
        return self.album.copyright

    @property
    def album_artist(self) -> str:
        return getattr(self.album, "album_artist", "")

    @property
    def album_artists(self) -> list[str]:
        return self.album.album_artists

    @property
    def album_artist_values(self) -> list[str]:
        return getattr(self.album, "album_artist_values", [])

    @property
    def album_artist_ids(self) -> list[str]:
        return self.album.album_artist_ids

    @property
    def artwork_url(self) -> str:
        return self.album.artwork_url

    @property
    def track_number_padded(self) -> str:
        return generate_padded_track_number(
            track_number=self.track_number,
            track_total=self.track_total,
            disc_number=self.disc_number,
            disc_total=self.disc_total,
        )
