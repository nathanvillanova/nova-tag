import pytest

from novatag.commands.tag import command
from novatag.errors import novatagStoreConnectionError
from novatag.metadata import Album
from novatag.metadata import Song
from novatag.types import DiscNumber
from novatag.types import TrackNumber


def _song(artwork_url: str) -> Song:
    return Song(
        album=Album(
            album_artist="Example Artist",
            copyright="",
            artwork_url=artwork_url,
        ),
        track_number=TrackNumber(1),
        track_total=1,
        disc_number=DiscNumber(1),
        disc_total=1,
        title="Example Track",
        artist="Example Artist",
        release_date="2020-01-01",
        genre="Electronic",
        album_name="Example Album",
        content_id=1,
        collection_id=1,
        rating="notExplicit",
        media_kind="song",
        compilation=False,
    )


def test_to_artwork_tries_high_resolution_first(monkeypatch):
    song = _song("https://is1-ssl.mzstatic.com/image/thumb/Music/100x100bb.jpg")
    downloaded_urls = []

    def fake_download(url):
        downloaded_urls.append(url)
        return b"square catalogue artwork", "image/jpeg"

    monkeypatch.setattr(command, "download_artwork", fake_download)

    artwork = command.to_artwork([song], 10000)

    assert artwork is not None
    assert artwork.content == b"square catalogue artwork"
    assert downloaded_urls == [
        "https://is1-ssl.mzstatic.com/image/thumb/Music/10000x10000bb.jpg"
    ]


def test_to_artwork_falls_back_until_a_request_succeeds(monkeypatch):
    song = _song("https://is1-ssl.mzstatic.com/image/thumb/Music/100x100bb.jpg")
    attempted_sizes = []

    def fake_download(url):
        attempted_sizes.append(url)
        if "10000x10000" in url or "4000x4000" in url:
            raise novatagStoreConnectionError("HTTP Error 400: Bad Request")
        return b"largest available fallback", "image/jpeg"

    monkeypatch.setattr(command, "download_artwork", fake_download)

    artwork = command.to_artwork([song], 10000)

    assert artwork is not None
    assert artwork.content == b"largest available fallback"
    assert attempted_sizes == [
        "https://is1-ssl.mzstatic.com/image/thumb/Music/10000x10000bb.jpg",
        "https://is1-ssl.mzstatic.com/image/thumb/Music/4000x4000bb.jpg",
        "https://is1-ssl.mzstatic.com/image/thumb/Music/3000x3000bb.jpg",
    ]


def test_to_artwork_returns_none_when_catalogue_artwork_is_missing(monkeypatch):
    song = _song("")

    def unexpected_download(_url):
        raise AssertionError("No artwork URL should be downloaded")

    monkeypatch.setattr(command, "download_artwork", unexpected_download)

    assert command.to_artwork([song], 10000) is None


def test_to_artwork_raises_when_every_size_fails(monkeypatch):
    song = _song("https://is1-ssl.mzstatic.com/image/thumb/Music/100x100bb.jpg")

    def failed_download(_url):
        raise novatagStoreConnectionError("unavailable")

    monkeypatch.setattr(command, "download_artwork", failed_download)

    with pytest.raises(novatagStoreConnectionError):
        command.to_artwork([song], 10000)
