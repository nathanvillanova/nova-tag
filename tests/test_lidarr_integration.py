from types import SimpleNamespace
from typing import cast

from novatag import lidarr_integration
from novatag.command_result import CommandResult
from novatag.metadata import Song
from novatag.commands.review import _apply_artist_tag_policy, _artists_from_track_title


def test_lidarr_album_folder_uses_imported_track_paths(tmp_path):
    first = tmp_path / "01 - One.m4a"
    second = tmp_path / "02 - Two.m4a"
    first.touch()
    second.touch()
    assert (
        lidarr_integration._album_folder_from_event(
            {"lidarr_addedtrackpaths": f"{first}|{second}"}
        )
        == tmp_path
    )


def test_lidarr_album_folder_rejects_tracks_in_different_folders(tmp_path):
    first_folder, second_folder = tmp_path / "disc1", tmp_path / "disc2"
    first_folder.mkdir()
    second_folder.mkdir()
    first, second = first_folder / "01.m4a", second_folder / "01.m4a"
    first.touch()
    second.touch()
    try:
        lidarr_integration._album_folder_from_event(
            {"lidarr_addedtrackpaths": f"{first}|{second}"}
        )
    except ValueError as error:
        assert "more than one folder" in str(error)
    else:
        raise AssertionError("Expected multi-folder album to be rejected")


def test_featured_artist_is_extracted_from_track_title():
    assert _artists_from_track_title("Focus (feat. Roger Montgomery)") == [
        "Roger Montgomery"
    ]
    assert _artists_from_track_title("Track featuring Guest Artist") == ["Guest Artist"]
    assert _artists_from_track_title("Track (ft. Guest Artist)") == ["Guest Artist"]


def test_remix_artist_is_extracted_from_track_title():
    assert _artists_from_track_title("Song (Artist 1 Remix)") == ["Artist 1"]
    assert _artists_from_track_title("Song - Artist 2 Remix") == ["Artist 2"]
    assert _artists_from_track_title("Song \u2013 Artist 3 Remix") == ["Artist 3"]
    assert _artists_from_track_title("Song — Artist 4 Remix Edit") == ["Artist 4"]
    assert _artists_from_track_title("Song (Artist 5 Remix Version)") == ["Artist 5"]
    assert _artists_from_track_title("Song without remix credit") == []


def test_title_artist_is_appended_after_existing_catalogue_artists():
    song = SimpleNamespace(
        title="Focus (feat. Roger Montgomery)",
        artist="JOYRYDE & Fze",
        artists=["JOYRYDE", "Fze"],
        artist_ids=[],
        artist_values=[],
        track_number=7,
        album=SimpleNamespace(album_artists=[], album_artist_ids=[]),
    )
    _apply_artist_tag_policy(cast(list[Song], [song]), lambda _message: None)
    assert song.artists == ["JOYRYDE", "Fze", "Roger Montgomery"]
    assert song.artist_values == ["JOYRYDE", "Fze", "Roger Montgomery"]


def test_title_artist_already_present_is_not_duplicated():
    song = SimpleNamespace(
        title="Focus (feat. Roger Montgomery)",
        artist="JOYRYDE & Roger Montgomery",
        artists=["JOYRYDE", "Roger Montgomery"],
        artist_ids=[],
        artist_values=[],
        track_number=7,
        album=SimpleNamespace(album_artists=[], album_artist_ids=[]),
    )
    _apply_artist_tag_policy(cast(list[Song], [song]), lambda _message: None)
    assert song.artists == ["JOYRYDE", "Roger Montgomery"]


def test_complete_combined_artist_display_is_preserved_when_artists_are_complete():
    from novatag.commands.review import _validate_artist_contributor_values

    song = SimpleNamespace(
        title="Collaboration",
        artist="Artist 1, Artist 2 & Artist 3",
        artists=["Artist 1", "Artist 2", "Artist 3"],
        artist_ids=[],
        artist_values=[],
        track_number=1,
        album=SimpleNamespace(album_artists=[], album_artist_ids=[]),
    )
    _apply_artist_tag_policy(cast(list[Song], [song]), lambda _message: None)
    assert song.artist_values == ["Artist 1, Artist 2 & Artist 3"]
    assert song.artists == ["Artist 1", "Artist 2", "Artist 3"]
    _validate_artist_contributor_values(song)


