from dataclasses import dataclass, field


@dataclass
class Album:
    album_artist: str
    copyright: str
    artwork_url: str
    album_artists: list[str] = field(default_factory=list)
    album_artist_ids: list[str] = field(default_factory=list)
    album_artist_values: list[str] = field(default_factory=list)
    release_date: str = ""
    original_release_date: str = ""
    original_release_year: str = ""
    content_rating: str = ""

    def __post_init__(self) -> None:
        # Legacy iTunes lookup data has only a combined display credit.
        # Keep it intact as one value until a structured source supplies identities.
        if not self.album_artists and self.album_artist:
            self.album_artists = [self.album_artist]
