from datetime import datetime, UTC
import json
from pathlib import Path

from novatag.lidarr_connection import LidarrConnection
from novatag.lidarr_monitor import (
    LidarrAlbumImport,
    LidarrHistoryMonitor,
    LidarrMonitorState,
    order_imports_fifo,
    fetch_album_track_paths,
    fetch_recent_import_events,
)


class Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self, _limit):
        return json.dumps(self.payload).encode("utf-8")


def test_fetch_recent_import_events_filters_to_successful_imports():
    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    calls = []

    def opener(request, timeout):
        calls.append(request)
        return Response(
            [
                {
                    "id": 1,
                    "eventType": "trackFileImported",
                    "albumId": 10,
                    "date": "2026-12-27T10:00:00Z",
                },
                {
                    "id": 2,
                    "eventType": "grabbed",
                    "albumId": 11,
                    "date": "2026-12-27T10:01:00Z",
                },
                {
                    "id": 3,
                    "eventType": "downloadFolderImported",
                    "data": {"albumId": 12},
                    "date": "2026-12-27T10:02:00Z",
                },
            ]
        )

    events = fetch_recent_import_events(
        connection,
        datetime(2026, 12, 27, tzinfo=UTC),
        opener=opener,
    )

    assert [item["id"] for item in events] == [1, 3]
    assert "history/since?date=" in calls[0].full_url


def test_fetch_album_track_paths_returns_supported_audio_files():
    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))

    def opener(request, timeout):
        if request.full_url.endswith("/api/v1/album/42"):
            return Response({"statistics": {"trackCount": 2, "trackFileCount": 2}})
        assert request.full_url.endswith("/api/v1/trackfile?albumId=42")
        return Response(
            [
                {"path": "E:/Music/Artist/Album/01.m4a"},
                {"path": "E:/Music/Artist/Album/02.MP3"},
                {"path": "E:/Music/Artist/Album/cover.jpg"},
            ]
        )

    paths = fetch_album_track_paths(connection, 42, opener=opener)

    assert [path.suffix.casefold() for path in paths] == [".m4a", ".mp3"]


def test_monitor_deduplicates_history_events_and_groups_by_album(tmp_path):
    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    now = datetime(2026, 12, 27, 12, tzinfo=UTC)
    calls = []

    def opener(request, timeout):
        calls.append(request.full_url)
        if "/history/since?" in request.full_url:
            return Response(
                [
                    {
                        "id": 100,
                        "eventType": "trackFileImported",
                        "albumId": 42,
                        "date": "2026-12-27T11:59:00Z",
                    },
                    {
                        "id": 101,
                        "eventType": "trackFileImported",
                        "albumId": 42,
                        "date": "2026-12-27T11:59:01Z",
                    },
                    {
                        "id": 102,
                        "eventType": "trackFileImported",
                        "albumId": 43,
                        "date": "2026-12-27T11:59:02Z",
                    },
                ]
            )
        if "/album/42" in request.full_url:
            return Response({"statistics": {"trackCount": 1, "trackFileCount": 1}})
        if "trackfile?albumId=42" in request.full_url:
            return Response([{"path": "E:/Music/A/Album/01.m4a"}])
        if "/album/43" in request.full_url:
            return Response({"statistics": {"trackCount": 2, "trackFileCount": 0}})
        raise AssertionError(request.full_url)

    monitor = LidarrHistoryMonitor(
        connection,
        state=LidarrMonitorState(tmp_path / "monitor.json"),
        opener=opener,
        clock=lambda: now,
    )

    result = monitor.poll()

    assert len(result.imports) == 1
    assert result.imports[0].album_id == 42
    assert result.imports[0].event_ids == (100, 101)
    assert result.imports[0].first_event_date == "2026-12-27T11:59:00Z"
    assert result.ignored_event_count == 0
    assert len(calls) == 4


def test_monitor_state_round_trips_cursor_and_event_ids(tmp_path):
    path = tmp_path / "state.json"
    state = LidarrMonitorState(path)
    cursor = datetime(2026, 12, 27, tzinfo=UTC)

    state.save(cursor, {1, 2, 3})
    restored_cursor, restored_ids = state.load()

    assert restored_cursor == cursor
    assert restored_ids == {1, 2, 3}


def test_monitor_does_not_mark_album_event_when_trackfiles_are_not_ready(tmp_path):
    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    now = datetime(2026, 12, 27, 12, tzinfo=UTC)

    def opener(request, timeout):
        if "/history/since?" in request.full_url:
            return Response(
                [
                    {
                        "id": 200,
                        "eventType": "trackFileImported",
                        "albumId": 50,
                        "date": "2026-12-27T11:59:00Z",
                    }
                ]
            )
        if "/album/50" in request.full_url:
            return Response({"statistics": {"trackCount": 2, "trackFileCount": 1}})
        raise AssertionError(request.full_url)

    state = LidarrMonitorState(tmp_path / "monitor.json")
    monitor = LidarrHistoryMonitor(
        connection, state=state, opener=opener, clock=lambda: now
    )

    result = monitor.poll()
    _, processed = state.load()

    assert result.imports == ()
    assert 200 not in processed


