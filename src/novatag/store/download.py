import logging
import re
import urllib.error
import urllib.request
from typing import Final

from novatag.errors import novatagError
from novatag.errors import novatagStoreConnectionError
from novatag.mime_type import MimeType
from novatag.mime_type import to_mime_type
from novatag.store.apple_music_cache import get_bytes

# format (as of 2020-05): https://music.apple.com/us/album/album-name/123456789
# old format: http://itunes.apple.com/us/album/album-name/id123456789
REGEX_STORE_URL: Final = re.compile(
    r"https?://[^/]*"
    + r"/(?P<country_code>[a-z]{2})"
    + r"/[^/]+/[^/]+"
    + r"/(id)?(?P<id>\d+)",
    re.IGNORECASE,
)


def generate_lookup_url(source: str) -> str:
    match = REGEX_STORE_URL.match(source)

    if not match:
        raise novatagError(f"Invalid URL format: {source}")

    country_code = match.groupdict()["country_code"]
    album_id = match.groupdict()["id"]
    return f"https://itunes.apple.com/lookup?entity=song&country={country_code}&id={album_id}"


def download_metadata(url: str) -> str:
    def fetch() -> tuple[bytes, str]:
        try:
            with urllib.request.urlopen(url, timeout=20) as response:  # noqa: S310
                return response.read(), str(
                    response.getheader("Content-Type") or "application/json"
                )
        except urllib.error.URLError as error:
            raise novatagStoreConnectionError(str(error)) from error

    content, _ = get_bytes("catalogue-metadata", url, fetch)
    return content.decode("utf-8")


def download_artwork(url: str) -> tuple[bytes, MimeType]:
    def fetch() -> tuple[bytes, str]:
        try:
            with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310
                content_type = str(response.getheader("Content-Type") or "")
                logging.debug("Headers: %s", response.info())
                return response.read(), content_type
        except urllib.error.URLError as error:
            raise novatagStoreConnectionError(str(error)) from error

    content, content_type = get_bytes("static-artwork", url, fetch)
    return content, to_mime_type(content_type)
