from pathlib import Path
import json

import subprocess
from typing import ClassVar

import pytest

from novatag.command_result import CommandResult
from novatag.commands import review
from novatag.commands.tag import command as tag_command
from novatag.commands.tag.action import TagAction
from novatag.metadata import Album, Song
from novatag.store.album_search import (
    AlbumCandidate,
    CandidateScore,
    LocalAlbum,
    LocalTrack,
)
from novatag.store.audio_conversion import ConversionResult
from novatag.store.processing_state import ProcessingStateStore
from novatag.types import DiscNumber, TrackNumber
from novatag.store.dependencies import resolve_executable


def _sample_result(folder: Path):
    first_file = folder / "01 - old one.m4a"
    second_file = folder / "02 - old two.m4a"
    first_file.touch()
    second_file.touch()
    candidate = AlbumCandidate(
        collection_id=123,
        title="Example Album",
        artist="Example Artist",
        track_count=2,
        release_date="2024-01-01T00:00:00Z",
        country="US",
        url="https://music.apple.com/us/album/example/123",
        raw={},
    )
    score = CandidateScore(
        candidate,
        100.0,
        2,
        2,
        True,
        2,
        ("album title matches", "album artist matches", "2/2 track titles match"),
        True,
        True,
        2,
        True,
        True,
    )
    album = LocalAlbum(
        folder,
        "Example Artist",
        "Example Album",
        (
            LocalTrack("One Updated", 1, 1, 180000),
            LocalTrack("Two Updated", 1, 2, 200000),
        ),
        (first_file, second_file),
        2024,
    )
    return album, [score]


def _sample_songs():
    album = Album("Example Artist", "Copyright", "cover-url")
    return [
        Song(
            album=album,
            track_number=TrackNumber(1),
            track_total=2,
            disc_number=DiscNumber(1),
            disc_total=1,
            title="One Updated",
            artist="Example Artist",
            release_date="2024-01-01T00:00:00Z",
            genre="Electronic",
            album_name="Example Album",
            content_id=1001,
            collection_id=123,
            rating="notExplicit",
            media_kind="song",
            compilation=False,
        ),
        Song(
            album=album,
            track_number=TrackNumber(2),
            track_total=2,
            disc_number=DiscNumber(1),
            disc_total=1,
            title="Two Updated",
            artist="Example Artist",
            release_date="2024-01-01T00:00:00Z",
            genre="Electronic",
            album_name="Example Album",
            content_id=1002,
            collection_id=123,
            rating="notExplicit",
            media_kind="song",
            compilation=False,
        ),
    ]


def _raw_text_tags_for_song(
    song: Song,
    *,
    title: str | None = None,
    artist_values: list[str] | None = None,
    year: bool = True,
    genres: list[str] | None = None,
) -> dict[str, list[str]]:
    return {
        "\xa9nam": [title if title is not None else song.title],
        "\xa9ART": artist_values or song.artist_values or [song.artist],
        "\xa9alb": [song.album_name],
        "aART": song.album_artist_values or [song.album_artist],
        "cprt": [song.copyright],
        "----:com.apple.iTunes:ARTISTS": list(song.artists),
        "----:com.apple.iTunes:ALBUMARTISTS": list(song.album_artists),
        "----:com.apple.iTunes:MusicBrainz Artist Id": list(song.artist_ids),
        "----:com.apple.iTunes:MusicBrainz Album Artist Id": list(
            song.album_artist_ids
        ),
        **({"\xa9day": [song.release_year]} if year else {}),
        "\xa9gen": genres if genres is not None else list(song.genres),
    }


def _raw_atom_values_for_song(
    song: Song,
    *,
    artwork=None,
    rating_override: int | None = None,
) -> dict[str, list[tuple[int, bytes]]]:
    import struct

    rating = (
        rating_override
        if rating_override is not None
        else review.RATING_MAPPING[review.to_rating(song.rating)]
    )
    content_id = int(song.content_id)
    content_id_width = 4 if -(2**31) <= content_id <= (2**31 - 1) else 8
    content_id_payload = content_id.to_bytes(content_id_width, "big", signed=True)
    values = {
        "cpil": [(21, b"\x01" if song.compilation else b"\x00")],
        "cnID": [(21, content_id_payload)],
        "stik": [
            (
                21,
                int(
                    review.ITEM_KIND_MAPPING[review.to_item_kind(song.media_kind)]
                ).to_bytes(1, "big"),
            )
        ],
        "trkn": [
            (
                0,
                struct.pack(">4H", 0, int(song.track_number), int(song.track_total), 0),
            )
        ],
        "disk": [
            (
                0,
                struct.pack(">3H", 0, int(song.disc_number), int(song.disc_total)),
            )
        ],
        "rtng": [(21, int(rating).to_bytes(1, "big"))],
    }

    def text_entries(items: list[str]) -> list[tuple[int, bytes]]:
        return [(1, item.encode("utf-8")) for item in items]

    values.update(
        {
            "\xa9nam": text_entries([song.title]),
            "\xa9ART": text_entries(song.artist_values or [song.artist]),
            "\xa9alb": text_entries([song.album_name]),
            "aART": text_entries(song.album_artist_values or [song.album_artist]),
            "\xa9day": text_entries([song.release_year]),
            "cprt": text_entries([song.copyright]),
            "\xa9gen": text_entries(review.genre_values(song.genres or song.genre)),
        }
    )
    for field_name, items in (
        ("ARTISTS", song.artists),
        ("ALBUMARTISTS", song.album_artists),
        ("MusicBrainz Artist Id", song.artist_ids),
        ("MusicBrainz Album Artist Id", song.album_artist_ids),
    ):
        if items:
            values[f"----:com.apple.iTunes:{field_name}"] = text_entries(items)
    for field_name, item in (
        ("ORIGINALDATE", song.album.original_release_date),
        ("ORIGINALYEAR", song.album.original_release_year),
    ):
        if item:
            values[f"----:com.apple.iTunes:{field_name}"] = text_entries([item])
    if artwork is not None:
        cover_type = 13 if artwork.mimetype.value == "image/jpeg" else 14
        values["covr"] = [(cover_type, artwork.content)]
    return values


def _raw_atom_atoms_for_song(
    song: Song,
    *,
    artwork=None,
    rating_override: int | None = None,
) -> dict[str, list[list[tuple[int, bytes]]]]:
    return {
        key: [entries]
        for key, entries in _raw_atom_values_for_song(
            song, artwork=artwork, rating_override=rating_override
        ).items()
    }


class FakeTagAction:
    applied_files: ClassVar[list[Path]] = []

    def __init__(
        self,
        *,
        file,
        song,
        should_backup,
        artwork,
        disc_number,
        track_number,
    ):
        self.file = file
        self.song = song
        self.should_backup = should_backup
        self.artwork = artwork
        self.disc_number = disc_number
        self.track_number = track_number
        self.disc = disc_number
        self.track = track_number
        self.successful = None
        self.result = None

    def apply(self):
        self.applied_files.append(self.file)
        self.successful = True


def _mock_finalizer(monkeypatch):
    FakeTagAction.applied_files = []
    monkeypatch.setattr(review, "to_songs", lambda source: _sample_songs())
    monkeypatch.setattr(review, "to_artwork", lambda songs, size, **kwargs: None)
    monkeypatch.setattr(
        review, "enrich_songs_with_musicbrainz", lambda songs, files: None
    )
    monkeypatch.setattr(review, "MP4", lambda path: type("FakeMP4", (), {"tags": {}})())
    monkeypatch.setattr(
        review, "FLAC", lambda path: type("FakeFLAC", (), {"tags": {}})()
    )
    monkeypatch.setattr(review, "TagAction", FakeTagAction)
    monkeypatch.setattr(
        review,
        "_verify_mp4_metadata",
        lambda action: {
            "title": [action.song.title],
            "artist": action.song.artist_values or [action.song.artist],
            "year": [action.song.release_year],
            "genre": action.song.genres or [action.song.genre],
        },
    )
    monkeypatch.setattr(review, "create_animated_cover", lambda *args, **kwargs: None)


def test_review_album_automatically_selects_and_finalizes_a_confident_match(
    monkeypatch, tmp_path
):
    album, ranked = _sample_result(tmp_path)
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)
    output = []
    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("unexpected prompt")),
        output_fn=output.append,
    )
    assert result is CommandResult.SUCCESS
    assert selected is not None
    assert selected.candidate.collection_id == 123
    assert any("selected automatically" in line for line in output)
    assert (tmp_path / "01 - One Updated.m4a").is_file()
    assert (tmp_path / "02 - Two Updated.m4a").is_file()
    assert any("Album finalization complete" in line for line in output)
    assert not list(tmp_path.parent.glob(".novatag-*"))


