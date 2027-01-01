"""Timestamped backup-log helpers for Nova Tag's visible GUI diagnostics."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import os
import re
import shutil
import subprocess


_BACKUP_LOG_NAME = re.compile(r"^\d{8}_\d{6}_\d{3}_[A-Za-z0-9][A-Za-z0-9_-]*\.log$")
_LOG_RETENTION = timedelta(days=30)


def format_log_entry(message: str, *, timestamp: str | None = None) -> str:
    """Prefix every line with one local, timezone-aware timestamp."""
    stamp = timestamp or datetime.now().astimezone().isoformat(timespec="seconds")
    lines = str(message).splitlines() or [""]
    return "\n".join(f"[{stamp}] {line}" for line in lines)


def default_logs_directory(program_data: str | Path | None = None) -> Path:
    """Return the shared Windows backup-log folder used by the Lidarr service."""
    root = (
        Path(program_data)
        if program_data is not None
        else Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
    )
    return root / "Nova Tag" / "logs"


def prepare_logs_directory_for_service(directory: str | Path) -> Path:
    """Create the backup folder and allow only LocalService to write its logs."""
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    icacls_path = shutil.which("icacls")
    if icacls_path is None:
        raise OSError("Could not locate the Windows icacls utility.")
    try:
        result = subprocess.run(  # noqa: S603 - absolute system utility path and fixed arguments.
            [icacls_path, str(folder), "/grant", "*S-1-5-19:(OI)(CI)M"],
            check=False,
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as error:
        raise OSError(
            f"Could not prepare the Lidarr service log folder: {error}"
        ) from error
    if result.returncode:
        detail = (result.stderr or result.stdout or "icacls returned an error").strip()
        raise OSError(
            f"Could not grant LocalService access to the Nova Tag logs folder: {detail}"
        )
    return folder


def cleanup_expired_logs(
    directory: str | Path,
    *,
    now: datetime | None = None,
    retention: timedelta = _LOG_RETENTION,
) -> int:
    """Delete only Nova Tag's timestamp-named .log backups older than retention."""
    folder = Path(directory)
    if not folder.exists():
        return 0
    cutoff = (
        now or datetime.now().astimezone()
    ).timestamp() - retention.total_seconds()
    removed = 0
    for path in folder.iterdir():
        if not path.is_file() or not _BACKUP_LOG_NAME.fullmatch(path.name):
            continue
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except FileNotFoundError:
            continue
    return removed


def read_logs_created_since(
    directory: str | Path, started_at: float
) -> list[tuple[Path, str]]:
    """Read timestamped diagnostic backups created during the current GUI action."""
    folder = Path(directory)
    if not folder.exists():
        return []
    matches = []
    for path in folder.iterdir():
        if not path.is_file() or not _BACKUP_LOG_NAME.fullmatch(path.name):
            continue
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        if stat.st_mtime >= started_at - 2:
            matches.append((stat.st_mtime, path))
    return [
        (path, path.read_text(encoding="utf-8", errors="replace"))
        for _modified, path in sorted(matches)
    ]


def read_appended_log(path: str | Path, offset: int = 0) -> str:
    """Read only bytes appended to a diagnostic log after a saved file offset."""
    with Path(path).open("rb") as log_file:
        log_file.seek(max(0, offset))
        return log_file.read().decode("utf-8", errors="replace")
