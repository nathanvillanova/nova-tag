from enum import Enum

from novatag.errors import novatagError


class MimeType(Enum):
    JPEG = "image/jpeg"
    PNG = "image/png"


def to_mime_type(content_type: str) -> MimeType:
    try:
        return MimeType(content_type)
    except ValueError:
        raise novatagError(f"Unknown content type: {content_type}")
