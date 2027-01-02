"""Persistent approval and completion state for Lidarr-triggered album finalization."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3

from novatag.store.album_search import LocalAlbum
from novatag.store.dependencies import app_data_directory

FINALIZATION_REVISION = 3


def default_state_database_path() -> Path:
    """Keep approval state in the configured shared application-data directory."""
    return app_data_directory() / "processing-state.sqlite3"


class ProcessingStateStore:
    """Store explicit edition approvals and completed-output fingerprints in SQLite."""

    def __init__(self, database_path: Path | None = None):
        self.database_path = database_path or default_state_database_path()

    @contextmanager
    def _connection(self) -> Generator[sqlite3.Connection, None, None]:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=10)
        try:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS album_processing (
                    folder_key TEXT PRIMARY KEY,
                    folder_path TEXT NOT NULL,
                    artist TEXT NOT NULL,
                    album TEXT NOT NULL,
                    positions TEXT NOT NULL,
                    durations TEXT NOT NULL,
                    collection_id INTEGER NOT NULL,
                    country TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('approved', 'completed')),
                    output_snapshot TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            columns = {
                row[1]
                for row in connection.execute(
                    "PRAGMA table_info(album_processing)"
                ).fetchall()
            }
            if "finalization_revision" not in columns:
                connection.execute(
                    "ALTER TABLE album_processing ADD COLUMN "
                    "finalization_revision INTEGER NOT NULL DEFAULT 1"
                )
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _folder_key(album: LocalAlbum) -> str:
        return os.path.normcase(str(album.path.resolve()))

    @staticmethod
    def _identity(album: LocalAlbum) -> tuple[str, str, str, str]:
        positions = json.dumps(
            sorted((track.disc_number, track.track_number) for track in album.tracks)
        )
        durations = json.dumps(
            sorted(
                (
                    (track.disc_number, track.track_number, track.duration_ms)
                    for track in album.tracks
                ),
                key=lambda position: (position[0], position[1]),
            )
        )
        return album.artist.casefold(), album.album.casefold(), positions, durations

    @staticmethod
    def _output_snapshot(album: LocalAlbum) -> str:
        files = sorted(
            (path.name, path.stat().st_size, path.stat().st_mtime_ns)
            for path in album.path.iterdir()
            if path.is_file() and path.suffix.casefold() in {".mp3", ".m4a", ".flac"}
        )
        return json.dumps(files, ensure_ascii=False)

    def save_approval(
        self, album: LocalAlbum, collection_id: int, country: str
    ) -> None:
        """Persist the chosen edition before any destructive conversion begins."""
        identity = self._identity(album)
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO album_processing (
                    folder_key, folder_path, artist, album, positions, durations,
                    collection_id, country, status, output_snapshot, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'approved', '[]', CURRENT_TIMESTAMP)
                ON CONFLICT(folder_key) DO UPDATE SET
                    folder_path=excluded.folder_path,
                    artist=excluded.artist,
                    album=excluded.album,
                    positions=excluded.positions,
                    durations=excluded.durations,
                    collection_id=excluded.collection_id,
                    country=excluded.country,
                    status='approved',
                    output_snapshot='[]',
                    updated_at=CURRENT_TIMESTAMP
                """,
                (
                    self._folder_key(album),
                    str(album.path.resolve()),
                    *identity,
                    int(collection_id),
                    country.casefold(),
                ),
            )

    def approved_candidate_id(self, album: LocalAlbum, country: str) -> int | None:
        """Return a previously approved candidate only for the same album identity."""
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT artist, album, positions, durations, collection_id, country, status
                FROM album_processing WHERE folder_key = ?
                """,
                (self._folder_key(album),),
            ).fetchone()
        if row is None:
            return None
        artist, title, positions, durations = self._identity(album)
        if (
            row[0] != artist
            or row[1] != title
            or row[2] != positions
            or row[3] != durations
            or row[5] != country.casefold()
            or row[6] not in {"approved", "completed"}
        ):
            return None
        return int(row[4])

    def mark_completed(
        self, album: LocalAlbum, collection_id: int, country: str
    ) -> None:
        """Record success and the final files so an unchanged album is not reprocessed."""
        identity = self._identity(album)
        snapshot = self._output_snapshot(album)
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO album_processing (
                    folder_key, folder_path, artist, album, positions, durations,
                    collection_id, country, status, output_snapshot,
                    finalization_revision, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'completed', ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(folder_key) DO UPDATE SET
                    folder_path=excluded.folder_path,
                    artist=excluded.artist,
                    album=excluded.album,
                    positions=excluded.positions,
                    durations=excluded.durations,
                    collection_id=excluded.collection_id,
                    country=excluded.country,
                    status='completed',
                    output_snapshot=excluded.output_snapshot,
                    finalization_revision=excluded.finalization_revision,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (
                    self._folder_key(album),
                    str(album.path.resolve()),
                    *identity,
                    int(collection_id),
                    country.casefold(),
                    snapshot,
                    FINALIZATION_REVISION,
                ),
            )

    def is_completed(self, album: LocalAlbum, country: str) -> bool:
        """Return true only while the same finalized album files remain unchanged."""
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT artist, album, positions, durations, country, status,
                       output_snapshot, finalization_revision
                FROM album_processing WHERE folder_key = ?
                """,
                (self._folder_key(album),),
            ).fetchone()
        if row is None:
            return False
        artist, title, positions, durations = self._identity(album)
        if (
            row[0] != artist
            or row[1] != title
            or row[2] != positions
            or row[3] != durations
            or row[4] != country.casefold()
            or row[5] != "completed"
            or row[7] != FINALIZATION_REVISION
        ):
            return False
        return row[6] == self._output_snapshot(album)