def test_review_album_cancel_does_not_select_when_match_is_ambiguous(
    monkeypatch, tmp_path
):
    album, ranked = _sample_result(tmp_path)
    ranked[0] = CandidateScore(
        ranked[0].candidate,
        70.0,
        2,
        2,
        False,
        0,
        ("ambiguous evidence",),
        False,
        None,
        2,
        True,
        True,
    )
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    answers = iter(["0"])
    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: next(answers),
        output_fn=lambda _: None,
    )
    assert selected is None
    assert result is CommandResult.SUCCESS
    assert (tmp_path / "01 - old one.m4a").is_file()


def test_review_album_uses_manual_choice_only_when_match_is_ambiguous(
    monkeypatch, tmp_path
):
    album, ranked = _sample_result(tmp_path)
    ranked[0] = CandidateScore(
        ranked[0].candidate,
        70.0,
        2,
        2,
        False,
        0,
        ("album artist differs",),
        False,
        None,
        2,
        True,
        True,
    )
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)
    answers = iter(["1"])
    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: next(answers),
        output_fn=lambda _: None,
    )
    assert selected is not None
    assert selected.candidate.collection_id == 123
    assert result is CommandResult.SUCCESS
    assert (tmp_path / "01 - One Updated.m4a").is_file()


def test_filename_collision_is_detected_before_metadata_writes(monkeypatch, tmp_path):
    album, ranked = _sample_result(tmp_path)
    collision = tmp_path / "01 - One Updated.m4a"
    collision.touch()
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)
    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("unexpected prompt")),
        output_fn=lambda _: None,
    )
    assert selected is None
    assert result is CommandResult.FAIL
    assert FakeTagAction.applied_files == []
    assert (tmp_path / "01 - old one.m4a").is_file()


def test_multi_disc_filename_uses_disc_prefix_and_two_digit_track_number(tmp_path):
    song = _sample_songs()[0]
    song.disc_number = DiscNumber(2)
    song.disc_total = 2
    song.track_number = TrackNumber(1)
    action = TagAction(
        file=tmp_path / "old.m4a",
        song=song,
        should_backup=False,
        artwork=None,
    )
    assert review._final_filename(action).name == "2-01 - One Updated.m4a"


def test_filename_title_sanitization_preserves_unicode():
    assert (
        review._safe_filename_title("Beyoncé / Live: 2024?") == "Beyoncé _ Live_ 2024_"
    )


def _flac_result(folder: Path):
    album, ranked = _sample_result(folder)
    flac_files = tuple(path.with_suffix(".flac") for path in album.audio_files)
    for old_path, flac_path in zip(album.audio_files, flac_files, strict=True):
        old_path.rename(flac_path)
    return (
        LocalAlbum(
            album.path,
            album.artist,
            album.album,
            album.tracks,
            flac_files,
            album.year,
        ),
        ranked,
    )


def test_review_album_converts_flac_before_tagging_and_renaming(monkeypatch, tmp_path):
    album, ranked = _flac_result(tmp_path)
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)
    enriched_files = []
    monkeypatch.setattr(
        review,
        "enrich_songs_with_musicbrainz",
        lambda songs, files: enriched_files.extend(files),
    )

    def converter(files):
        results = []
        for source in files:
            output = source.with_suffix(".m4a")
            output.touch()
            source.unlink()
            results.append(ConversionResult(source, output, 180.0, 44100, 2))
        return results

    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("unexpected prompt")),
        output_fn=lambda _: None,
        converter=converter,
    )
    assert result is CommandResult.SUCCESS
    assert selected is not None
    assert len(enriched_files) == 2
    assert all(path.suffix == ".flac" for path in enriched_files)
    assert not any(path.exists() for path in album.audio_files)
    assert (tmp_path / "01 - One Updated.m4a").is_file()
    assert (tmp_path / "02 - Two Updated.m4a").is_file()
    assert all(path.suffix == ".m4a" for path in FakeTagAction.applied_files)


def test_review_album_conversion_failure_keeps_flac_sources_and_skips_tagging(
    monkeypatch, tmp_path
):
    album, ranked = _flac_result(tmp_path)
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)

    def fail_conversion(files):
        raise RuntimeError("simulated conversion failure")

    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("unexpected prompt")),
        output_fn=lambda _: None,
        converter=fail_conversion,
    )
    assert selected is None
    assert result is CommandResult.FAIL
    assert all(path.exists() for path in album.audio_files)
    assert FakeTagAction.applied_files == []


def test_review_album_rejects_lookup_for_different_collection_id(monkeypatch, tmp_path):
    album, ranked = _sample_result(tmp_path)
    songs = _sample_songs()
    for song in songs:
        song.collection_id = 999
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)
    monkeypatch.setattr(review, "to_songs", lambda source: songs)
    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("unexpected prompt")),
        output_fn=lambda _: None,
    )
    assert selected is None
    assert result is CommandResult.FAIL
    assert FakeTagAction.applied_files == []
    assert (tmp_path / "01 - old one.m4a").is_file()


def test_non_interactive_review_returns_needs_review_without_prompt(
    monkeypatch, tmp_path
):
    album, ranked = _sample_result(tmp_path)
    ranked[0] = CandidateScore(
        ranked[0].candidate,
        70.0,
        2,
        2,
        False,
        0,
        ("ambiguous evidence",),
        False,
        None,
        2,
        True,
        True,
    )
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    output = []
    selected, result = review.review_album(
        tmp_path,
        interactive=False,
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("must not prompt")),
        output_fn=output.append,
    )
    assert selected is None
    assert result is CommandResult.NEEDS_REVIEW
    assert any("Manual edition review is required" in line for line in output)
    assert (tmp_path / "01 - old one.m4a").is_file()


def test_manual_approval_is_reused_after_failure_and_completion_is_idempotent(
    monkeypatch, tmp_path
):
    album, ranked = _sample_result(tmp_path)
    ranked[0] = CandidateScore(
        ranked[0].candidate,
        70.0,
        2,
        2,
        False,
        0,
        ("ambiguous evidence",),
        False,
        None,
        2,
        True,
        True,
    )
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    monkeypatch.setattr(review, "inspect_local_album", lambda folder: album)
    _mock_finalizer(monkeypatch)
    store = ProcessingStateStore(tmp_path / "state.sqlite3")

    class FailingTagAction(FakeTagAction):
        def apply(self):
            raise RuntimeError("simulated metadata failure")

    monkeypatch.setattr(review, "TagAction", FailingTagAction)
    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: "1",
        state_store=store,
        output_fn=lambda _: None,
    )
    assert selected is None
    assert result is CommandResult.FAIL
    assert store.approved_candidate_id(album, "us") == 123

    monkeypatch.setattr(review, "TagAction", FakeTagAction)
    output = []
    selected, result = review.review_album(
        tmp_path,
        interactive=False,
        state_store=store,
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("must not prompt")),
        output_fn=output.append,
    )
    assert selected is not None
    assert selected.candidate.collection_id == 123
    assert result is CommandResult.SUCCESS
    assert any("previously approved edition" in line for line in output)
    assert store.is_completed(album, "us")
    assert store.approved_candidate_id(album, "us") == 123

    monkeypatch.setattr(
        review,
        "discover_album_editions",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("completed album should not be rediscovered")
        ),
    )
    output.clear()
    selected, result = review.review_album(
        tmp_path,
        interactive=False,
        state_store=store,
        output_fn=output.append,
    )
    assert selected is None
    assert result is CommandResult.SUCCESS
    assert any("already finalized" in line for line in output)

    # The first run renamed the files. A real discovery pass inspects those
    # current paths, rather than reusing the stale pre-rename fixture paths.
    album = LocalAlbum(
        tmp_path,
        "Example Artist",
        "Example Album",
        album.tracks,
        (tmp_path / "01 - One Updated.m4a", tmp_path / "02 - Two Updated.m4a"),
        2024,
    )
    monkeypatch.setattr(review, "inspect_local_album", lambda folder: album)
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)
    output.clear()
    selected, result = review.review_album(
        tmp_path,
        interactive=True,
        state_store=store,
        force=True,
        input_fn=lambda _: (_ for _ in ()).throw(
            AssertionError("saved approval should avoid prompting")
        ),
        select_candidate_fn=lambda _: (_ for _ in ()).throw(
            AssertionError("saved approval should avoid GUI selection")
        ),
        output_fn=output.append,
    )
    assert selected is not None
    assert result is CommandResult.SUCCESS
    assert not any("already finalized" in line for line in output)


