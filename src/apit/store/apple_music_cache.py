"""Persistent, verified Apple Music response and artwork cache."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import tempfile
import time
from collections.abc import Callable, Mapping
from typing import Any
from typing import Any

from apit.store.dependencies import app_data_directory

APPLE_MUSIC_CACHE_TTL_SECONDS = 30 * 24 * 60 * 60
_maintenance_done = False


def _cache_root() -> Path:
    return app_data_directory() / "AppleMusicCache"


def _key(namespace: str, identity: str) -> str:
    return hashlib.sha256(f"{namespace}\\0{identity}".encode()).hexdigest()


def _paths(namespace: str, identity: str, suffix: str) -> tuple[Path, Path]:
    root = _cache_root() / namespace
    stem = _key(namespace, identity)
    return root / f"{stem}.{suffix}", root / f"{stem}.json"


def prune_apple_music_cache(*, now: float | None = None) -> int:
    """Remove expired cache entries and return the number of files removed."""
    root = _cache_root()
    if not root.is_dir():
        return 0
    current = time.time() if now is None else now
    removed = 0
    try:
        entries = tuple(root.rglob("*"))
    except OSError as error:
        logging.warning("Could not inspect Apple Music cache: %s", error)
        return 0
    for entry in entries:
        if not entry.is_file() or entry.suffix.casefold() not in {".json", ".bin"}:
            continue
        try:
            if current - entry.stat().st_mtime > APPLE_MUSIC_CACHE_TTL_SECONDS:
                entry.unlink()
                removed += 1
        except OSError as error:
            logging.warning(
                "Could not clean Apple Music cache entry %s: %s",
                entry.name,
                error,
            )
    return removed


def _maintain() -> None:
    global _maintenance_done
    if not _maintenance_done:
        removed = prune_apple_music_cache()
        _maintenance_done = True
        if removed:
            logging.info("Removed %d expired Apple Music cache file(s).", removed)


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.stem}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def get_json(url: str, fetch: Callable[[], Mapping[str, Any]]) -> Mapping[str, Any]:
    """Return a URL-matched successful JSON response, fetching on cache miss."""
    _maintain()
    cache_path, _ = _paths("catalogue", url, "json")
    try:
        if time.time() - cache_path.stat().st_mtime <= APPLE_MUSIC_CACHE_TTL_SECONDS:
            envelope = json.loads(cache_path.read_text(encoding="utf-8"))
            if (
                isinstance(envelope, Mapping)
                and envelope.get("url") == url
                and isinstance(envelope.get("payload"), Mapping)
            ):
                logging.debug("Using cached Apple Music catalogue response.")
                return envelope["payload"]
    except (OSError, json.JSONDecodeError):
        pass
    payload = fetch()
    if not isinstance(payload, Mapping):
        raise TypeError("Apple Music returned an invalid catalogue response.")
    envelope = json.dumps(
        {"url": url, "payload": payload}, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    try:
        _atomic_write(cache_path, envelope)
    except OSError as error:
        logging.warning("Could not save Apple Music catalogue cache: %s", error)
    return payload


def get_bytes(
    namespace: str, identity: str, fetch: Callable[[], tuple[bytes, str]]
) -> tuple[bytes, str]:
    """Return cached binary artwork only when its resource identity matches."""
    _maintain()
    content_path, metadata_path = _paths(namespace, identity, "bin")
    try:
        if time.time() - metadata_path.stat().st_mtime <= APPLE_MUSIC_CACHE_TTL_SECONDS:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            if (
                isinstance(metadata, Mapping)
                and metadata.get("identity") == identity
                and metadata.get("namespace") == namespace
                and content_path.is_file()
                and content_path.stat().st_size > 0
            ):
                logging.info("Using cached Apple Music %s resource.", namespace)
                content_type = str(metadata.get("content_type") or "")
                return content_path.read_bytes(), content_type
    except (OSError, json.JSONDecodeError):
        pass
    content, content_type = fetch()
    if not isinstance(content, bytes) or not content:
        raise ValueError("Apple Music returned empty resource data.")
    try:
        _atomic_write(content_path, content)
        metadata = json.dumps(
            {
                "namespace": namespace,
                "identity": identity,
                "content_type": content_type,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        _atomic_write(metadata_path, metadata)
    except OSError as error:
        logging.warning("Could not save Apple Music resource cache: %s", error)
    return content, content_type


def load_cached_bytes(namespace: str, identity: str) -> bytes | None:
    """Load a fresh validated binary cache entry without a network request."""
    _maintain()
    content_path, metadata_path = _paths(namespace, identity, "bin")
    try:
        if time.time() - metadata_path.stat().st_mtime > APPLE_MUSIC_CACHE_TTL_SECONDS:
            return None
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if (
            not isinstance(metadata, Mapping)
            or metadata.get("namespace") != namespace
            or metadata.get("identity") != identity
            or not content_path.is_file()
            or content_path.stat().st_size < 1024
        ):
            return None
        return content_path.read_bytes()
    except (OSError, json.JSONDecodeError):
        return None


def save_cached_bytes(namespace: str, identity: str, content: bytes) -> None:
    """Atomically store a validated binary resource under its stable identity."""
    if not isinstance(content, bytes) or len(content) < 1024:
        raise ValueError(
            "Refusing to cache an empty or undersized Apple Music resource."
        )
    _maintain()
    content_path, metadata_path = _paths(namespace, identity, "bin")
    _atomic_write(content_path, content)
    metadata = json.dumps(
        {"namespace": namespace, "identity": identity, "content_type": "video/mp4"},
        ensure_ascii=False,
    ).encode("utf-8")
    _atomic_write(metadata_path, metadata)
