import os
import time

import pytest

from novatag.store import apple_music_cache as cache


def test_catalogue_cache_reuses_successful_response_for_exact_url(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(cache, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(cache, "_maintenance_done", False)
    calls = []
    url = "https://itunes.apple.com/search?term=Example&country=us"

    def fetch():
        calls.append(url)
        return {"resultCount": 1, "results": [{"collectionId": 123}]}

    first = cache.get_json(url, fetch)
    second = cache.get_json(url, fetch)

    assert first == second
    assert len(calls) == 1


def test_catalogue_cache_does_not_reuse_response_for_different_url(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(cache, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(cache, "_maintenance_done", False)
    first_url = "https://itunes.apple.com/search?term=First"
    second_url = "https://itunes.apple.com/search?term=Second"
    first = cache.get_json(first_url, lambda: {"results": ["first"]})
    second = cache.get_json(second_url, lambda: {"results": ["second"]})

    assert first["results"] == ["first"]
    assert second["results"] == ["second"]


def test_catalogue_cache_does_not_save_failed_requests(monkeypatch, tmp_path):
    monkeypatch.setattr(cache, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(cache, "_maintenance_done", False)
    url = "https://itunes.apple.com/lookup?id=123"

    def fail():
        raise OSError("network unavailable")

    with pytest.raises(OSError):
        cache.get_json(url, fail)

    assert not list((tmp_path / "AppleMusicCache").rglob("*.json"))


def test_artwork_cache_reuses_image_bytes_and_content_type(monkeypatch, tmp_path):
    monkeypatch.setattr(cache, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(cache, "_maintenance_done", False)
    identity = "https://is1-ssl.mzstatic.com/image/example.jpg"
    image = b"image-bytes" * 200
    calls = []

    def fetch():
        calls.append(identity)
        return image, "image/jpeg"

    first = cache.get_bytes("static-artwork", identity, fetch)
    second = cache.get_bytes(
        "static-artwork", identity, lambda: pytest.fail("cache should be used")
    )

    assert first == second == (image, "image/jpeg")
    assert len(calls) == 1


def test_motion_artwork_cache_is_keyed_by_storefront_and_album(monkeypatch, tmp_path):
    monkeypatch.setattr(cache, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(cache, "_maintenance_done", False)
    identity = "us:1460813009"
    video = b"validated-mp4" * 200
    cache.save_cached_bytes("motion-artwork", identity, video)

    assert cache.load_cached_bytes("motion-artwork", identity) == video
    assert cache.load_cached_bytes("motion-artwork", "gb:1460813009") is None


def test_cache_entries_expire_after_thirty_days(monkeypatch, tmp_path):
    monkeypatch.setattr(cache, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(cache, "_maintenance_done", False)
    url = "https://itunes.apple.com/lookup?id=123"
    cache.get_json(url, lambda: {"results": []})
    entry = next((tmp_path / "AppleMusicCache").rglob("*.json"))
    old = time.time() - cache.APPLE_MUSIC_CACHE_TTL_SECONDS - 10
    os.utime(entry, (old, old))

    assert cache.prune_apple_music_cache() == 1
    assert not entry.exists()
