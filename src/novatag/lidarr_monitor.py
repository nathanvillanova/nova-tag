"""Direct Lidarr history monitoring and imported-album discovery.

The monitor is deliberately independent of the GUI so API polling, recovery and
event deduplication can be tested without a running desktop session.
"""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, UTC
import json
import os
from pathlib import Path
import threading
from urllib.parse import urlencode

from novatag.lidarr_connection import LidarrConnection, _api_request


IMPORT_EVENT_TYPES = frozenset(
    {
        "trackfileimported",
        "downloadfolderimported",
        "downloadimported",
    }
)
AUDIO_EXTENSIONS = frozenset({".mp3", ".m4a", ".flac"})
OVERLAP_SECONDS = 120
MAX_REMEMBERED_EVENT_IDS = 5000


@dataclass(frozen=True)
class LidarrAlbumImport:
    """One album discovered from one or more successful Lidarr import events."""

    album_id: int
    track_paths: tuple[Path, ...]
    event_ids: tuple[int, ...]
    latest_event_date: str
    first_event_date: str = ""


def order_imports_fifo(
    imports: tuple[LidarrAlbumImport, ...] | list[LidarrAlbumImport],
) -> tuple[LidarrAlbumImport, ...]:
    """Order album jobs by their first observed successful track-import timestamp."""

    def key(item: LidarrAlbumImport):
        event_date = _parse_datetime(item.first_event_date or item.latest_event_date)
        return (event_date or datetime.max.replace(tzinfo=UTC), item.album_id)

    return tuple(sorted(imports, key=key))


def should_auto_process_lidarr_import(
    *, launched_by_lidarr: bool, initial_history_poll: bool
) -> bool:
    """Auto-approve only imports discovered during a Lidarr-triggered app launch."""
    return bool(launched_by_lidarr and initial_history_poll)


def order_approved_imports_fifo(
    pending: dict[str, LidarrAlbumImport], approved_folder_keys: set[str]
) -> tuple[LidarrAlbumImport, ...]:
    """Return only explicitly approved pending jobs, preserving FIFO order."""
    return order_imports_fifo(
        tuple(
            item
            for folder_key, item in pending.items()
            if folder_key in approved_folder_keys
        )
    )


@dataclass(frozen=True)
class LidarrPollResult:
    """A poll result plus event IDs that the caller should acknowledge after queueing."""

    imports: tuple[LidarrAlbumImport, ...]
    ignored_event_count: int
    next_cursor: str


def default_monitor_state_path() -> Path:
    """Keep the polling cursor beside other Nova Tag application state."""
    from novatag.store.dependencies import app_data_directory

    return app_data_directory() / "lidarr-monitor-state.json"


def default_pending_queue_path() -> Path:
    """Return the durable store path for albums explicitly deferred by the user."""
    from novatag.store.dependencies import app_data_directory

    return app_data_directory() / "lidarr-pending-queue.json"


class LidarrPendingQueueStore:
    """Persist deferred album records independently from the history polling cursor."""

    def __init__(self, path: Path | None = None):
        self.path = path or default_pending_queue_path()
        self._lock = threading.RLock()

    def load(self) -> tuple[LidarrAlbumImport, ...]:
        with self._lock:
            try:
                payload = json.loads(self.path.read_text(encoding="utf-8"))
            except (FileNotFoundError, OSError, json.JSONDecodeError):
                return ()
            if not isinstance(payload, dict) or payload.get("version") != 1:
                return ()
            records = payload.get("pending")
            if not isinstance(records, list):
                return ()
            restored = []
            for item in records:
                if not isinstance(item, dict):
                    continue
                try:
                    album_id = int(item["album_id"])
                    raw_paths = item["track_paths"]
                    raw_event_ids = item["event_ids"]
                    if not isinstance(raw_paths, list) or not isinstance(
                        raw_event_ids, list
                    ):
                        continue
                    paths = tuple(
                        Path(value)
                        for value in raw_paths
                        if isinstance(value, str) and value.strip()
                    )
                    event_ids_set = set()
                    for value in raw_event_ids:
                        try:
                            event_id = int(value)
                        except (TypeError, ValueError):
                            continue
                        if event_id > 0:
                            event_ids_set.add(event_id)
                    event_ids = tuple(sorted(event_ids_set))
                    latest = item["latest_event_date"]
                    first = item.get("first_event_date") or latest
                    if not isinstance(latest, str) or not isinstance(first, str):
                        continue
                except (KeyError, TypeError, ValueError):
                    continue
                if album_id <= 0 or not paths or not event_ids:
                    continue
                restored.append(
                    LidarrAlbumImport(album_id, paths, event_ids, latest, first)
                )
            return order_imports_fifo(restored)

    def save(self, imports) -> None:
        """Atomically replace the complete deferred queue; never store active jobs."""
        ordered = order_imports_fifo(tuple(imports))
        payload = {
            "version": 1,
            "pending": [
                {
                    "album_id": item.album_id,
                    "track_paths": [str(path) for path in item.track_paths],
                    "event_ids": list(item.event_ids),
                    "latest_event_date": item.latest_event_date,
                    "first_event_date": item.first_event_date or item.latest_event_date,
                }
                for item in ordered
            ],
        }
        encoded = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")
            try:
                with temporary.open("w", encoding="utf-8", newline="\n") as stream:
                    stream.write(encoded)
                    stream.flush()
                    os.fsync(stream.fileno())
                temporary.replace(self.path)
            finally:
                with suppress(FileNotFoundError):
                    temporary.unlink()


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _event_date(record: dict) -> str:
    value = record.get("date") or record.get("time") or ""
    if isinstance(value, str) and _parse_datetime(value):
        return value
    return ""