def test_review_album_uses_gui_candidate_selector_when_ambiguous(monkeypatch, tmp_path):
    album, ranked = _sample_result(tmp_path)
    ranked[0] = CandidateScore(
        ranked[0].candidate,
        70.0,
        2,
        2,
        False,
        0,
        ("ambiguous evidence",),
        False,
        None,
        2,
        True,
        True,
    )
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)
    choices = []

    def choose(candidates):
        choices.extend(candidates)
        return 1

    selected, result = review.review_album(
        tmp_path,
        select_candidate_fn=choose,
        input_fn=lambda _: (_ for _ in ()).throw(
            AssertionError("GUI selector should be used")
        ),
        output_fn=lambda _: None,
    )
    assert result is CommandResult.SUCCESS
    assert selected is not None
    assert len(choices) == 1


def test_review_album_accepts_manual_url_when_search_finds_no_candidates(
    monkeypatch, tmp_path
):
    album, ranked = _sample_result(tmp_path)
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, [])
    )
    _mock_finalizer(monkeypatch)
    monkeypatch.setattr(
        review, "lookup_album_candidate_url", lambda url, local, country: ranked[0]
    )

    selected, result = review.review_album(
        tmp_path,
        select_candidate_fn=lambda candidates: (
            "https://music.apple.com/us/album/example/123"
        ),
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("unexpected prompt")),
        output_fn=lambda _: None,
    )

    assert result is CommandResult.SUCCESS
    assert selected is not None
    assert selected.candidate.collection_id == 123
    assert (tmp_path / "01 - One Updated.m4a").is_file()


def test_artist_tag_policy_expands_single_lead_artist_from_structured_credits():
    songs = _sample_songs()
    songs[0].artists = ["Chase & Status", "Suku", "Suku"]
    songs[0].artist = "Chase & Status"
    songs[0].album.album_artist = "Chase & Status"
    songs[0].artist_ids = ["chase-id", "guest-id", "guest-id"]
    songs[0].album.album_artists = ["Chase & Status", "Chase & Status"]
    songs[0].album.album_artist_ids = ["album-id", "album-id"]
    output = []

    changed = review._apply_artist_tag_policy(songs, output.append)

    assert changed == 1
    assert songs[0].artist == "Chase & Status"
    assert songs[0].artist_values == ["Chase & Status", "Suku"]
    assert songs[0].artists == ["Chase & Status", "Suku"]
    assert songs[0].artist_ids == ["chase-id", "guest-id"]
    assert songs[0].album.album_artists == ["Chase & Status"]
    assert songs[0].album.album_artist_ids == ["album-id"]
    assert songs[1].artist == "Example Artist"


def test_artist_tag_policy_preserves_complete_composite_display_when_contributors_are_individual():
    songs = _sample_songs()
    songs[0].artist = "Artist A & Artist B"
    songs[0].artists = ["Artist A", "Artist B"]

    changed = review._apply_artist_tag_policy(songs, lambda _: None)

    assert changed == 0
    assert songs[0].artist == "Artist A & Artist B"
    assert songs[0].artist_values == ["Artist A & Artist B"]
    assert songs[0].artists == ["Artist A", "Artist B"]


def test_artist_tag_policy_expands_partial_composite_and_includes_all_contributors():
    songs = _sample_songs()
    songs[0].artist = "Sustance & Visages"
    songs[0].artists = ["Sustance", "Visages", "Phoebe Freya"]
    songs[0].artist_ids = ["sustance-id", "visages-id", "phoebe-freya-id"]
    songs[0].album.album_artist = "Sustance"
    songs[0].album.album_artists = ["Sustance"]
    output = []

    changed = review._apply_artist_tag_policy(songs, output.append)

    assert changed == 1
    assert songs[0].artist_values == ["Sustance", "Visages", "Phoebe Freya"]
    assert songs[0].artists == ["Sustance", "Visages", "Phoebe Freya"]
    assert songs[0].artist_ids == ["sustance-id", "visages-id", "phoebe-freya-id"]
    assert songs[0].album.album_artists == ["Sustance"]
    assert any("expanded ARTIST credits" in line for line in output)


def test_artist_tag_policy_preserves_partial_musicbrainz_ids_when_adding_title_credit():
    songs = _sample_songs()
    songs[0].title = "Track (feat. Extra Artist)"
    songs[0].artist = "Lead Artist"
    songs[0].artists = ["Lead Artist", "Catalogue Guest"]
    songs[0].artist_ids = ["lead-mbid", "guest-mbid"]
    songs[0].album.album_artists = ["Album Artist", "Additional Album Artist"]
    songs[0].album.album_artist_ids = ["album-mbid"]

    changed = review._apply_artist_tag_policy(songs, lambda _: None)

    assert changed == 1
    assert songs[0].artist_values == ["Lead Artist", "Catalogue Guest", "Extra Artist"]
    assert songs[0].artists == ["Lead Artist", "Catalogue Guest", "Extra Artist"]
    # No ID is fabricated for the title-only artist, and existing IDs are not
    # deduplicated or shifted when their list is shorter than the contributor list.
    assert songs[0].artist_ids == ["lead-mbid", "guest-mbid"]
    assert songs[0].album.album_artists == ["Album Artist", "Additional Album Artist"]
    assert songs[0].album.album_artist_ids == ["album-mbid"]


def test_artist_tag_policy_does_not_split_ampersand_inside_an_artist_name():
    songs = _sample_songs()
    songs[0].artist = "Chase & Status feat. Suku"
    songs[0].artists = ["Chase & Status", "Suku"]
    songs[0].artist_ids = ["chase-status-id", "suku-id"]

    changed = review._apply_artist_tag_policy(songs, lambda _: None)

    assert changed == 0
    assert songs[0].artist_values == ["Chase & Status feat. Suku"]
    assert songs[0].artists == ["Chase & Status", "Suku"]


def test_artist_tag_policy_rejects_display_credit_not_matching_known_artist_names():
    songs = _sample_songs()
    songs[0].artist = "Sustance & Unknown Artist"
    songs[0].artists = ["Sustance", "Visages", "Phoebe Freya"]

    with pytest.raises(ValueError, match="cannot be confidently reconciled"):
        review._apply_artist_tag_policy(songs, lambda _: None)

    assert songs[0].artist_values == []


def test_artist_tag_policy_rejects_ambiguous_partial_composite_credit():
    songs = _sample_songs()
    songs[0].artist = "Artist A feat. Guest C"
    songs[0].artists = ["Artist A", "Artist B"]

    with pytest.raises(ValueError, match="cannot be confidently reconciled"):
        review._apply_artist_tag_policy(songs, lambda _: None)

    assert songs[0].artist == "Artist A feat. Guest C"
    assert songs[0].artist_values == []


def test_artist_tag_policy_preserves_same_name_distinct_identities_in_composite():
    songs = _sample_songs()
    songs[0].artist = "Twin Artist & Twin Artist"
    songs[0].artists = ["Twin Artist", "Twin Artist"]
    songs[0].artist_ids = ["mbid-one", "mbid-two"]

    changed = review._apply_artist_tag_policy(songs, lambda _: None)

    assert changed == 0
    assert songs[0].artists == ["Twin Artist", "Twin Artist"]
    assert songs[0].artist_ids == ["mbid-one", "mbid-two"]
    assert songs[0].artist == "Twin Artist & Twin Artist"
    assert songs[0].artist_values == ["Twin Artist & Twin Artist"]


def test_artist_tag_policy_rejects_ambiguous_same_name_lead_credit():
    songs = _sample_songs()
    songs[0].artist = "Twin Artist"
    songs[0].artists = ["Twin Artist", "Twin Artist"]
    songs[0].artist_ids = ["mbid-one", "mbid-two"]

    with pytest.raises(ValueError, match="multiple distinct artist identities"):
        review._apply_artist_tag_policy(songs, lambda _: None)


def test_artist_tag_verification_requires_identical_ordered_contributor_lists():
    song = _sample_songs()[0]
    song.artist = "Lead Artist"
    song.artist_values = ["Lead Artist", "Guest Artist"]
    song.artists = ["Lead Artist", "Guest Artist"]
    review._validate_artist_contributor_values(song)

    song.artist_values = ["Lead Artist"]
    with pytest.raises(ValueError, match="contributor values differ"):
        review._validate_artist_contributor_values(song)

    song.artist_values = ["Lead Artist", "Guest Artist"]
    song.artists = ["Guest Artist", "Lead Artist"]
    with pytest.raises(ValueError, match="contributor values differ"):
        review._validate_artist_contributor_values(song)