def test_featured_artist_title_prevents_false_incomplete_credit_failure():
    from novatag.commands.review import _validate_artist_credits

    song = SimpleNamespace(
        title="Focus (feat. Roger Montgomery)",
        artist="JOYRYDE",
        artists=["JOYRYDE"],
        track_number=7,
    )
    _validate_artist_credits(cast(list[Song], [song]))


def test_musicbrainz_check_proceeds_immediately_when_every_track_is_tagged(
    monkeypatch, tmp_path
):
    tracks = [tmp_path / "01.flac", tmp_path / "02.flac"]
    for path in tracks:
        path.touch()
    monkeypatch.setattr(
        lidarr_integration, "_album_musicbrainz_tag_status", lambda paths: ((), ())
    )
    sleeps = []
    lidarr_integration._wait_for_musicbrainz_tags_or_delay(
        tracks, album_folder=tmp_path, sleep=sleeps.append, output_fn=lambda _line: None
    )
    assert sleeps == []


def test_musicbrainz_check_waits_exactly_six_seconds_if_any_track_is_missing(
    monkeypatch, tmp_path
):
    tracks = [tmp_path / "01.flac", tmp_path / "02.flac"]
    for path in tracks:
        path.touch()
    monkeypatch.setattr(
        lidarr_integration,
        "_album_musicbrainz_tag_status",
        lambda paths: (("02.flac",), ()),
    )
    sleeps = []
    logs = []
    lidarr_integration._wait_for_musicbrainz_tags_or_delay(
        tracks,
        album_folder=tmp_path,
        sleep=sleeps.append,
        output_fn=logs.append,
    )
    assert sleeps == [6.0]
    assert any("02.flac" in line for line in logs)


def test_musicbrainz_check_waits_if_track_tags_cannot_be_inspected(
    monkeypatch, tmp_path
):
    track = tmp_path / "01.flac"
    track.touch()
    monkeypatch.setattr(
        lidarr_integration,
        "_album_musicbrainz_tag_status",
        lambda paths: ((), ("01.flac",)),
    )
    sleeps = []
    lidarr_integration._wait_for_musicbrainz_tags_or_delay(
        [track],
        album_folder=tmp_path,
        sleep=sleeps.append,
        output_fn=lambda _line: None,
    )
    assert sleeps == [6.0]


def test_musicbrainz_fallback_wait_can_be_cancelled(monkeypatch, tmp_path):
    import threading

    track = tmp_path / "01.flac"
    track.touch()
    cancel = threading.Event()
    cancel.set()
    monkeypatch.setattr(
        lidarr_integration,
        "_album_musicbrainz_tag_status",
        lambda paths: (("01.flac",), ()),
    )
    try:
        lidarr_integration._wait_for_musicbrainz_tags_or_delay(
            [track],
            album_folder=tmp_path,
            sleep=lambda _seconds: None,
            output_fn=lambda _line: None,
            cancel_event=cancel,
        )
    except InterruptedError as error:
        assert "cancelled" in str(error).casefold()
    else:
        raise AssertionError("Expected cancelled readiness wait")


def test_process_imported_album_uses_musicbrainz_gate_then_shared_review(
    monkeypatch, tmp_path
):
    track = tmp_path / "01.m4a"
    track.touch()
    calls = []
    monkeypatch.setattr(
        lidarr_integration,
        "_wait_for_musicbrainz_tags_or_delay",
        lambda paths, **kwargs: calls.append("musicbrainz-check"),
    )
    monkeypatch.setattr(
        lidarr_integration,
        "review_album",
        lambda folder, **kwargs: (
            calls.append("review") or (None, CommandResult.SUCCESS)
        ),
    )
    result = lidarr_integration.process_imported_album(
        [track], interactive=True, output_fn=lambda _line: None
    )
    assert result is CommandResult.SUCCESS
    assert calls == ["musicbrainz-check", "review"]


