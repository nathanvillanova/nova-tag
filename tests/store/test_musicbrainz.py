import pytest
from novatag.types import DiscNumber, TrackNumber
from novatag.store.musicbrainz import artist_credit_display
from novatag.store.musicbrainz import artist_credit_names
from novatag.store.musicbrainz import parse_artist_credit


def test_parse_artist_credit_preserves_join_phrases_and_artist_ids():
    credit = [
        {
            "name": "Chase & Status",
            "artist": {"id": "artist-one", "name": "Chase & Status"},
            "joinphrase": " feat. ",
        },
        {
            "name": "Bou",
            "artist": {"id": "artist-two", "name": "Bou"},
            "joinphrase": "",
        },
        " (additional presentation text)",
    ]

    artists = parse_artist_credit(credit)

    assert [(a.credited_name, a.artist_id, a.joinphrase) for a in artists] == [
        ("Chase & Status", "artist-one", " feat. "),
        ("Bou", "artist-two", ""),
    ]
    assert artist_credit_display(artists) == "Chase & Status feat. Bou"
    assert artist_credit_names(artists) == ["Chase & Status", "Bou"]


def test_parse_artist_credit_uses_artist_name_when_credited_name_missing():
    artists = parse_artist_credit(
        [{"artist": {"id": "artist-id", "name": "Artist Name"}}]
    )

    assert artist_credit_names(artists) == ["Artist Name"]


def test_parse_artist_credit_does_not_split_punctuation_or_duplicates():
    artists = parse_artist_credit(
        [
            {
                "name": "Artist A, Artist B",
                "artist": {"id": "one", "name": "Artist A"},
                "joinphrase": " & ",
            },
            {
                "name": "artist a, artist b",
                "artist": {"id": "two", "name": "Artist B"},
            },
        ]
    )

    assert artist_credit_names(artists) == ["Artist A, Artist B", "artist a, artist b"]
    assert artist_credit_display(artists) == "Artist A, Artist B & artist a, artist b"


def test_parse_artist_credit_preserves_repeated_names_without_identity_ids():
    artists = parse_artist_credit(
        [
            {"name": "Same Name", "artist": {"name": "Same Name"}, "joinphrase": " & "},
            {"name": "Same Name", "artist": {"name": "Same Name"}},
        ]
    )

    assert artist_credit_names(artists) == ["Same Name", "Same Name"]


def test_parse_artist_credit_handles_missing_or_malformed_data():
    assert parse_artist_credit(None) == []
    assert parse_artist_credit("not a list") == []
    assert parse_artist_credit(["join phrase", {}, {"artist": "invalid"}]) == []


def test_parse_release_credits_extracts_album_and_recording_artists_by_disc_track():
    from novatag.store.musicbrainz import parse_release_credits

    release = {
        "artist-credit": [
            {
                "name": "Various Artists",
                "artist": {"id": "va-id", "name": "Various Artists"},
            }
        ],
        "media": [
            {
                "position": 1,
                "tracks": [
                    {
                        "position": 1,
                        "recording": {
                            "artist-credit": [
                                {
                                    "name": "Chase & Status",
                                    "artist": {"id": "cs-id", "name": "Chase & Status"},
                                },
                                {
                                    "name": "Bou",
                                    "artist": {"id": "bou-id", "name": "Bou"},
                                },
                            ]
                        },
                    },
                    {
                        "position": 2,
                        "artist-credit": [
                            {
                                "name": "Solo Artist",
                                "artist": {"id": "solo-id", "name": "Solo Artist"},
                            }
                        ],
                    },
                ],
            },
            {
                "position": 2,
                "tracks": [
                    {
                        "position": 1,
                        "recording": {
                            "artist-credit": [
                                {
                                    "name": "Disc Two Artist",
                                    "artist": {
                                        "id": "d2-id",
                                        "name": "Disc Two Artist",
                                    },
                                }
                            ]
                        },
                    }
                ],
            },
        ],
    }

    result = parse_release_credits(release)

    assert result.album_artists == ["Various Artists"]
    assert result.track_artists == {
        (1, 1): ["Chase & Status", "Bou"],
        (1, 2): ["Solo Artist"],
        (2, 1): ["Disc Two Artist"],
    }
    assert result.album_artist_ids == ["va-id"]
    assert result.track_artist_ids == {
        (1, 1): ["cs-id", "bou-id"],
        (1, 2): ["solo-id"],
        (2, 1): ["d2-id"],
    }


