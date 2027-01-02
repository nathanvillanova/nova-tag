from pathlib import Path

from novatag.errors import novatagUnsupportedTypeError
from novatag.file_types.audio_file import AudioFile
from novatag.package_utils import load_entry_point_modules

__all__ = ["AudioFileFactory"]


file_types: dict[str, AudioFile] = load_entry_point_modules(group="novatag.file_types")


class AudioFileFactory:
    @classmethod
    def load(cls, file: Path) -> AudioFile:
        extension = file.suffix[1:]
        try:
            return file_types[extension](file)  # type: ignore[ty:call-non-callable]
        except KeyError as e:
            raise novatagUnsupportedTypeError(extension) from e

    @classmethod
    def get_supported_extensions(cls) -> list[str]:
        return list(file_types.keys())