def test_lidarr_event_uses_musicbrainz_gate_before_review(monkeypatch, tmp_path):
    track = tmp_path / "01.m4a"
    track.touch()
    calls = []
    monkeypatch.setattr(
        lidarr_integration,
        "_wait_for_musicbrainz_tags_or_delay",
        lambda paths, **kwargs: calls.append(("check", paths, kwargs["album_folder"])),
    )
    monkeypatch.setattr(
        lidarr_integration,
        "review_album",
        lambda folder, **kwargs: (
            calls.append(("review", folder, kwargs))
            or (None, CommandResult.NEEDS_REVIEW)
        ),
    )
    result = lidarr_integration.main(
        {
            "lidarr_eventtype": "AlbumDownload",
            "lidarr_addedtrackpaths": str(track),
        }
    )
    assert result == 3
    assert calls[0] == ("check", [track], tmp_path)
    assert calls[1][0] == "review"
    assert calls[1][2]["interactive"] is False


def test_album_musicbrainz_status_requires_a_tag_in_every_track(monkeypatch, tmp_path):
    import sys

    first, second = tmp_path / "01.flac", tmp_path / "02.flac"
    first.touch()
    second.touch()
    audio = {
        str(first): SimpleNamespace(
            tags={"TITLE": ["One"], "MUSICBRAINZ_TRACKID": ["id-1"]}
        ),
        str(second): SimpleNamespace(tags={"TITLE": ["Two"]}),
    }
    monkeypatch.setitem(
        sys.modules,
        "mutagen",
        SimpleNamespace(File=lambda path, easy=False: audio[str(path)]),
    )
    missing, unreadable = lidarr_integration._album_musicbrainz_tag_status(
        [first, second]
    )
    assert missing == ("02.flac",)
    assert unreadable == ()


def test_album_musicbrainz_status_accepts_any_musicbrainz_field_per_track(
    monkeypatch, tmp_path
):
    import sys

    first, second = tmp_path / "01.flac", tmp_path / "02.flac"
    first.touch()
    second.touch()
    audio = {
        str(first): SimpleNamespace(tags={"MUSICBRAINZ_TRACKID": ["id-1"]}),
        str(second): SimpleNamespace(tags={"MUSICBRAINZ_ALBUMID": ["id-2"]}),
    }
    monkeypatch.setitem(
        sys.modules,
        "mutagen",
        SimpleNamespace(File=lambda path, easy=False: audio[str(path)]),
    )
    missing, unreadable = lidarr_integration._album_musicbrainz_tag_status(
        [first, second]
    )
    assert missing == ()
    assert unreadable == ()


def test_album_musicbrainz_status_reports_unreadable_tracks(monkeypatch, tmp_path):
    import sys

    readable, unreadable = tmp_path / "01.flac", tmp_path / "02.flac"
    readable.touch()
    unreadable.touch()
    audio = {
        str(readable): SimpleNamespace(tags={"MUSICBRAINZ_ARTISTID": ["id-1"]}),
        str(unreadable): None,
    }
    monkeypatch.setitem(
        sys.modules,
        "mutagen",
        SimpleNamespace(File=lambda path, easy=False: audio[str(path)]),
    )
    missing, unreadable_names = lidarr_integration._album_musicbrainz_tag_status(
        [readable, unreadable]
    )
    assert missing == ()
    assert unreadable_names == ("02.flac",)


def test_album_musicbrainz_status_reports_tracks_without_any_musicbrainz_field(
    monkeypatch, tmp_path
):
    import sys

    tracks = [tmp_path / "01.flac", tmp_path / "02.flac"]
    audio = {
        str(path): SimpleNamespace(tags={"TITLE": ["Track"], "ARTIST": ["Artist"]})
        for path in tracks
    }
    monkeypatch.setitem(
        sys.modules,
        "mutagen",
        SimpleNamespace(File=lambda path, easy=False: audio[str(path)]),
    )
    missing, unreadable = lidarr_integration._album_musicbrainz_tag_status(tracks)
    assert missing == ("01.flac", "02.flac")
    assert unreadable == ()


def test_runtime_access_creates_and_removes_write_probe(monkeypatch, tmp_path):
    from novatag.store import dependencies

    monkeypatch.setattr(dependencies, "app_data_directory", lambda: tmp_path)
    lidarr_integration._test_runtime_access()
    assert list(tmp_path.iterdir()) == []