def test_mp4_metadata_readback_verifies_title_artists_advisory_and_artwork(
    monkeypatch, tmp_path
):
    from novatag.metadata import Artwork
    from novatag.mime_type import MimeType

    song = _sample_songs()[0]
    song.artists = ["Example Artist", "Guest Artist"]
    song.artist = "Example Artist"
    song.artist_values = ["Example Artist", "Guest Artist"]
    song.album.album_artists = ["Example Artist"]
    song.rating = "explicit"
    artwork = Artwork(content=b"cover-image", mimetype=MimeType.JPEG)
    action = TagAction(
        file=tmp_path / "01 - One Updated.m4a",
        song=song,
        should_backup=False,
        artwork=artwork,
    )
    action.file.touch()

    class FakeMP4:
        tags: ClassVar[dict] = {
            "\xa9nam": [song.title],
            "\xa9ART": song.artist_values or [song.artist],
            "\xa9alb": [song.album_name],
            "aART": [song.album_artist],
            "----:com.apple.iTunes:ARTISTS": [
                b"Example Artist",
                b"Guest Artist",
            ],
            "----:com.apple.iTunes:ALBUMARTISTS": [b"Example Artist"],
            "trkn": [(1, 2)],
            "disk": [(1, 1)],
            "rtng": [1],
            "\xa9day": [song.release_year],
            "\xa9gen": list(song.genres),
            "cprt": [song.copyright],
            "cpil": song.compilation,
            "cnID": [song.content_id],
            "stik": [1],
            "covr": [b"cover-image"],
        }

    monkeypatch.setattr(review, "MP4", lambda path: FakeMP4())
    monkeypatch.setattr(
        review,
        "read_item_list_text_values",
        lambda path: _raw_text_tags_for_song(song),
    )
    monkeypatch.setattr(
        review,
        "read_item_list_data_atoms",
        lambda path: _raw_atom_atoms_for_song(song, artwork=artwork),
    )

    review._verify_mp4_metadata(action)


def test_mp4_metadata_readback_fails_when_title_or_advisory_is_wrong(
    monkeypatch, tmp_path
):
    song = _sample_songs()[0]
    action = TagAction(
        file=tmp_path / "01 - One Updated.m4a",
        song=song,
        should_backup=False,
        artwork=None,
    )
    action.file.touch()

    class FakeMP4:
        tags: ClassVar[dict] = {
            "\xa9nam": ["Old title"],
            "\xa9ART": [song.artist],
            "\xa9alb": [song.album_name],
            "aART": [song.album_artist],
            "----:com.apple.iTunes:ARTISTS": [b"Example Artist"],
            "----:com.apple.iTunes:ALBUMARTISTS": [b"Example Artist"],
            "trkn": [(1, 2)],
            "disk": [(1, 1)],
            "rtng": [1],
            "\xa9day": [song.release_year],
            "\xa9gen": list(song.genres),
            "cprt": [song.copyright],
            "cpil": song.compilation,
            "cnID": [song.content_id],
            "stik": [1],
        }

    monkeypatch.setattr(review, "MP4", lambda path: FakeMP4())
    monkeypatch.setattr(
        review,
        "read_item_list_text_values",
        lambda path: _raw_text_tags_for_song(song, title="Old title"),
    )
    monkeypatch.setattr(
        review,
        "read_item_list_data_atoms",
        lambda path: _raw_atom_atoms_for_song(song, rating_override=1),
    )

    with pytest.raises(ValueError, match="rtng"):
        review._verify_mp4_metadata(action)


def test_mp4_metadata_readback_verifies_release_genre_and_large_catalogue_id(
    monkeypatch, tmp_path
):
    song = _sample_songs()[0]
    song.content_id = 6_836_912_103
    song.genres = ["Electronic", "Drum & Bass"]
    song.artist_ids = ["artist-id-1", "artist-id-2"]
    song.album.album_artist_ids = ["album-artist-id"]
    action = TagAction(
        file=tmp_path / "01 - One Updated.m4a",
        song=song,
        should_backup=False,
        artwork=None,
    )
    action.file.touch()

    class FakeMP4:
        tags: ClassVar[dict] = {
            "\xa9nam": [song.title],
            "\xa9ART": [song.artist],
            "\xa9alb": [song.album_name],
            "aART": [song.album_artist],
            "----:com.apple.iTunes:ARTISTS": [b"Example Artist"],
            "----:com.apple.iTunes:ALBUMARTISTS": [b"Example Artist"],
            "----:com.apple.iTunes:MusicBrainz Artist Id": [
                b"artist-id-1",
                b"artist-id-2",
            ],
            "----:com.apple.iTunes:MusicBrainz Album Artist Id": [b"album-artist-id"],
            "\xa9day": [song.release_year],
            "\xa9gen": ["Electronic", "Drum & Bass"],
            "cprt": [song.copyright],
            "cpil": song.compilation,
            "cnID": [song.content_id],
            "stik": [1],
            "trkn": [(1, 2)],
            "disk": [(1, 1)],
            "rtng": [0],
        }

    monkeypatch.setattr(review, "MP4", lambda path: FakeMP4())
    monkeypatch.setattr(
        review,
        "read_item_list_text_values",
        lambda path: _raw_text_tags_for_song(song),
    )
    monkeypatch.setattr(
        review,
        "read_item_list_data_atoms",
        lambda path: _raw_atom_atoms_for_song(song),
    )

    review._verify_mp4_metadata(action)


def test_to_artwork_does_not_fall_back_to_webpage_preview_when_catalogue_artwork_missing(
    monkeypatch,
):
    song = _sample_songs()[0]
    song.album.artwork_url = ""
    monkeypatch.setattr(
        tag_command,
        "download_artwork",
        lambda url: (_ for _ in ()).throw(
            AssertionError("Webpage preview art must not be downloaded")
        ),
    )

    assert tag_command.to_artwork([song], 600) is None


def test_to_artwork_uses_square_catalogue_image_instead_of_page_preview(monkeypatch):
    from novatag.mime_type import MimeType

    song = _sample_songs()[0]
    song.album.artwork_url = (
        "https://is1-ssl.mzstatic.com/image/thumb/Music/100x100bb.jpg"
    )
    requested = []
    monkeypatch.setattr(
        tag_command,
        "download_artwork",
        lambda url: (requested.append(url) or b"square-catalogue", MimeType.JPEG),
    )

    artwork = tag_command.to_artwork([song], 600)

    assert requested == ["https://is1-ssl.mzstatic.com/image/thumb/Music/600x600bb.jpg"]
    assert artwork is not None
    assert artwork.content == b"square-catalogue"


def test_preserve_existing_artist_values_and_ids_when_enrichment_is_unavailable(
    monkeypatch, tmp_path
):
    song = _sample_songs()[0]
    song.title = "Shut Up (feat. Suku)"
    song.artist = "Chase & Status"
    song.artists = ["Chase & Status"]
    song.artist_ids = []
    song.album.album_artists = ["Chase & Status"]
    song.album.album_artist_ids = []
    audio_file = tmp_path / "01 - Shut Up.m4a"
    audio_file.touch()

    class FakeMP4:
        tags: ClassVar[dict] = {
            "\xa9ART": ["Chase & Status feat. Suku"],
            "----:com.apple.iTunes:ARTISTS": [
                b"Chase & Status",
                b"Suku",
            ],
            "----:com.apple.iTunes:MusicBrainz Artist Id": [
                b"artist-chase-status",
                b"artist-suku",
            ],
            "aART": ["Chase & Status"],
            "----:com.apple.iTunes:ALBUMARTISTS": [b"Chase & Status"],
            "----:com.apple.iTunes:MusicBrainz Album Artist Id": [b"album-artist-id"],
            "----:com.apple.iTunes:OriginalDate": [b"2019-05-31"],
            "----:com.apple.iTunes:OriginalYear": [b"2019"],
        }

    monkeypatch.setattr(review, "MP4", lambda path: FakeMP4())

    review._preserve_existing_artist_metadata([song], (audio_file,))

    assert song.artist == "Chase & Status feat. Suku"
    assert song.artists == ["Chase & Status", "Suku"]
    assert song.artist_ids == ["artist-chase-status", "artist-suku"]
    assert song.album.album_artists == ["Chase & Status"]
    assert song.album.album_artist_ids == ["album-artist-id"]
    assert song.album.original_release_date == "2019-05-31"
    assert song.album.original_release_year == "2019"
    assert song.release_year == "2019"


