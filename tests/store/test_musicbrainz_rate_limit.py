"""Regression tests for polite and resilient MusicBrainz API requests."""

from datetime import UTC, datetime
from email.message import Message
import json
from unittest.mock import MagicMock, patch
import urllib.error

import pytest

from novatag.store import musicbrainz


RELEASE_ID = "12345678-1234-5678-1234-567812345678"


def _http_error(code: int, headers: Message | None = None) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://musicbrainz.org", code, "temporary failure", headers or Message(), None
    )


def test_retry_after_seconds_is_respected_and_request_lock_covers_network_call(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(musicbrainz, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(musicbrainz, "_cache_maintenance_done", False)
    monkeypatch.setattr(musicbrainz, "_last_request_at", 0.0)
    headers = Message()
    headers["Retry-After"] = "8"
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = json.dumps({"id": RELEASE_ID}).encode()
    calls = 0

    def request(*args, **kwargs):
        nonlocal calls
        calls += 1
        assert musicbrainz._request_lock.locked()
        if calls == 1:
            raise _http_error(503, headers)
        return response

    with (
        patch("novatag.store.musicbrainz.urllib.request.urlopen", side_effect=request),
        patch("novatag.store.musicbrainz.time.sleep") as sleep,
    ):
        result = musicbrainz.download_release(RELEASE_ID)

    assert result == {"id": RELEASE_ID}
    assert calls == 2
    assert 8.0 in [call.args[0] for call in sleep.call_args_list]
    assert not musicbrainz._request_lock.locked()


def test_retry_after_http_date_is_converted_to_a_nonnegative_delay(monkeypatch):
    from email.utils import format_datetime

    retry_at = datetime.fromtimestamp(1_900_000_000, tz=UTC)
    headers = Message()
    headers["Retry-After"] = format_datetime(retry_at, usegmt=True)
    error = _http_error(503, headers)
    monkeypatch.setattr(musicbrainz.time, "time", lambda: 1_899_999_990)

    assert musicbrainz._retry_after_seconds(error) == 10.0


def test_invalid_retry_after_falls_back_to_exponential_backoff():
    headers = Message()
    headers["Retry-After"] = "not-a-date"
    assert musicbrainz._retry_after_seconds(_http_error(503, headers)) is None


def test_every_failed_attempt_updates_shared_request_timestamp(monkeypatch, tmp_path):
    monkeypatch.setattr(musicbrainz, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(musicbrainz, "_cache_maintenance_done", False)
    monkeypatch.setattr(musicbrainz, "_last_request_at", 0.0)
    tick = 100.0

    def monotonic():
        nonlocal tick
        tick += 1.0
        return tick

    monkeypatch.setattr(musicbrainz.time, "monotonic", monotonic)
    error = _http_error(503)

    with (
        patch(
            "novatag.store.musicbrainz.urllib.request.urlopen",
            side_effect=[error, error, error],
        ),
        patch("novatag.store.musicbrainz.time.sleep"),
    ):
        with pytest.raises(musicbrainz.novatagMusicBrainzConnectionError):
            musicbrainz.download_release(RELEASE_ID)

    assert musicbrainz._last_request_at == 106.0
    assert not musicbrainz._request_lock.locked()