def _event_type(record: dict) -> str:
    return str(record.get("eventType") or record.get("event_type") or "").casefold()


def _album_id(record: dict) -> int | None:
    candidates = [record.get("albumId")]
    data = record.get("data")
    if isinstance(data, dict):
        candidates.extend((data.get("albumId"), data.get("album_id")))
    album = record.get("album")
    if isinstance(album, dict):
        candidates.append(album.get("id"))
    for value in candidates:
        if value is None:
            continue
        try:
            result = int(value)
        except (TypeError, ValueError):
            continue
        if result > 0:
            return result
    return None


def _event_id(record: dict) -> int | None:
    raw_value = record.get("id")
    if raw_value is None:
        return None
    try:
        value = int(raw_value)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _history_records(payload: object) -> list[dict]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        records = payload.get("records")
        if isinstance(records, list):
            return [item for item in records if isinstance(item, dict)]
    return []


def fetch_recent_import_events(
    connection: LidarrConnection,
    since: datetime,
    *,
    opener=None,
) -> list[dict]:
    """Read Lidarr's successful import events since an aware UTC timestamp."""
    since = since.astimezone(UTC)
    query = urlencode(
        {
            "date": since.isoformat(timespec="seconds"),
            "includeAlbum": "true",
            "includeArtist": "true",
        }
    )
    payload = _api_request(
        connection,
        "GET",
        f"/api/v1/history/since?{query}",
        **({"opener": opener} if opener is not None else {}),
    )
    return [
        record
        for record in _history_records(payload)
        if _event_type(record) in IMPORT_EVENT_TYPES
        and _event_id(record) is not None
        and _album_id(record) is not None
    ]


def fetch_album_track_paths(
    connection: LidarrConnection,
    album_id: int,
    *,
    opener=None,
) -> tuple[Path, ...]:
    """Resolve all current audio-file paths for an imported Lidarr album."""
    album = _api_request(
        connection,
        "GET",
        f"/api/v1/album/{int(album_id)}",
        **({"opener": opener} if opener is not None else {}),
    )
    expected_file_count = None
    if isinstance(album, dict):
        statistics = album.get("statistics")
        if isinstance(statistics, dict):
            try:
                expected_tracks = int(statistics.get("trackCount"))
                expected_file_count = int(statistics.get("trackFileCount"))
            except (TypeError, ValueError):
                expected_file_count = None
            else:
                if expected_tracks > 0 and expected_file_count < expected_tracks:
                    return ()

    payload = _api_request(
        connection,
        "GET",
        f"/api/v1/trackfile?albumId={int(album_id)}",
        **({"opener": opener} if opener is not None else {}),
    )
    if not isinstance(payload, list):
        raise TypeError(
            f"Lidarr returned an invalid track-file list for album {album_id}."
        )
    paths: set[Path] = set()
    for item in payload:
        if not isinstance(item, dict):
            continue
        raw_path = item.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            continue
        path = Path(raw_path)
        if path.suffix.casefold() in AUDIO_EXTENSIONS:
            paths.add(path)
    if expected_file_count is not None and len(paths) < expected_file_count:
        return ()
    return tuple(sorted(paths, key=lambda path: str(path).casefold()))