def test_preserve_existing_multi_value_artist_as_structured_fallback(
    monkeypatch, tmp_path
):
    song = _sample_songs()[0]
    song.artist = "Lead Artist"
    song.artists = ["Lead Artist"]
    song.artist_ids = []
    audio_file = tmp_path / "01 - Track.m4a"
    audio_file.touch()

    class FakeMP4:
        tags: ClassVar[dict] = {
            "\xa9ART": ["Lead Artist", "Guest Artist"],
            "aART": ["Album Artist"],
        }

    monkeypatch.setattr(review, "MP4", lambda path: FakeMP4())

    review._preserve_existing_artist_metadata([song], (audio_file,))

    assert song.artists == ["Lead Artist", "Guest Artist"]
    assert song.artist == "Lead Artist"


def test_preserve_existing_original_date_refuses_conflicting_album_years(
    monkeypatch, tmp_path
):
    class FakeMP4:
        def __init__(self, path):
            year = b"2019-05-31" if path.name.startswith("one") else b"2020-01-01"
            self.tags = {"----:com.apple.iTunes:OriginalDate": [year]}

    monkeypatch.setattr(review, "MP4", FakeMP4)
    songs = _sample_songs()
    files = (tmp_path / "one.m4a", tmp_path / "two.m4a")

    with pytest.raises(ValueError, match="conflicting ORIGINALDATE"):
        review._preserve_existing_artist_metadata(songs, files)


def test_original_date_and_original_year_must_agree(monkeypatch, tmp_path):
    class FakeMP4:
        def __init__(self):
            self.tags = {
                "----:com.apple.iTunes:OriginalDate": [b"2019-05-31"],
                "----:com.apple.iTunes:OriginalYear": [b"2020"],
            }

    monkeypatch.setattr(review, "MP4", lambda path: FakeMP4())
    song = _sample_songs()[0]

    with pytest.raises(ValueError, match="conflicts with ORIGINALYEAR"):
        review._preserve_existing_artist_metadata(
            [song], (tmp_path / "01 - Track.m4a",)
        )


def test_unmatched_composite_display_with_one_structured_artist_is_rejected():
    song = _sample_songs()[0]
    song.title = "Example Track"
    song.artist = "Lead Artist feat. Guest Artist"
    song.artists = ["Lead Artist"]

    with pytest.raises(ValueError, match="cannot reconcile the credit safely"):
        review._validate_artist_credits([song])


def test_featured_track_title_supplies_missing_individual_artist_identity():
    song = _sample_songs()[0]
    song.title = "Shut Up (feat. Suku)"
    song.artist = "Chase & Status"
    song.artists = ["Chase & Status"]

    review._validate_artist_credits([song])
    changed = review._apply_artist_tag_policy([song], lambda _: None)
    assert changed == 1
    assert song.artists == ["Chase & Status", "Suku"]
    assert song.artist_values == ["Chase & Status", "Suku"]


def test_artist_credit_failure_names_the_source_track():
    song = _sample_songs()[0]
    song.title = "Shut Up"
    song.artist = "Chase & Status feat. Suku"
    song.artists = ["Chase & Status"]

    with pytest.raises(ValueError, match=r"Track 1 \(03 - Shut Up\.flac\)"):
        review._validate_artist_credits([song], [Path("03 - Shut Up.flac")])


def test_featured_track_with_structured_individual_artists_is_accepted():
    song = _sample_songs()[0]
    song.title = "Shut Up (feat. Suku)"
    song.artist = "Chase & Status feat. Suku"
    song.artists = ["Chase & Status", "Suku"]

    review._validate_artist_credits([song])


def test_review_album_appends_title_derived_featured_artist_before_writing(
    monkeypatch, tmp_path
):
    album, ranked = _sample_result(tmp_path)
    songs = _sample_songs()
    songs[0].title = "One Updated (feat. Guest Artist)"
    songs[0].artist = "Example Artist"
    songs[0].artists = ["Example Artist"]
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)
    monkeypatch.setattr(review, "to_songs", lambda source: songs)
    output = []

    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("unexpected prompt")),
        output_fn=output.append,
    )

    assert selected is not None
    assert result is CommandResult.SUCCESS
    assert FakeTagAction.applied_files
    assert songs[0].artists == ["Example Artist", "Guest Artist"]
    assert songs[0].artist_values == ["Example Artist", "Guest Artist"]
    # Successful review finalizes filenames from the updated Apple Music titles.
    assert (tmp_path / "01 - One Updated (feat. Guest Artist).m4a").is_file()
    assert not (tmp_path / "01 - old one.m4a").exists()
    assert not any("Artist metadata safety check failed" in line for line in output)


def test_preserve_existing_flac_artist_values_and_ids(monkeypatch, tmp_path):
    song = _sample_songs()[0]
    song.artist = "Lead Artist"
    song.artists = ["Lead Artist"]
    song.artist_ids = []
    audio_file = tmp_path / "01 - Track.flac"
    audio_file.touch()

    class FakeFLAC:
        tags: ClassVar[dict] = {
            "ARTIST": ["Lead Artist feat. Guest Artist"],
            "ARTISTS": ["Lead Artist", "Guest Artist"],
            "MUSICBRAINZ_ARTISTID": ["lead-id", "guest-id"],
            "ALBUMARTIST": ["Album Artist"],
            "ALBUMARTISTS": ["Album Artist"],
            "MUSICBRAINZ_ALBUMARTISTID": ["album-id"],
        }

    monkeypatch.setattr(review, "FLAC", lambda path: FakeFLAC())

    review._preserve_existing_artist_metadata([song], (audio_file,))

    assert song.artist == "Lead Artist feat. Guest Artist"
    assert song.artists == ["Lead Artist", "Guest Artist"]
    assert song.artist_ids == ["lead-id", "guest-id"]
    assert song.album.album_artist_ids == ["album-id"]


def test_review_album_creates_animated_sidecar_after_successful_tagging(
    monkeypatch, tmp_path
):
    album, ranked = _sample_result(tmp_path)
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)
    calls = []
    sidecar = tmp_path / "cover-animated.webp"
    original_video = tmp_path / "cover-animated-original.mp4"

    def create_sidecar(album_id, storefront, folder, progress_fn=None):
        calls.append((album_id, storefront, folder))
        sidecar.write_bytes(b"animated image")
        original_video.write_bytes(b"original video")
        return sidecar

    monkeypatch.setattr(review, "create_animated_cover", create_sidecar)
    output = []
    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("unexpected prompt")),
        output_fn=output.append,
    )

    assert result is CommandResult.SUCCESS
    assert selected is not None
    assert calls == [(123, "us", tmp_path)]
    assert sidecar.read_bytes() == b"animated image"
    assert original_video.is_file()
    assert any("Animated artwork sidecar ready" in line for line in output)
    assert any("Original animated cover video retained" in line for line in output)


def test_apple_music_storefront_comes_from_selected_album_url():
    assert (
        review._apple_music_storefront(
            "https://music.apple.com/fr/album/example/123", "us"
        )
        == "fr"
    )
    assert review._apple_music_storefront("https://example.com/album/123", "us") == "us"


def test_animated_artwork_failure_does_not_fail_album_finalization(
    monkeypatch, tmp_path
):
    album, ranked = _sample_result(tmp_path)
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)

    def fail_motion_artwork(*args, **kwargs):
        (tmp_path / "cover-animated-original.mp4").write_bytes(b"original video")
        raise RuntimeError("WebP conversion timed out")

    monkeypatch.setattr(review, "create_animated_cover", fail_motion_artwork)
    output = []
    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("unexpected prompt")),
        output_fn=output.append,
    )

    assert result is CommandResult.SUCCESS
    assert selected is not None
    assert (tmp_path / "01 - One Updated.m4a").is_file()
    assert any("static embedded cover remains available" in line for line in output)
    assert (tmp_path / "cover-animated-original.mp4").is_file()
    assert any("Original animated cover video retained" in line for line in output)


