from pathlib import Path

from novatag.lidarr_monitor import LidarrAlbumImport, LidarrPendingQueueStore


def _album(tmp_path: Path, album_id: int, event_id: int, first: str):
    folder = tmp_path / f"Artist {album_id}" / "Album"
    track = folder / "01 - Track.m4a"
    return LidarrAlbumImport(
        album_id=album_id,
        track_paths=(track,),
        event_ids=(event_id,),
        latest_event_date=first,
        first_event_date=first,
    )


def test_deferred_queue_round_trips_and_restores_fifo_order(tmp_path):
    store = LidarrPendingQueueStore(tmp_path / "pending.json")
    newer = _album(tmp_path, 22, 202, "2026-12-28T20:02:00+00:00")
    older = _album(tmp_path, 11, 101, "2026-12-28T20:01:00+00:00")

    store.save((newer, older))

    restored = store.load()
    assert [item.album_id for item in restored] == [11, 22]
    assert restored[0].track_paths == older.track_paths
    assert restored[0].event_ids == (101,)
    assert restored[0].first_event_date == older.first_event_date


def test_deferred_queue_can_be_cleared_after_jobs_leave_pending_state(tmp_path):
    store = LidarrPendingQueueStore(tmp_path / "pending.json")
    store.save((_album(tmp_path, 11, 101, "2026-12-28T20:01:00+00:00"),))

    store.save(())

    assert store.load() == ()


def test_corrupt_deferred_queue_is_ignored_without_crashing(tmp_path):
    path = tmp_path / "pending.json"
    path.write_text("{not valid json", encoding="utf-8")

    assert LidarrPendingQueueStore(path).load() == ()


def test_deferred_queue_ignores_invalid_records_and_keeps_valid_ones(tmp_path):
    path = tmp_path / "pending.json"
    path.write_text(
        '{"version":1,"pending":['
        '{"album_id":"bad"},'
        '{"album_id":7,"track_paths":["E:/Music/07.m4a"],'
        '"event_ids":[77],"latest_event_date":"2026-12-28T20:00:00+00:00"}'
        "]}",
        encoding="utf-8",
    )

    restored = LidarrPendingQueueStore(path).load()

    assert len(restored) == 1
    assert restored[0].album_id == 7
    assert restored[0].event_ids == (77,)


def test_only_first_poll_of_lidarr_launched_session_auto_approves():
    from novatag.lidarr_monitor import should_auto_process_lidarr_import

    assert should_auto_process_lidarr_import(
        launched_by_lidarr=True, initial_history_poll=True
    )
    assert not should_auto_process_lidarr_import(
        launched_by_lidarr=True, initial_history_poll=False
    )
    assert not should_auto_process_lidarr_import(
        launched_by_lidarr=False, initial_history_poll=True
    )


def test_automatic_new_import_does_not_release_older_deferred_album(tmp_path):
    from novatag.lidarr_monitor import order_approved_imports_fifo

    deferred = _album(tmp_path, 11, 101, "2026-12-28T20:01:00+00:00")
    new_import = _album(tmp_path, 22, 202, "2026-12-28T20:02:00+00:00")
    pending = {
        str(deferred.track_paths[0].parent.resolve()).casefold(): deferred,
        str(new_import.track_paths[0].parent.resolve()).casefold(): new_import,
    }
    approved_key = str(new_import.track_paths[0].parent.resolve()).casefold()

    approved = order_approved_imports_fifo(pending, {approved_key})

    assert [item.album_id for item in approved] == [22]