class LidarrMonitorState:
    """Persist a high-water mark and bounded event-ID deduplication history."""

    def __init__(self, path: Path | None = None):
        self.path = path or default_monitor_state_path()

    def load(self) -> tuple[datetime | None, set[int]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None, set()
        except (OSError, json.JSONDecodeError):
            return None, set()
        if not isinstance(data, dict):
            return None, set()
        cursor = _parse_datetime(data.get("last_successful_poll"))
        ids = data.get("processed_event_ids", [])
        processed = set()
        if isinstance(ids, list):
            for value in ids:
                try:
                    processed.add(int(value))
                except (TypeError, ValueError):
                    continue
        return cursor, processed

    def load_ready(self) -> set[int]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return set()
        if not isinstance(data, dict):
            return set()
        values = data.get("ready_event_ids", [])
        if not isinstance(values, list):
            return set()
        ready: set[int] = set()
        for value in values:
            try:
                ready.add(int(value))
            except (TypeError, ValueError):
                continue
        return ready

    def save(
        self,
        cursor: datetime,
        processed_event_ids: set[int],
        ready_event_ids: set[int] | None = None,
    ) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        ready = self.load_ready() if ready_event_ids is None else ready_event_ids
        payload = {
            "last_successful_poll": cursor.astimezone(UTC).isoformat(),
            "processed_event_ids": sorted(processed_event_ids)[
                -MAX_REMEMBERED_EVENT_IDS:
            ],
            "ready_event_ids": sorted(ready)[-MAX_REMEMBERED_EVENT_IDS:],
        }
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(payload, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)


class LidarrHistoryMonitor:
    """Poll imports with a short overlap and deduplicate events across restarts."""

    def __init__(
        self,
        connection: LidarrConnection,
        *,
        state: LidarrMonitorState | None = None,
        opener=None,
        clock=lambda: datetime.now(UTC),
        initial_lookback: timedelta = timedelta(minutes=5),
    ):
        self.connection = connection
        self.state = state or LidarrMonitorState()
        self.opener = opener
        self.clock = clock
        self.initial_lookback = initial_lookback
        self._lock = threading.RLock()
        self._inflight_ids: set[int] = set()
        self._unresolved_album = False

    def poll(self) -> LidarrPollResult:
        with self._lock:
            return self._poll_locked()

    def _poll_locked(self) -> LidarrPollResult:
        now = self.clock().astimezone(UTC)
        cursor, processed = self.state.load()
        if cursor is None:
            cursor = now - self.initial_lookback
            self.state.save(cursor, processed)
        since = cursor - timedelta(seconds=OVERLAP_SECONDS)
        records = fetch_recent_import_events(self.connection, since, opener=self.opener)
        grouped: dict[int, dict] = {}
        ignored = 0
        for record in records:
            event_id = _event_id(record)
            album_id = _album_id(record)
            event_date = _event_date(record)
            if (
                event_id is None
                or album_id is None
                or event_id in processed
                or event_id in self._inflight_ids
            ):
                ignored += 1
                continue
            group = grouped.setdefault(
                album_id, {"ids": set(), "latest": event_date, "first": event_date}
            )
            group["ids"].add(event_id)
            if (_parse_datetime(event_date) or datetime.min.replace(tzinfo=UTC)) > (
                _parse_datetime(group["latest"]) or datetime.min.replace(tzinfo=UTC)
            ):
                group["latest"] = event_date
            if (_parse_datetime(event_date) or datetime.max.replace(tzinfo=UTC)) < (
                _parse_datetime(group["first"]) or datetime.max.replace(tzinfo=UTC)
            ):
                group["first"] = event_date

        imports = []
        unresolved_album = False
        for album_id, group in grouped.items():
            paths = fetch_album_track_paths(
                self.connection, album_id, opener=self.opener
            )
            if not paths:
                # Do not advance past an event while Lidarr is still populating its files.
                unresolved_album = True
                continue
            event_ids = tuple(sorted(group["ids"]))
            self._inflight_ids.update(event_ids)
            imports.append(
                LidarrAlbumImport(
                    album_id,
                    paths,
                    event_ids,
                    group["latest"],
                    group["first"],
                )
            )

        # Keep the cursor behind all in-flight or not-yet-visible imports.
        # The GUI acknowledges an album after the processing attempt reaches a terminal result.
        self._unresolved_album = unresolved_album
        if not imports and not unresolved_album and not self._inflight_ids:
            self.state.save(now, processed)
            cursor = now
        return LidarrPollResult(tuple(imports), ignored, cursor.isoformat())

    def is_import_ready(self, imported_album: LidarrAlbumImport) -> bool:
        """Return whether any event in this album import already passed the quiet gate."""
        with self._lock:
            return bool(set(imported_album.event_ids) & self.state.load_ready())

    def mark_import_ready(self, imported_album: LidarrAlbumImport) -> None:
        """Persist the completed quiet gate so cancellation/restart cannot repeat it."""
        with self._lock:
            cursor, processed = self.state.load()
            ready = self.state.load_ready()
            ready.update(imported_album.event_ids)
            now = self.clock().astimezone(UTC)
            if cursor is None:
                cursor = now - self.initial_lookback
            self.state.save(cursor, processed, ready)

    def acknowledge_import(self, imported_album: LidarrAlbumImport) -> None:
        """Persist a terminal processing result so the same Lidarr event is not repeated."""
        with self._lock:
            cursor, processed = self.state.load()
            processed.update(imported_album.event_ids)
            ready = self.state.load_ready()
            ready.difference_update(imported_album.event_ids)
            self._inflight_ids.difference_update(imported_album.event_ids)
            now = self.clock().astimezone(UTC)
            if not self._inflight_ids and not self._unresolved_album:
                cursor = now
            if cursor is None:
                cursor = now - self.initial_lookback
            self.state.save(cursor, processed, ready)

    def retry_import(self, imported_album: LidarrAlbumImport) -> None:
        """Make an import discoverable again after a temporary readiness timeout."""
        with self._lock:
            cursor, processed = self.state.load()
            self._inflight_ids.difference_update(imported_album.event_ids)
            processed.difference_update(imported_album.event_ids)
            event_date = _parse_datetime(imported_album.latest_event_date)
            if event_date is not None and (cursor is None or event_date < cursor):
                cursor = event_date
            if cursor is None:
                cursor = self.clock().astimezone(UTC) - self.initial_lookback
            self._unresolved_album = True
            self.state.save(cursor, processed)
