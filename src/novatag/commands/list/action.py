from typing import override

from novatag.action import Action
from novatag.errors import novatagError
from novatag.file_tags import FileTags
from novatag.file_types import AudioFileFactory


class ReadAction(Action):
    @property
    @override
    def needs_confirmation(self) -> bool:  # TODO delete? not used anyway
        return False

    @property
    @override
    def actionable(self) -> bool:
        return True

    @override
    def apply(self) -> None:
        try:
            result: FileTags = AudioFileFactory.load(self.file).read()
        except novatagError as e:
            self.mark_as_fail(e)
        else:
            self.mark_as_success(result)