def test_monitor_retry_releases_inflight_event_for_next_poll(tmp_path):
    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    now = datetime(2026, 12, 27, 12, tzinfo=UTC)

    def opener(request, timeout):
        if "/history/since?" in request.full_url:
            return Response(
                [
                    {
                        "id": 301,
                        "eventType": "trackFileImported",
                        "albumId": 42,
                        "date": "2026-12-27T11:55:00Z",
                    }
                ]
            )
        if "/album/42" in request.full_url:
            return Response({"statistics": {"trackCount": 1, "trackFileCount": 1}})
        if "trackfile?albumId=42" in request.full_url:
            return Response([{"path": "E:/Music/Album/01.m4a"}])
        raise AssertionError(request.full_url)

    state = LidarrMonitorState(tmp_path / "monitor.json")
    monitor = LidarrHistoryMonitor(
        connection,
        state=state,
        opener=opener,
        clock=lambda: now,
    )

    first = monitor.poll()
    assert len(first.imports) == 1
    assert monitor.poll().imports == ()

    monitor.retry_import(first.imports[0])
    retried = monitor.poll()

    assert len(retried.imports) == 1
    assert retried.imports[0].event_ids == (301,)


def test_monitor_only_persists_an_import_after_acknowledgement(tmp_path):
    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    now = datetime(2026, 12, 27, 12, tzinfo=UTC)

    def opener(request, timeout):
        if "/history/since?" in request.full_url:
            return Response(
                [
                    {
                        "id": 400,
                        "eventType": "trackFileImported",
                        "albumId": 60,
                        "date": "2026-12-27T11:59:00Z",
                    }
                ]
            )
        if "/album/60" in request.full_url:
            return Response({"statistics": {"trackCount": 1, "trackFileCount": 1}})
        if "trackfile?albumId=60" in request.full_url:
            return Response([{"path": "E:/Music/Album/01.m4a"}])
        raise AssertionError(request.full_url)

    state = LidarrMonitorState(tmp_path / "monitor.json")
    monitor = LidarrHistoryMonitor(
        connection, state=state, opener=opener, clock=lambda: now
    )
    first = monitor.poll()
    second = monitor.poll()
    _, processed_before_ack = state.load()

    assert len(first.imports) == 1
    assert second.imports == ()
    assert 400 not in processed_before_ack

    monitor.acknowledge_import(first.imports[0])
    _, processed_after_ack = state.load()
    assert 400 in processed_after_ack
    assert monitor.poll().imports == ()


def test_ready_import_state_survives_cancel_retry_and_restart(tmp_path):
    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    now = datetime(2026, 12, 27, 12, tzinfo=UTC)

    def opener(request, timeout):
        if "/history/since?" in request.full_url:
            return Response(
                [
                    {
                        "id": 501,
                        "eventType": "trackFileImported",
                        "albumId": 75,
                        "date": "2026-12-27T11:59:00Z",
                    }
                ]
            )
        if "/album/75" in request.full_url:
            return Response({"statistics": {"trackCount": 1, "trackFileCount": 1}})
        if "trackfile?albumId=75" in request.full_url:
            return Response([{"path": "E:/Music/Artist/Album/01.m4a"}])
        raise AssertionError(request.full_url)

    state = LidarrMonitorState(tmp_path / "monitor.json")
    monitor = LidarrHistoryMonitor(
        connection, state=state, opener=opener, clock=lambda: now
    )
    imported = monitor.poll().imports[0]
    monitor.mark_import_ready(imported)
    assert monitor.is_import_ready(imported)

    # A user cancellation releases the event for explicit later resumption,
    # but must not erase the already-completed three-second readiness check.
    monitor.retry_import(imported)
    restarted = LidarrHistoryMonitor(
        connection,
        state=LidarrMonitorState(tmp_path / "monitor.json"),
        opener=opener,
        clock=lambda: now,
    )
    recovered = restarted.poll().imports[0]
    assert restarted.is_import_ready(recovered)

    restarted.acknowledge_import(recovered)
    assert not restarted.is_import_ready(recovered)
    assert restarted.poll().imports == ()


def test_album_track_paths_wait_for_lidarr_trackfile_count_to_match():
    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))

    def opener(request, timeout):
        assert request.full_url.endswith("/api/v1/album/72")
        return Response({"statistics": {"trackCount": 12, "trackFileCount": 11}})

    assert fetch_album_track_paths(connection, 72, opener=opener) == ()


def test_album_track_paths_wait_when_api_returns_fewer_files_than_statistics():
    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))

    def opener(request, timeout):
        if request.full_url.endswith("/api/v1/album/73"):
            return Response({"statistics": {"trackCount": 2, "trackFileCount": 2}})
        return Response([{"path": "E:/Music/Album/01.m4a"}])

    assert fetch_album_track_paths(connection, 73, opener=opener) == ()


def test_imports_are_ordered_by_first_successful_track_import():
    later = LidarrAlbumImport(
        20,
        (Path("E:/Music/B/Album/01.m4a"),),
        (2,),
        "2026-12-27T12:05:00Z",
        "2026-12-27T12:04:00Z",
    )
    earlier = LidarrAlbumImport(
        10,
        (Path("E:/Music/A/Album/01.m4a"),),
        (1,),
        "2026-12-27T12:03:00Z",
        "2026-12-27T12:01:00Z",
    )

    assert [item.album_id for item in order_imports_fifo((later, earlier))] == [10, 20]
