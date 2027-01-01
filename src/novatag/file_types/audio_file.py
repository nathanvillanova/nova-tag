from pathlib import Path
from typing import Protocol

from novatag.file_tags import FileTags
from novatag.metadata import Artwork
from novatag.metadata import Song


class AudioFile(Protocol):
    def __init__(self, file: Path) -> None: ...

    def read(self) -> FileTags: ...

    def update(self, song: Song, artwork: Artwork | None = None) -> FileTags: ...
