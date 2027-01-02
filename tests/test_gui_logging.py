from datetime import datetime, timedelta
import os

from novatag.gui_logging import (
    cleanup_expired_logs,
    default_logs_directory,
    format_log_entry,
    read_appended_log,
    read_logs_created_since,
)


def test_format_log_entry_adds_timezone_aware_timestamp_to_message():
    result = format_log_entry(
        "Album preview started", timestamp="2026-12-27T09:30:00+01:00"
    )
    assert result == "[2026-12-27T09:30:00+01:00] Album preview started"


def test_format_log_entry_timestamps_every_traceback_line():
    result = format_log_entry(
        'Traceback (most recent call last):\n  File "worker.py", line 4\nRuntimeError: failed',
        timestamp="2026-12-27T09:30:00+01:00",
    )
    assert result.splitlines() == [
        "[2026-12-27T09:30:00+01:00] Traceback (most recent call last):",
        '[2026-12-27T09:30:00+01:00]   File "worker.py", line 4',
        "[2026-12-27T09:30:00+01:00] RuntimeError: failed",
    ]


def test_format_log_entry_handles_empty_message():
    assert format_log_entry("", timestamp="test-time") == "[test-time] "


def test_default_logs_directory_uses_program_data(tmp_path):
    assert default_logs_directory(tmp_path) == tmp_path / "Nova Tag" / "logs"


def test_cleanup_expired_logs_removes_only_timestamped_logs_older_than_30_days(
    tmp_path,
):
    now = datetime(2026, 12, 27, 12, 0).astimezone()
    old = tmp_path / "20261126_115959_000_Lidarr-Custom-Script.log"
    recent = tmp_path / "20261201_120000_000_Lidarr-Custom-Script.log"
    unrelated = tmp_path / "notes.log"
    old.write_text("old", encoding="utf-8")
    recent.write_text("recent", encoding="utf-8")
    unrelated.write_text("keep", encoding="utf-8")
    old_time = (now - timedelta(days=31)).timestamp()
    recent_time = (now - timedelta(days=5)).timestamp()
    os.utime(old, (old_time, old_time))
    os.utime(recent, (recent_time, recent_time))

    assert cleanup_expired_logs(tmp_path, now=now) == 1
    assert not old.exists()
    assert recent.exists()
    assert unrelated.exists()


def test_read_logs_created_since_returns_new_timestamped_backups(tmp_path):
    path = tmp_path / "20261227_120000_123_Lidarr-Custom-Script.log"
    path.write_text("launcher output\nPython traceback\n", encoding="utf-8")
    started_at = path.stat().st_mtime - 1
    result = read_logs_created_since(tmp_path, started_at)
    assert result == [(path, "launcher output\nPython traceback\n")]


def test_read_appended_log_returns_only_new_output(tmp_path):
    path = tmp_path / "20261227_120000_123_Lidarr-Custom-Script.log"
    # This helper reads raw appended bytes, so keep the fixture's line endings
    # explicit and platform-independent instead of translating them via text I/O.
    path.write_bytes(b"previous run\n")
    offset = path.stat().st_size
    with path.open("ab") as log_file:
        log_file.write(b"new run\nPython traceback\n")
    assert read_appended_log(path, offset) == "new run\nPython traceback\n"


def test_read_appended_log_decodes_invalid_bytes_without_failing(tmp_path):
    path = tmp_path / "20261227_120000_123_Lidarr-Custom-Script.log"
    path.write_bytes(b"diagnostic: \xff")
    assert read_appended_log(path) == "diagnostic: \ufffd"