def test_parse_release_credits_handles_empty_or_incomplete_response():
    from novatag.store.musicbrainz import parse_release_credits

    result = parse_release_credits({"media": [{"tracks": [{"position": 1}]}]})

    assert result.album_artists == []
    assert result.track_artists == {}
    assert result.album_artist_ids == []
    assert result.track_artist_ids == {}


def test_download_release_uses_musicbrainz_endpoint_and_user_agent(
    monkeypatch, tmp_path
):
    import json
    from unittest.mock import MagicMock, patch

    from novatag.store import musicbrainz

    monkeypatch.setattr(musicbrainz, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(musicbrainz, "_cache_maintenance_done", False)
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = json.dumps(
        {"id": "12345678-1234-5678-1234-567812345678"}
    ).encode()
    with (
        patch(
            "novatag.store.musicbrainz.urllib.request.urlopen", return_value=response
        ) as urlopen,
        patch("novatag.store.musicbrainz._last_request_at", 0.0),
    ):
        result = musicbrainz.download_release("12345678-1234-5678-1234-567812345678")

    request = urlopen.call_args.args[0]
    assert request.full_url == (
        "https://musicbrainz.org/ws/2/release/12345678-1234-5678-1234-567812345678?"
        "inc=artist-credits+recordings&fmt=json"
    )
    assert request.get_header("User-agent").startswith("NovaTag/")
    assert result == {"id": "12345678-1234-5678-1234-567812345678"}


def test_read_release_id_supports_mp3_txxx_and_mp4_freeform():
    from unittest.mock import MagicMock, patch

    from novatag.store.musicbrainz import read_release_id

    mp3 = MagicMock()
    mp3.tags = {
        "TXXX:MusicBrainz Album Id": MagicMock(
            desc="MusicBrainz Album Id", text=["mbid-mp3"]
        )
    }
    mp4 = MagicMock()
    mp4.tags = {"----:com.apple.iTunes:MusicBrainz Album Id": [b"mbid-mp4"]}
    with patch("mutagen.File", side_effect=[mp3, mp4]):
        assert read_release_id("album.mp3") == "mbid-mp3"
        assert read_release_id("album.m4a") == "mbid-mp4"


def test_read_release_id_returns_none_when_tag_is_missing():
    from unittest.mock import MagicMock, patch

    from novatag.store.musicbrainz import read_release_id

    audio = MagicMock()
    audio.tags = {"TIT2": "title"}
    with patch("mutagen.File", return_value=audio):
        assert read_release_id("album.mp3") is None


def test_enrich_songs_uses_musicbrainz_for_individual_artists_only(
    monkeypatch, tmp_path
):
    from novatag.metadata import Album, Song
    from novatag.store import musicbrainz

    songs = [
        Song(
            album=Album("Apple Album Credit", "", ""),
            track_number=TrackNumber(1),
            track_total=1,
            disc_number=DiscNumber(1),
            disc_total=1,
            title="Track",
            artist="Artist One feat. Artist Two",
            release_date="2025-01-01",
            genre="Electronic",
            album_name="Album",
            content_id=1,
            collection_id=2,
            rating="notExplicit",
            media_kind="song",
            compilation=False,
        )
    ]
    audio_file = tmp_path / "01 - Track.m4a"
    audio_file.touch()
    release_payload = {
        "artist-credit": [
            {"name": "Album Artist A", "artist": {"id": "album-a"}},
            {"name": "Album Artist B", "artist": {"id": "album-b"}},
        ],
        "media": [
            {
                "position": 1,
                "tracks": [
                    {
                        "position": 1,
                        "recording": {
                            "artist-credit": [
                                {
                                    "name": "Artist One",
                                    "artist": {"id": "one"},
                                    "joinphrase": " feat. ",
                                },
                                {"name": "Artist Two", "artist": {"id": "two"}},
                            ]
                        },
                    }
                ],
            }
        ],
    }
    monkeypatch.setattr(musicbrainz, "read_release_id", lambda _: "release-id")
    monkeypatch.setattr(musicbrainz, "download_release", lambda _: release_payload)

    musicbrainz.enrich_songs_with_musicbrainz(songs, [audio_file])

    assert songs[0].artist == "Artist One feat. Artist Two"
    assert songs[0].artists == ["Artist One", "Artist Two"]
    assert songs[0].album_artist == "Apple Album Credit"
    assert songs[0].album_artists == ["Album Artist A", "Album Artist B"]
    assert songs[0].artist_ids == ["one", "two"]
    assert songs[0].album_artist_ids == ["album-a", "album-b"]


def test_enrich_songs_skips_when_files_have_conflicting_release_ids(monkeypatch):
    from novatag.metadata import Album, Song
    from novatag.store import musicbrainz

    song = Song(
        album=Album("Album Credit", "", ""),
        track_number=TrackNumber(1),
        track_total=1,
        disc_number=DiscNumber(1),
        disc_total=1,
        title="Track",
        artist="Artist A feat. Artist B",
        release_date="2025-01-01",
        genre="Electronic",
        album_name="Album",
        content_id=1,
        collection_id=2,
        rating="notExplicit",
        media_kind="song",
        compilation=False,
    )
    ids = iter(["release-one", "release-two"])
    monkeypatch.setattr(musicbrainz, "read_release_id", lambda _: next(ids))
    monkeypatch.setattr(
        musicbrainz,
        "download_release",
        lambda _: (_ for _ in ()).throw(
            AssertionError("must not request ambiguous release")
        ),
    )

    musicbrainz.enrich_songs_with_musicbrainz([song], ["one.m4a", "two.m4a"])

    assert song.artist == "Artist A feat. Artist B"
    assert song.artists == ["Artist A feat. Artist B"]
    assert song.album_artists == ["Album Credit"]


def test_parse_contributor_audit_extracts_composer_and_producer_without_tag_writes():
    from novatag.store.musicbrainz import parse_contributor_audit

    payload = {
        "media": [
            {
                "position": 1,
                "tracks": [
                    {
                        "position": 3,
                        "recording": {
                            "relations": [
                                {
                                    "type": "producer",
                                    "artist": {"name": "Producer One"},
                                },
                                {
                                    "type": "performance",
                                    "artist": {"name": "Performer"},
                                },
                                {
                                    "type": "work",
                                    "work": {
                                        "relations": [
                                            {
                                                "type": "composer",
                                                "artist": {"name": "Composer One"},
                                            },
                                            {
                                                "type": "composer",
                                                "artist": {"name": "Composer Two"},
                                            },
                                        ]
                                    },
                                },
                            ]
                        },
                    }
                ],
            }
        ],
    }

    result = parse_contributor_audit(payload)

    assert result.composers == {(1, 3): ["Composer One", "Composer Two"]}
    assert result.producers == {(1, 3): ["Producer One"]}


def test_parse_contributor_audit_handles_missing_relationships():
    from novatag.store.musicbrainz import parse_contributor_audit

    assert parse_contributor_audit({"media": []}).composers == {}
    assert parse_contributor_audit({}).producers == {}


def test_read_release_id_supports_flac_vorbis_comments():
    from unittest.mock import MagicMock, patch

    from novatag.store.musicbrainz import read_release_id

    flac = MagicMock()
    flac.tags = {"MUSICBRAINZ_ALBUMID": ["mbid-flac"]}
    with patch("mutagen.File", return_value=flac):
        assert read_release_id("album.flac") == "mbid-flac"


def test_download_release_retries_temporary_service_unavailable(monkeypatch, tmp_path):
    import json
    from email.message import Message
    from unittest.mock import MagicMock, patch
    import urllib.error

    from novatag.store import musicbrainz

    monkeypatch.setattr(musicbrainz, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(musicbrainz, "_cache_maintenance_done", False)
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = json.dumps(
        {"id": "12345678-1234-5678-1234-567812345678"}
    ).encode()
    unavailable = urllib.error.HTTPError(
        "https://musicbrainz.org", 503, "Service Unavailable", Message(), None
    )
    with (
        patch(
            "novatag.store.musicbrainz.urllib.request.urlopen",
            side_effect=[unavailable, response],
        ) as urlopen,
        patch("novatag.store.musicbrainz.time.sleep"),
        patch("novatag.store.musicbrainz._last_request_at", 0.0),
    ):
        result = musicbrainz.download_release("12345678-1234-5678-1234-567812345678")

    assert result == {"id": "12345678-1234-5678-1234-567812345678"}
    assert urlopen.call_count == 2


def test_enrichment_does_not_replace_richer_existing_artist_list(monkeypatch, tmp_path):
    from novatag.metadata import Album, Song
    from novatag.store import musicbrainz

    song = Song(
        album=Album("Album Artist", "", ""),
        track_number=TrackNumber(1),
        track_total=1,
        disc_number=DiscNumber(1),
        disc_total=1,
        title="Track",
        artist="Artist One",
        release_date="2025-01-01",
        genre="Electronic",
        album_name="Album",
        content_id=1,
        collection_id=2,
        rating="notExplicit",
        media_kind="song",
        compilation=False,
        artists=["Artist One", "Artist Two"],
        artist_ids=["artist-one", "artist-two"],
    )
    audio_file = tmp_path / "01 - Track.m4a"
    audio_file.touch()
    payload = {
        "media": [
            {
                "position": 1,
                "tracks": [
                    {
                        "position": 1,
                        "recording": {
                            "artist-credit": [
                                {
                                    "name": "Artist One",
                                    "artist": {"id": "artist-one"},
                                }
                            ]
                        },
                    }
                ],
            }
        ]
    }
    monkeypatch.setattr(musicbrainz, "read_release_id", lambda _: "release-id")
    monkeypatch.setattr(musicbrainz, "download_release", lambda _: payload)

    musicbrainz.enrich_songs_with_musicbrainz([song], [audio_file])

    assert song.artists == ["Artist One", "Artist Two"]
    assert song.artist_ids == ["artist-one", "artist-two"]


def test_download_release_saves_verified_response_to_cache(monkeypatch, tmp_path):
    import json
    from unittest.mock import MagicMock, patch

    from novatag.store import musicbrainz

    release_id = "12345678-1234-5678-1234-567812345678"
    payload = {"id": release_id, "media": [{"tracks": []}]}
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = json.dumps(payload).encode()
    monkeypatch.setattr(musicbrainz, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(musicbrainz, "_last_request_at", 0.0)
    with patch(
        "novatag.store.musicbrainz.urllib.request.urlopen", return_value=response
    ):
        assert musicbrainz.download_release(release_id) == payload

    cache_file = tmp_path / "MusicBrainzCache" / f"{release_id}.json"
    assert json.loads(cache_file.read_text(encoding="utf-8")) == payload


def test_download_release_uses_cache_saved_during_network_failure(
    monkeypatch, tmp_path
):
    import json
    from email.message import Message
    from unittest.mock import patch
    import urllib.error

    from novatag.store import musicbrainz

    release_id = "12345678-1234-5678-1234-567812345678"
    payload = {"id": release_id, "media": [{"tracks": []}]}
    cache_dir = tmp_path / "MusicBrainzCache"
    monkeypatch.setattr(musicbrainz, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(musicbrainz, "_cache_maintenance_done", False)
    unavailable = urllib.error.HTTPError(
        "https://musicbrainz.org", 503, "Service Unavailable", Message(), None
    )
    calls = 0

    def fail_after_another_process_saves_cache(request, timeout):
        nonlocal calls
        calls += 1
        if calls == 1:
            cache_dir.mkdir()
            (cache_dir / f"{release_id}.json").write_text(
                json.dumps(payload), encoding="utf-8"
            )
        raise unavailable

    with (
        patch(
            "novatag.store.musicbrainz.urllib.request.urlopen",
            side_effect=fail_after_another_process_saves_cache,
        ),
        patch("novatag.store.musicbrainz.time.sleep"),
    ):
        assert musicbrainz.download_release(release_id) == payload

    assert calls == 3


def test_download_release_ignores_cache_for_a_different_release_id(
    monkeypatch, tmp_path
):
    import json
    from email.message import Message
    from unittest.mock import patch
    import urllib.error

    from novatag.errors import novatagMusicBrainzConnectionError
    from novatag.store import musicbrainz

    release_id = "12345678-1234-5678-1234-567812345678"
    payload = {
        "id": "87654321-4321-8765-4321-876543218765",
        "media": [{"tracks": []}],
    }
    cache_dir = tmp_path / "MusicBrainzCache"
    cache_dir.mkdir()
    (cache_dir / f"{release_id}.json").write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(musicbrainz, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(musicbrainz, "_last_request_at", 0.0)
    unavailable = urllib.error.HTTPError(
        "https://musicbrainz.org", 503, "Service Unavailable", Message(), None
    )
    with (
        patch(
            "novatag.store.musicbrainz.urllib.request.urlopen", side_effect=unavailable
        ),
        patch("novatag.store.musicbrainz.time.sleep"),
        pytest.raises(novatagMusicBrainzConnectionError),
    ):
        musicbrainz.download_release(release_id)


def test_download_release_uses_fresh_cache_without_network(monkeypatch, tmp_path):
    import json
    from unittest.mock import patch

    from novatag.store import musicbrainz

    release_id = "12345678-1234-5678-1234-567812345678"
    payload = {"id": release_id, "media": [{"tracks": []}]}
    cache_dir = tmp_path / "MusicBrainzCache"
    cache_dir.mkdir()
    (cache_dir / f"{release_id}.json").write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(musicbrainz, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(musicbrainz, "_cache_maintenance_done", False)
    with patch(
        "novatag.store.musicbrainz.urllib.request.urlopen",
        side_effect=AssertionError("fresh cache should avoid a network request"),
    ):
        assert musicbrainz.download_release(release_id) == payload


def test_expired_musicbrainz_cache_is_removed_and_refreshed(monkeypatch, tmp_path):
    import json
    import os
    import time
    from unittest.mock import MagicMock, patch

    from novatag.store import musicbrainz

    release_id = "12345678-1234-5678-1234-567812345678"
    cache_dir = tmp_path / "MusicBrainzCache"
    cache_dir.mkdir()
    cached_file = cache_dir / f"{release_id}.json"
    cached_file.write_text(
        json.dumps({"id": release_id, "source": "expired"}), encoding="utf-8"
    )
    expired_time = time.time() - musicbrainz.MUSICBRAINZ_CACHE_TTL_SECONDS - 10
    os.utime(cached_file, (expired_time, expired_time))
    fresh_payload = {"id": release_id, "source": "network"}
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = json.dumps(fresh_payload).encode()
    monkeypatch.setattr(musicbrainz, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(musicbrainz, "_cache_maintenance_done", False)
    monkeypatch.setattr(musicbrainz, "_last_request_at", 0.0)
    with (
        patch(
            "novatag.store.musicbrainz.urllib.request.urlopen", return_value=response
        ),
        patch("novatag.store.musicbrainz.time.sleep"),
    ):
        assert musicbrainz.download_release(release_id) == fresh_payload

    assert cached_file.exists()
    assert json.loads(cached_file.read_text(encoding="utf-8")) == fresh_payload


def test_prune_musicbrainz_cache_removes_only_expired_json(monkeypatch, tmp_path):
    import os
    import time

    from novatag.store import musicbrainz

    cache_dir = tmp_path / "MusicBrainzCache"
    cache_dir.mkdir()
    expired = cache_dir / "expired.json"
    fresh = cache_dir / "fresh.json"
    unrelated = cache_dir / "keep.tmp"
    for path in (expired, fresh, unrelated):
        path.write_text("{}", encoding="utf-8")
    now = time.time()
    old = now - musicbrainz.MUSICBRAINZ_CACHE_TTL_SECONDS - 1
    os.utime(expired, (old, old))
    monkeypatch.setattr(musicbrainz, "app_data_directory", lambda: tmp_path)

    assert musicbrainz.prune_musicbrainz_cache(now=now) == 1
    assert not expired.exists()
    assert fresh.exists()
    assert unrelated.exists()

def test_enrichment_merges_existing_and_musicbrainz_album_artist_credits(
    monkeypatch, tmp_path
):
    from novatag.metadata import Album, Song
    from novatag.store import musicbrainz

    album = Album(
        "Wanda Sá", "", "", album_artists=["Wanda Sá", "Roberto Menescal"]
    )
    song = Song(
        album=album,
        track_number=TrackNumber(1),
        track_total=1,
        disc_number=DiscNumber(1),
        disc_total=1,
        title="Track",
        artist="Wanda Sá",
        release_date="2006-01-01",
        genre="MPB",
        album_name="Swingueira",
        content_id=1,
        collection_id=2,
        rating="notExplicit",
        media_kind="song",
        compilation=False,
        artists=["Wanda Sá", "Guest Artist"],
        artist_ids=["wanda-id", "guest-id"],
    )
    audio_file = tmp_path / "01 - Track.m4a"
    audio_file.touch()
    payload = {
        "artist-credit": [{"name": "Wanda Sá", "artist": {"id": "wanda-id"}}],
        "media": [
            {
                "position": 1,
                "tracks": [
                    {
                        "position": 1,
                        "recording": {
                            "artist-credit": [
                                {"name": "Wanda Sá", "artist": {"id": "wanda-id"}}
                            ]
                        },
                    }
                ],
            }
        ],
    }
    monkeypatch.setattr(musicbrainz, "read_release_id", lambda _: "release-id")
    monkeypatch.setattr(musicbrainz, "download_release", lambda _: payload)
    musicbrainz.enrich_songs_with_musicbrainz([song], [audio_file])
    assert song.artists == ["Wanda Sá", "Guest Artist"]
    assert song.artist_ids == ["wanda-id", "guest-id"]
    assert song.album_artists == ["Wanda Sá", "Roberto Menescal"]