def test_preserve_existing_richer_genres_when_apple_has_only_primary_genre(
    monkeypatch, tmp_path
):
    song = _sample_songs()[0]
    song.genre = "Dance"
    song.genres = ["Dance"]
    audio_file = tmp_path / "01 - Track.m4a"
    audio_file.touch()

    class FakeMP4:
        tags: ClassVar[dict] = {
            "\xa9gen": ["Drum And Bass; Electronic"],
        }

    monkeypatch.setattr(review, "MP4", lambda path: FakeMP4())

    review._preserve_existing_artist_metadata([song], (audio_file,))

    assert song.genres == ["Drum And Bass", "Electronic"]


def test_mp4_metadata_verification_rejects_missing_year_and_combined_genre(
    monkeypatch, tmp_path
):
    song = _sample_songs()[0]
    song.genres = ["Drum And Bass", "Electronic"]
    action = TagAction(
        file=tmp_path / "01 - Track.m4a",
        song=song,
        should_backup=False,
        artwork=None,
    )
    action.file.touch()

    class FakeMP4:
        tags: ClassVar[dict] = {
            "\xa9nam": [song.title],
            "\xa9ART": [song.artist],
            "\xa9alb": [song.album_name],
            "aART": [song.album_artist],
            "----:com.apple.iTunes:ARTISTS": [b"Example Artist"],
            "----:com.apple.iTunes:ALBUMARTISTS": [b"Example Artist"],
            "cprt": [song.copyright],
            "cpil": song.compilation,
            "cnID": [song.content_id],
            "stik": [1],
            "\xa9gen": ["Drum And Bass; Electronic"],
            "trkn": [(1, 2)],
            "disk": [(1, 1)],
            "rtng": [0],
        }

    monkeypatch.setattr(review, "MP4", lambda path: FakeMP4())
    monkeypatch.setattr(
        review,
        "read_item_list_text_values",
        lambda path: _raw_text_tags_for_song(
            song, year=False, genres=["Drum And Bass; Electronic"]
        ),
    )
    monkeypatch.setattr(
        review,
        "read_item_list_data_atoms",
        lambda path: _raw_atom_atoms_for_song(song),
    )

    with pytest.raises(ValueError) as error:
        review._verify_mp4_metadata(action)

    assert "\xa9day" in str(error.value)
    assert "\xa9gen" in str(error.value)


@pytest.mark.integration
def test_real_m4a_write_is_verified_from_raw_atoms_and_independent_ffprobe(
    tmp_path,
):
    ffmpeg = resolve_executable("ffmpeg")
    ffprobe = resolve_executable("ffprobe")
    assert ffmpeg is not None and ffprobe is not None, (
        "Install FFmpeg and FFprobe with `novatag dependencies install ffmpeg` before running tests."
    )

    from mutagen.mp4 import MP4, MP4FreeForm

    from novatag.file_types.mp4.atom_inspection import read_item_list_text_values
    from novatag.metadata import Artwork
    from novatag.mime_type import MimeType

    audio_path = tmp_path / "01 - original.m4a"
    subprocess.run(  # noqa: S603 - Executable resolved with Nova Tag dependency discovery; arguments are fixed.
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:a",
            "aac",
            "-y",
            str(audio_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    song = _sample_songs()[0]
    # Exercise Mutagen's 8-byte integer encoding for current Apple catalogue IDs.
    song.content_id = 6_836_912_103
    song.title = "Shut Up (feat. Suku)"
    song.artist = "Example Artist"
    song.artists = ["Example Artist", "Suku"]
    song.artist_values = ["Example Artist", "Suku"]
    song.album.album_artists = ["Example Artist"]
    song.genres = ["Drum And Bass", "Electronic"]
    song.album.original_release_date = "2019-05-31"
    song.album.original_release_year = "2019"

    existing = MP4(audio_path)
    if existing.tags is None:
        existing.add_tags()
    existing_tags = existing.tags
    assert existing_tags is not None
    existing_tags["\xa9lyr"] = ["unsynchronised lyric text"]
    existing_tags["----:com.apple.iTunes:UNSYNCEDLYRICS"] = [
        MP4FreeForm(b"legacy unsynchronised lyric text")
    ]
    existing.save()

    artwork = Artwork(content=b"test JPEG artwork", mimetype=MimeType.JPEG)
    action = TagAction(
        file=audio_path,
        song=song,
        should_backup=False,
        artwork=artwork,
    )
    action.apply()
    assert action.executed is True
    assert action.successful is True
    verified = review._verify_mp4_metadata(action)
    raw = read_item_list_text_values(audio_path)

    # Reopen through a fresh Mutagen instance as a second independent read path.
    reopened = MP4(audio_path)
    assert reopened.tags is not None
    assert reopened.tags["©nam"] == ["Shut Up (feat. Suku)"]
    assert reopened.tags["©ART"] == ["Example Artist", "Suku"]
    assert reopened.tags["©day"] == ["2019"]
    assert reopened.tags["©gen"] == ["Drum And Bass", "Electronic"]
    assert reopened.tags["cnID"] == [6_836_912_103]
    assert verified["title"] == ["Shut Up (feat. Suku)"]
    assert verified["artist"] == ["Example Artist", "Suku"]
    assert verified["year"] == ["2019"]
    assert raw["----:com.apple.iTunes:ORIGINALDATE"] == ["2019-05-31"]
    assert raw["----:com.apple.iTunes:ORIGINALYEAR"] == ["2019"]
    assert verified["genre"] == ["Drum And Bass", "Electronic"]
    assert raw["----:com.apple.iTunes:ARTISTS"] == ["Example Artist", "Suku"]
    assert "\xa9lyr" not in raw
    assert "----:com.apple.iTunes:UNSYNCEDLYRICS" not in raw

    probe = subprocess.run(  # noqa: S603 - Executable resolved with shutil.which; arguments are fixed.
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format_tags=title,date,artist,genre",
            "-of",
            "json",
            str(audio_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    external_tags = json.loads(probe.stdout)["format"]["tags"]
    assert external_tags["title"] == "Shut Up (feat. Suku)"
    assert external_tags["date"] == "2019"


def test_mp4_metadata_verifier_rejects_duplicate_artist_atoms(monkeypatch, tmp_path):
    song = _sample_songs()[0]
    action = TagAction(
        file=tmp_path / "01 - Track.m4a",
        song=song,
        should_backup=False,
        artwork=None,
    )
    raw_atoms = _raw_atom_atoms_for_song(song)
    raw_atoms["\xa9ART"] = [
        [(1, song.artist.encode("utf-8"))],
        [(1, b"Guest Artist")],
    ]
    monkeypatch.setattr(
        review, "read_item_list_text_values", lambda path: _raw_text_tags_for_song(song)
    )
    monkeypatch.setattr(review, "read_item_list_data_atoms", lambda path: raw_atoms)

    with pytest.raises(ValueError, match="exactly one MP4 atom"):
        review._verify_mp4_metadata(action)


def test_rename_finalized_tracks_handles_case_only_windows_rename(
    monkeypatch, tmp_path
):
    source = tmp_path / "01 - Track.m4a"
    target = tmp_path / "01 - track.m4a"
    source.write_bytes(b"synthetic audio")
    monkeypatch.setattr(review.os.path, "normcase", lambda value: value.casefold())

    assert review._rename_finalized_tracks([(source, target)], lambda _: None)

    names = {path.name for path in tmp_path.iterdir()}
    assert target.name in names
    assert source.name not in names
    assert target.read_bytes() == b"synthetic audio"


def test_safe_filename_title_avoids_windows_reserved_device_names():
    for title in ("CON", "con.txt", "LPT1", "COM¹"):
        assert review._safe_filename_title(title).startswith("_")


def test_filename_preflight_rejects_paths_over_safe_windows_limit(tmp_path):
    song = _sample_songs()[0]
    song.title = "Long Track Title " * 20
    action = TagAction(
        file=tmp_path / "01 - Track.m4a",
        song=song,
        should_backup=False,
        artwork=None,
    )
    output = []

    assert review._plan_finalized_tracks([action], output.append) is None
    assert any("safe Windows path limit" in message for message in output)


def test_preview_only_reports_plan_without_modifying_files_or_state(
    monkeypatch, tmp_path
):
    album, ranked = _sample_result(tmp_path)
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)

    state_store = ProcessingStateStore(tmp_path / "preview-state.sqlite3")

    def unexpected_approval(*args, **kwargs):
        raise AssertionError("preview must not save approval state")

    monkeypatch.setattr(state_store, "save_approval", unexpected_approval)

    def unexpected_conversion(files):
        raise AssertionError("preview must not convert audio")

    output = []
    selected, result = review.review_album(
        tmp_path,
        output_fn=output.append,
        converter=unexpected_conversion,
        state_store=state_store,
        force=True,
        preview_only=True,
    )

    assert result is CommandResult.SUCCESS
    assert selected is not None
    assert any("READ-ONLY PREVIEW" in line for line in output)
    assert any("One Updated" in line for line in output)
    assert any("Two Updated" in line for line in output)
    assert any("Preview complete" in line for line in output)
    assert all(path.is_file() for path in album.audio_files)
    assert not (tmp_path / "01 - One Updated.m4a").exists()
    assert not (tmp_path / "02 - Two Updated.m4a").exists()
    assert FakeTagAction.applied_files == []


def test_publish_failure_rolls_back_all_original_audio_files(monkeypatch, tmp_path):
    album, ranked = _sample_result(tmp_path)
    original_bytes = {}
    for path in album.audio_files:
        payload = f"original audio bytes for {path.name}".encode()
        path.write_bytes(payload)
        original_bytes[path] = payload

    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)
    original_replace = Path.replace

    def fail_second_publish(source, target):
        if (
            source.parent.parent.name == "staged"
            and source.name == "02 - Two Updated.m4a"
            and Path(target).parent == tmp_path
        ):
            raise OSError("simulated second-track publish failure")
        return original_replace(source, target)

    monkeypatch.setattr(Path, "replace", fail_second_publish)
    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("unexpected prompt")),
        output_fn=lambda _: None,
    )

    assert selected is None
    assert result is CommandResult.FAIL
    for path, payload in original_bytes.items():
        assert path.read_bytes() == payload
    assert not (tmp_path / "01 - One Updated.m4a").exists()
    assert not (tmp_path / "02 - Two Updated.m4a").exists()
    assert not list(tmp_path.parent.glob(".novatag-*"))


