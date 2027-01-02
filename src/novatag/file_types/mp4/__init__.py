from pathlib import Path
from typing import override

from .read import read_metadata_raw
from .to_file_tags import to_file_tags
from .update import update_metadata
from novatag.file_tags import FileTags
from novatag.file_types.audio_file import AudioFile
from novatag.metadata import Artwork
from novatag.metadata import Song


class Mp4File(AudioFile):
    def __init__(self, file: Path) -> None:
        self.file: Path = file

    @override
    def read(self) -> FileTags:
        return to_file_tags(read_metadata_raw(self.file))

    @override
    def update(self, song: Song, artwork: Artwork | None = None) -> FileTags:
        return to_file_tags(update_metadata(self.file, song, artwork))
