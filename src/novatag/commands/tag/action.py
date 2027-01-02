from pathlib import Path
from typing import override

from novatag.action import Action
from novatag.errors import novatagError
from novatag.file_handling import backup_file
from novatag.file_handling import extract_disc_and_track_number
from novatag.file_handling import REGEX_DISC_TRACK_NUMBER_IN_SONG_NAME
from novatag.file_tags import FileTags
from novatag.file_types import AudioFileFactory
from novatag.metadata import Artwork
from novatag.metadata import Song
from novatag.string_utils import clean
from novatag.string_utils import compare_normalized_caseless
from novatag.types import DiscNumber
from novatag.types import TrackNumber


class TagAction(Action):
    def __init__(
        self,
        file: Path,
        song: Song | None,
        should_backup: bool,
        artwork: Artwork | None,
        disc_number: DiscNumber | None = None,
        track_number: TrackNumber | None = None,
    ) -> None:
        super().__init__(file)

        filename_disc, filename_track = extract_disc_and_track_number(self.file)
        self.disc: DiscNumber | None = (
            disc_number if disc_number is not None else filename_disc
        )
        self.track: TrackNumber | None = (
            track_number if track_number is not None else filename_track
        )
        self.song: Song | None = song
        self.should_backup: bool = should_backup
        self.artwork: Artwork | None = artwork

    @property
    def file_matched(self) -> bool:
        return bool(self.disc) and bool(self.track)

    @property
    @override
    def needs_confirmation(self) -> bool:
        return self.actionable

    @property
    @override
    def actionable(self) -> bool:
        return self.file_matched and self.metadata_matched

    @property
    def metadata_matched(self) -> bool:
        return self.song is not None

    @property
    def is_filename_identical_to_song(self) -> bool:
        if not self.actionable:
            return False

        filename_without_track_number = REGEX_DISC_TRACK_NUMBER_IN_SONG_NAME.sub(
            "", str(self.file.with_suffix("").name)
        )

        return (
            self.song.track_number == self.track  # type: ignore[ty:unresolved-attribute]
            and self.song.disc_number == self.disc  # type: ignore[ty:unresolved-attribute]
            and compare_normalized_caseless(
                clean(filename_without_track_number),
                clean(self.song.title),  # type: ignore[ty:unresolved-attribute]
            )
        )

    @override
    def apply(self) -> None:
        if not self.actionable:
            return

        try:
            if self.should_backup:
                self.backup_song()

            result: FileTags = AudioFileFactory.load(self.file).update(
                self.song,  # type: ignore[ty:invalid-argument-type]
                self.artwork,
            )
        except novatagError as e:
            self.mark_as_fail(e)
        else:
            self.mark_as_success(result)

    def backup_song(self) -> None:
        backup_file(self.file)