def test_completion_record_failure_restores_original_audio_files(monkeypatch, tmp_path):
    album, ranked = _sample_result(tmp_path)
    original_bytes = {}
    for path in album.audio_files:
        payload = f"original audio bytes for {path.name}".encode()
        path.write_bytes(payload)
        original_bytes[path] = payload

    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)
    state_store = ProcessingStateStore(tmp_path / "state.sqlite3")

    def fail_completion(*args, **kwargs):
        raise OSError("simulated completion database failure")

    monkeypatch.setattr(state_store, "mark_completed", fail_completion)
    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("unexpected prompt")),
        output_fn=lambda _: None,
        state_store=state_store,
        force=True,
    )

    assert selected is None
    assert result is CommandResult.FAIL
    for path, payload in original_bytes.items():
        assert path.read_bytes() == payload
    assert not (tmp_path / "01 - One Updated.m4a").exists()
    assert not (tmp_path / "02 - Two Updated.m4a").exists()
    assert not list(tmp_path.parent.glob(".novatag-*"))


def test_mid_album_metadata_failure_keeps_every_original_audio_file_unchanged(
    monkeypatch, tmp_path
):
    album, ranked = _sample_result(tmp_path)
    original_bytes = {}
    for path in album.audio_files:
        payload = f"original audio bytes for {path.name}".encode()
        path.write_bytes(payload)
        original_bytes[path] = payload

    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (album, ranked)
    )
    _mock_finalizer(monkeypatch)

    class FailingSecondTagAction(FakeTagAction):
        attempts = 0

        def apply(self):
            type(self).attempts += 1
            if type(self).attempts == 2:
                self.successful = False
                self.result = "simulated second-track metadata failure"
                return
            super().apply()

    monkeypatch.setattr(review, "TagAction", FailingSecondTagAction)
    selected, result = review.review_album(
        tmp_path,
        input_fn=lambda _: (_ for _ in ()).throw(AssertionError("unexpected prompt")),
        output_fn=lambda _: None,
    )

    assert selected is None
    assert result is CommandResult.FAIL
    for path, payload in original_bytes.items():
        assert path.read_bytes() == payload
    assert not (tmp_path / "01 - One Updated.m4a").exists()
    assert not (tmp_path / "02 - Two Updated.m4a").exists()
    assert not list(tmp_path.parent.glob(".novatag-*"))


def test_review_album_honours_pre_requested_cancellation(monkeypatch, tmp_path):
    import threading

    cancel_event = threading.Event()
    cancel_event.set()

    def unexpected_discovery(*args, **kwargs):
        raise AssertionError("Album discovery must not start after cancellation.")

    monkeypatch.setattr(review, "discover_album_editions", unexpected_discovery)

    with pytest.raises(InterruptedError, match="cancelled"):
        review.review_album(tmp_path, cancel_event=cancel_event)


def test_blocking_metadata_lookup_can_be_cancelled_promptly():
    import threading

    cancel_event = threading.Event()
    started = threading.Event()
    release = threading.Event()

    def blocking_lookup():
        started.set()
        release.wait(5)
        return "finished"

    def request_cancel():
        assert started.wait(2)
        cancel_event.set()

    cancel_thread = threading.Thread(target=request_cancel, daemon=True)
    cancel_thread.start()
    try:
        with pytest.raises(InterruptedError, match="cancelled"):
            review._run_cancellable(blocking_lookup, cancel_event)
    finally:
        release.set()
        cancel_thread.join(timeout=2)


def test_album_artist_is_added_to_missing_artist_and_artists_tags(
    monkeypatch, tmp_path
):
    from copy import deepcopy

    songs = _sample_songs()
    songs.extend(deepcopy(songs[1]) for _ in range(2))
    album_artist = "Hans Zimmer"
    lead_artist = "Timothée Chalamet"
    combined = f"{lead_artist} & {album_artist}"
    files = tuple(
        tmp_path / f"{index:02d} - Track.m4a" for index in range(1, len(songs) + 1)
    )

    for song in songs:
        song.album.album_artist = album_artist
        song.album.album_artists = [album_artist]
        song.catalogue_album_artist = album_artist
        song.catalogue_album_artists = [album_artist]

    songs[0].artist = lead_artist
    songs[0].artists = [lead_artist]
    for song in songs[1:]:
        song.artist = album_artist
        song.artists = [album_artist]

    tag_data = {
        files[0].name: {
            "©ART": [lead_artist],
            "----:com.apple.iTunes:ARTISTS": [combined],
        }
    }
    for path in files[1:]:
        tag_data[path.name] = {
            "©ART": [album_artist],
            "----:com.apple.iTunes:ARTISTS": [album_artist],
        }
    monkeypatch.setattr(
        review,
        "MP4",
        lambda path: type("FakeMP4", (), {"tags": tag_data[path.name]})(),
    )
    for path in files:
        path.touch()

    review._preserve_existing_artist_metadata(songs, files)
    review._reconcile_album_artist_credits(songs)
    review._validate_artist_credits(songs, files)

    assert songs[0].artists == [lead_artist, album_artist]
    assert review._apply_artist_tag_policy([songs[0]], lambda _: None) == 1
    assert songs[0].artist_values == [lead_artist, album_artist]
    assert songs[0].artists == [lead_artist, album_artist]


def test_combined_artist_display_adds_missing_structured_artist(monkeypatch, tmp_path):
    from copy import deepcopy

    songs = _sample_songs()
    songs.extend(deepcopy(songs[1]) for _ in range(2))
    album_artist = "Hans Zimmer"
    lead_artist = "Timothée Chalamet"
    combined = f"{lead_artist} & {album_artist}"
    files = tuple(
        tmp_path / f"{index:02d} - Track.m4a" for index in range(1, len(songs) + 1)
    )

    for song in songs:
        song.album.album_artist = album_artist
        song.album.album_artists = [album_artist]
        song.catalogue_album_artist = album_artist
        song.catalogue_album_artists = [album_artist]

    songs[0].artist = combined
    songs[0].artists = [lead_artist]
    for song in songs[1:]:
        song.artist = album_artist
        song.artists = [album_artist]

    tag_data = {
        files[0].name: {
            "©ART": [combined],
            "----:com.apple.iTunes:ARTISTS": [lead_artist],
        }
    }
    for path in files[1:]:
        tag_data[path.name] = {
            "©ART": [album_artist],
            "----:com.apple.iTunes:ARTISTS": [album_artist],
        }
    monkeypatch.setattr(
        review,
        "MP4",
        lambda path: type("FakeMP4", (), {"tags": tag_data[path.name]})(),
    )
    for path in files:
        path.touch()

    review._preserve_existing_artist_metadata(songs, files)
    review._reconcile_album_artist_credits(songs)
    review._validate_artist_credits(songs, files)

    assert songs[0].artists == [lead_artist, album_artist]
    assert review._apply_artist_tag_policy([songs[0]], lambda _: None) == 0
    assert songs[0].artist_values == [combined]
    assert songs[0].artists == [lead_artist, album_artist]


def test_composite_credit_is_not_split_without_unique_known_artist_names():
    songs = _sample_songs()
    songs[0].artist = "Unknown One & Unknown Two"
    songs[0].artists = ["Unknown One & Unknown Two"]
    candidates = ["Unknown One & Unknown Two", "Unrelated Album Artist"]
    assert review._resolve_composite_artist_credit(songs[0].artist, candidates) is None


def test_album_artist_policy_expands_partial_display_and_keeps_track_display():
    songs = _sample_songs()
    songs[0].artist = "Wanda Sá"
    songs[0].artists = ["Wanda Sá"]
    songs[0].album.album_artist = "Wanda Sá"
    songs[0].album.album_artists = ["Wanda Sá", "Roberto Menescal"]
    review._apply_artist_tag_policy(songs, lambda _: None)
    assert songs[0].artist_values == ["Wanda Sá"]
    assert songs[0].album_artist_values == ["Wanda Sá", "Roberto Menescal"]


def test_artist_policy_preserves_complete_display_with_individual_tags():
    songs = _sample_songs()
    songs[0].artist = "Wanda Sá & Roberto Menescal"
    songs[0].artists = ["Wanda Sá", "Roberto Menescal"]
    songs[0].album.album_artist = "Wanda Sá & Roberto Menescal"
    songs[0].album.album_artists = ["Wanda Sá", "Roberto Menescal"]
    assert review._apply_artist_tag_policy(songs, lambda _: None) == 0
    assert songs[0].artist_values == ["Wanda Sá & Roberto Menescal"]
    assert songs[0].album_artist_values == ["Wanda Sá & Roberto Menescal"]


def test_mp3_artwork_verification_accepts_jpeg_mime_alias_with_single_cover(
    monkeypatch, tmp_path
):
    from types import SimpleNamespace

    from novatag.metadata import Artwork
    from novatag.mime_type import MimeType

    song = _sample_songs()[0]
    artwork = Artwork(content=b"expected-cover", mimetype=MimeType.JPEG)
    action = TagAction(
        file=tmp_path / "01 - Track.mp3",
        song=song,
        should_backup=False,
        artwork=artwork,
    )

    class FakeTags(dict):
        def getall(self, frame_id):
            return (
                [
                    SimpleNamespace(type=3, mime="image/jpg", data=b"expected-cover"),
                ]
                if frame_id == "APIC"
                else []
            )

    monkeypatch.setattr(review, "MP3", lambda path: SimpleNamespace(tags=FakeTags()))
    monkeypatch.setattr(
        review,
        "_id3_text_values",
        lambda tags, frame_id: {
            "TPE1": [song.artist],
            "TIT2": [song.title],
            "TALB": [song.album_name],
            "TPE2": [song.album_artist],
            "TDRC": [song.release_year],
            "TCOP": [song.copyright],
            "TCON": [song.genre],
            "TRCK": [f"{song.track_number}/{song.track_total}"],
            "TPOS": [f"{song.disc_number}/{song.disc_total}"],
        }.get(frame_id, []),
    )
    monkeypatch.setattr(
        review,
        "_id3_txxx_values",
        lambda tags, desc: (
            ["Example Artist"] if desc in {"ARTISTS", "ALBUMARTISTS"} else []
        ),
    )

    verified = review._verify_mp3_metadata(action)

    assert verified["title"] == [song.title]


def test_mp3_artwork_verification_still_rejects_wrong_front_cover(
    monkeypatch, tmp_path
):
    from types import SimpleNamespace

    from novatag.metadata import Artwork
    from novatag.mime_type import MimeType

    song = _sample_songs()[0]
    action = TagAction(
        file=tmp_path / "01 - Track.mp3",
        song=song,
        should_backup=False,
        artwork=Artwork(content=b"expected-cover", mimetype=MimeType.JPEG),
    )

    class FakeTags(dict):
        def getall(self, frame_id):
            return (
                [SimpleNamespace(type=3, mime="image/jpeg", data=b"wrong-cover")]
                if frame_id == "APIC"
                else []
            )

    monkeypatch.setattr(review, "MP3", lambda path: SimpleNamespace(tags=FakeTags()))
    monkeypatch.setattr(
        review,
        "_id3_text_values",
        lambda tags, frame_id: {
            "TPE1": [song.artist],
            "TIT2": [song.title],
            "TALB": [song.album_name],
            "TPE2": [song.album_artist],
            "TDRC": [song.release_year],
            "TCOP": [song.copyright],
            "TCON": [song.genre],
            "TRCK": [f"{song.track_number}/{song.track_total}"],
            "TPOS": [f"{song.disc_number}/{song.disc_total}"],
        }.get(frame_id, []),
    )
    monkeypatch.setattr(review, "_id3_txxx_values", lambda tags, desc: [])

    with pytest.raises(ValueError, match="front-cover verification failed"):
        review._verify_mp3_metadata(action)


def test_format_candidate_includes_specific_track_title_mismatches():
    candidate = AlbumCandidate(
        collection_id=992,
        title="Apoteose Ao Samba",
        artist="Example Artist",
        track_count=14,
        release_date="2003-01-01",
        country="BR",
        url="https://music.apple.com/br/album/example/992",
        raw={},
    )
    score = CandidateScore(
        candidate=candidate,
        score=97.1,
        matched_tracks=13,
        compared_tracks=14,
        track_count_match=True,
        duration_matches=13,
        reasons=("13/14 track titles match",),
        total_local_tracks=14,
        album_title_match=True,
        album_artist_match=True,
        year_match=True,
        duration_compared=14,
        track_mismatches=(
            "disc 1, track 14: local='Local title' (core='localtitle'); "
            "Apple='Apple title' (core='appletitle')",
        ),
    )
    formatted = review.format_candidate(score, 1)
    assert "Unmatched track details:" in formatted
    assert "disc 1, track 14" in formatted
    assert "local='Local title'" in formatted
    assert "Apple='Apple title'" in formatted
    assert "core='localtitle'" in formatted



def test_single_track_review_resolves_exact_apple_track_id(tmp_path, monkeypatch):
    file = tmp_path / "unmatched-filename.m4a"
    file.touch()
    candidate = AlbumCandidate(
        collection_id=123,
        title="Example Album",
        artist="Example Artist",
        track_count=2,
        release_date="2024-01-01",
        country="US",
        url="https://music.apple.com/us/album/example/123",
        raw={
            "trackId": 1002,
            "trackName": "Two Updated",
            "artistName": "Example Artist",
            "trackNumber": 2,
            "discNumber": 1,
            "trackTimeMillis": 200000,
        },
        track_id=1002,
    )
    score = CandidateScore(
        candidate=candidate,
        score=100,
        matched_tracks=1,
        compared_tracks=1,
        track_count_match=False,
        duration_matches=1,
        reasons=("track title matches", "recording version matches"),
        total_local_tracks=1,
        positions_unambiguous=True,
        duration_compared=1,
        single_track_match=True,
    )
    local = LocalAlbum(
        tmp_path,
        "Example Artist",
        "Example Album",
        (LocalTrack("Two Updated", 1, 1, 200000, "Example Artist"),),
        (file,),
        2024,
    )
    monkeypatch.setattr(
        review, "discover_album_editions", lambda *args, **kwargs: (local, [score])
    )
    monkeypatch.setattr(review, "to_songs", lambda url: _sample_songs())
    monkeypatch.setattr(review, "to_artwork", lambda songs, size: None)
    monkeypatch.setattr(review, "_preserve_existing_artist_metadata", lambda *args: None)
    monkeypatch.setattr(review, "enrich_songs_with_musicbrainz", lambda *args: None)
    monkeypatch.setattr(review, "_reconcile_album_artist_credits", lambda *args: None)
    monkeypatch.setattr(review, "_validate_artist_credits", lambda *args: None)
    monkeypatch.setattr(review, "_apply_artist_tag_policy", lambda *args: None)
    captured = {}

    def plan(actions, output_fn):
        captured["action"] = actions[0]
        return [(actions[0], (file, tmp_path / "02 - Two Updated.m4a"))]

    monkeypatch.setattr(review, "_plan_finalized_tracks", plan)

    selected, result = review.review_album(file, preview_only=True, output_fn=lambda _: None)

    assert result == CommandResult.SUCCESS
    assert selected is score
    assert captured["action"].song.content_id == 1002
    assert captured["action"].track == 2
