from novatag.store.album_search import AlbumCandidate
from novatag.store.album_search import candidate_track_match_is_acceptable
from novatag.store.album_search import LocalAlbum
from novatag.store.album_search import LocalTrack
from novatag.store.album_search import rank_album_candidates
from novatag.store.album_search import score_album_candidate
from novatag.store.album_search import select_confident_candidate


def candidate(
    collection_id: int, track_count: int = 2, title: str | None = None
) -> AlbumCandidate:
    return AlbumCandidate(
        collection_id=collection_id,
        title=title or f"Edition {collection_id}",
        artist="Example Artist",
        track_count=track_count,
        release_date="2024-01-01",
        country="US",
        url=f"https://music.apple.com/us/album/example/{collection_id}",
        raw={},
    )


def test_score_prefers_matching_track_count_titles_and_durations():
    local = [
        LocalTrack("First Song", 1, 1, 180000),
        LocalTrack("Second Song", 1, 2, 200000),
    ]
    apple = [
        {
            "discNumber": 1,
            "trackNumber": 1,
            "trackName": "First Song",
            "trackTimeMillis": 181000,
        },
        {
            "discNumber": 1,
            "trackNumber": 2,
            "trackName": "Second Song",
            "trackTimeMillis": 199000,
        },
    ]
    result = score_album_candidate(
        candidate(10),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Edition 10",
        local_year=2024,
    )
    assert result.score == 100
    assert result.matched_tracks == 2
    assert result.duration_matches == 2
    assert result.track_count_match
    assert result.album_title_match is True


def test_score_normalizes_case_accents_and_punctuation():
    local = [LocalTrack("Beyoncé - Déjà Vu", 1, 1)]
    apple = [{"discNumber": 1, "trackNumber": 1, "trackName": "Beyonce Deja Vu"}]
    result = score_album_candidate(
        candidate(11, 1),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Edition 11",
    )
    assert result.matched_tracks == 1
    assert result.score == 90


def test_score_ignores_optional_featured_artist_title_annotations():
    local = [
        LocalTrack("Shut Up", 1, 1),
        LocalTrack("Heater", 1, 2),
        LocalTrack("Original Business", 1, 3),
    ]
    apple = [
        {"discNumber": 1, "trackNumber": 1, "trackName": "Shut Up (feat. Suku)"},
        {
            "discNumber": 1,
            "trackNumber": 2,
            "trackName": "Heater [feat. Example Artist]",
        },
        {
            "discNumber": 1,
            "trackNumber": 3,
            "trackName": "Original Business (featuring Example MC)",
        },
    ]
    result = score_album_candidate(
        candidate(12, 3),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Edition 12",
        local_year=2024,
    )
    assert result.matched_tracks == 3
    assert result.score == 95
    assert select_confident_candidate([result]) is result


def test_score_accepts_matching_explicit_featured_artist_credits():
    local = [LocalTrack("Shut Up (feat. Suku)", 1, 1)]
    apple = [{"discNumber": 1, "trackNumber": 1, "trackName": "Shut Up (feat. Suku)"}]
    result = score_album_candidate(
        candidate(13, 1),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Edition 13",
        local_year=2024,
    )

    assert result.matched_tracks == 1
    assert result.score == 95
    assert select_confident_candidate([result]) is result


def test_score_ignores_different_explicit_featured_artist_annotations():
    local = [LocalTrack("Shut Up (feat. Suku)", 1, 1)]
    apple = [
        {"discNumber": 1, "trackNumber": 1, "trackName": "Shut Up (feat. Guest Artist)"}
    ]
    result = score_album_candidate(
        candidate(14, 1),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Edition 14",
    )
    assert result.matched_tracks == 1
    assert result.score == 90
    assert select_confident_candidate([result]) is result


def test_track_title_normalization_ignores_descriptive_annotations():
    from novatag.store.album_search import _normalize_track_title

    core = _normalize_track_title("Song")
    variants = (
        "Song (feat. Guest)",
        "Song (Remix by Artist)",
        "Song (Artist Remix)",
        "Song (Live)",
        "Song [Live Version]",
        "Song - Live",
        "Song - Remix by Artist",
    )
    assert all(_normalize_track_title(value) == core for value in variants)


def test_album_title_normalization_ignores_edition_annotations():
    from novatag.store.album_search import _normalize_album_title

    core = _normalize_album_title("Example Album")
    variants = (
        "Example Album (Deluxe Edition)",
        "Example Album [Remastered]",
        "Example Album - Expanded Edition",
        "Example Album (2024 Anniversary Edition)",
        "Example Album (Single)",
        "Example Album: Single",
        "Example Album (Soundtrack from the Motion Picture)",
        "Example Album: Soundtrack from the Motion Picture",
        "Example Album (Original Soundtrack)",
        "Example Album (Original Motion Picture Soundtrack)",
        "Example Album (Music from the Motion Picture)",
        "Example Album (EP)",
    )
    assert all(_normalize_album_title(value) == core for value in variants)


def test_album_title_normalization_preserves_meaningful_parenthetical_title_text():
    from novatag.store.album_search import _normalize_album_title

    assert _normalize_album_title(
        "Everything (But the Girl)"
    ) != _normalize_album_title("Everything")
    assert _normalize_album_title("Album (Part Two)") != _normalize_album_title("Album")


def test_album_edition_annotation_does_not_block_confident_core_match():
    local = [LocalTrack("Track One", 1, 1)]
    apple = [{"discNumber": 1, "trackNumber": 1, "trackName": "Track One"}]
    result = score_album_candidate(
        candidate(15, 1, title="Example Album (Deluxe Edition)"),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Example Album",
    )

    assert result.album_title_match is True
    assert result.matched_tracks == 1
    assert result.score == 90
    assert select_confident_candidate([result]) is result


def test_soundtrack_suffix_variants_allow_confident_album_match():
    local = [
        LocalTrack("Main Theme", 1, 1, 180000),
        LocalTrack("Second Theme", 1, 2, 210000),
    ]
    apple = [
        {
            "discNumber": 1,
            "trackNumber": 1,
            "trackName": "Main Theme",
            "trackTimeMillis": 180000,
        },
        {
            "discNumber": 1,
            "trackNumber": 2,
            "trackName": "Second Theme",
            "trackTimeMillis": 210000,
        },
    ]
    result = score_album_candidate(
        candidate(
            16,
            2,
            title="Dune: Part Three (Original Motion Picture Soundtrack)",
        ),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Dune: Part Three",
        local_year=2024,
    )

    assert result.album_title_match is True
    assert result.matched_tracks == 2
    assert result.duration_matches == 2
    assert result.score == 100
    assert select_confident_candidate([result]) is result


def test_rank_keeps_candidates_ordered_by_evidence_without_selecting_one():
    local = [LocalTrack("First Song", 1, 1), LocalTrack("Second Song", 1, 2)]
    candidates = [candidate(20), candidate(21, 3)]
    tracks = {
        20: [
            {"discNumber": 1, "trackNumber": 1, "trackName": "Wrong"},
            {"discNumber": 1, "trackNumber": 2, "trackName": "Wrong"},
        ],
        21: [
            {"discNumber": 1, "trackNumber": 1, "trackName": "First Song"},
            {"discNumber": 1, "trackNumber": 2, "trackName": "Second Song"},
        ],
    }
    ranked = rank_album_candidates(
        candidates,
        local,
        tracks,
        local_album_artist="Example Artist",
        local_album_title="Edition 21",
    )
    assert [item.candidate.collection_id for item in ranked] == [21, 20]
    assert ranked[0].matched_tracks == 2


def test_missing_duration_is_neutral():
    local = [LocalTrack("First Song", 1, 1)]
    apple = [{"discNumber": 1, "trackNumber": 1, "trackName": "First Song"}]
    result = score_album_candidate(
        candidate(30, 1),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Edition 30",
    )
    assert result.score == 90
    assert result.duration_matches == 0


def test_select_confident_candidate_requires_clear_margin_and_complete_evidence():
    local = [LocalTrack("First Song", 1, 1), LocalTrack("Second Song", 1, 2)]
    apple = [
        {"discNumber": 1, "trackNumber": 1, "trackName": "First Song"},
        {"discNumber": 1, "trackNumber": 2, "trackName": "Second Song"},
    ]
    best = score_album_candidate(
        candidate(40),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Edition 40",
    )
    close = score_album_candidate(
        candidate(41, title="Edition 40"),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Edition 40",
    )
    assert select_confident_candidate([best, close]) is None
    assert select_confident_candidate([best]) is best


def test_select_confident_candidate_rejects_album_artist_mismatch():
    local = [LocalTrack("First Song", 1, 1), LocalTrack("Second Song", 1, 2)]
    apple = [
        {"discNumber": 1, "trackNumber": 1, "trackName": "First Song"},
        {"discNumber": 1, "trackNumber": 2, "trackName": "Second Song"},
    ]
    result = score_album_candidate(
        candidate(42),
        local,
        apple,
        local_album_artist="Different Artist",
        local_album_title="Edition 42",
    )
    assert select_confident_candidate([result]) is None


def test_release_year_is_corroborating_evidence_not_a_hard_rejection():
    local = [LocalTrack("First Song", 1, 1), LocalTrack("Second Song", 1, 2)]
    apple = [
        {"discNumber": 1, "trackNumber": 1, "trackName": "First Song"},
        {"discNumber": 1, "trackNumber": 2, "trackName": "Second Song"},
    ]
    result = score_album_candidate(
        candidate(43),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Edition 43",
        local_year=2018,
    )
    assert result.year_match is False
    assert select_confident_candidate([result]) is result


def test_duplicate_track_positions_prevent_automatic_selection():
    local = [
        LocalTrack("Same Track", 1, 1),
        LocalTrack("Same Track", 1, 1),
    ]
    apple = [{"discNumber": 1, "trackNumber": 1, "trackName": "Same Track"}]
    result = score_album_candidate(
        candidate(44),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Edition 44",
    )
    assert result.matched_tracks == 2
    assert not result.positions_unambiguous
    assert select_confident_candidate([result]) is None


def test_album_title_mismatch_prevents_automatic_selection():
    local = [LocalTrack("First Song", 1, 1), LocalTrack("Second Song", 1, 2)]
    apple = [
        {"discNumber": 1, "trackNumber": 1, "trackName": "First Song"},
        {"discNumber": 1, "trackNumber": 2, "trackName": "Second Song"},
    ]
    result = score_album_candidate(
        candidate(45),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Different Album",
    )
    assert result.album_title_match is False
    assert select_confident_candidate([result]) is None


def test_duplicate_apple_track_positions_prevent_automatic_selection():
    local = [LocalTrack("First Song", 1, 1), LocalTrack("Second Song", 1, 2)]
    apple = [
        {"discNumber": 1, "trackNumber": 1, "trackName": "First Song"},
        {"discNumber": 1, "trackNumber": 1, "trackName": "First Song"},
    ]
    result = score_album_candidate(
        candidate(46),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Edition 46",
    )
    assert not result.positions_unambiguous
    assert select_confident_candidate([result]) is None


def test_discovery_searches_full_title_and_year_variants(monkeypatch, tmp_path):
    from novatag.store import album_search

    audio = tmp_path / "01 - First Song.m4a"
    audio.touch()
    local = album_search.LocalAlbum(
        tmp_path,
        "Example Artist",
        "Example Album",
        (LocalTrack("First Song", 1, 1),),
        (audio,),
        2024,
    )
    queries = []

    def search(term, country="us", limit=50, *, attribute=None):
        queries.append((term, attribute, country))
        return []

    monkeypatch.setattr(album_search, "inspect_local_album", lambda folder: local)
    monkeypatch.setattr(album_search, "search_artist_ids", lambda *args, **kwargs: [])
    monkeypatch.setattr(album_search, "search_album_candidates", search)
    monkeypatch.setattr(
        album_search, "search_track_album_candidates", lambda *args, **kwargs: []
    )
    result, ranked = album_search.discover_album_editions(tmp_path)

    assert result is local
    assert ranked == []
    assert {(term, attribute) for term, attribute, _ in queries} == {
        ("Example Artist Example Album", None),
        ("Example Album", "albumTerm"),
        ("Example Artist Example Album 2024", None),
        ("Example Album", None),
    }
    assert {storefront for _, _, storefront in queries} == {
        "us",
        "br",
        "pt",
        "gb",
        "es",
        "sa",
    }


def test_track_title_normalization_ignores_medley_and_pot_pourri_labels():
    from novatag.store.album_search import _normalize_track_title

    core = _normalize_track_title("Samba de Janeiro")
    assert _normalize_track_title("Samba de Janeiro (Medley)") == core
    assert _normalize_track_title("Samba de Janeiro - Medley") == core
    assert _normalize_track_title("Samba de Janeiro (Pot-Pourri)") == core
    assert _normalize_track_title("Samba de Janeiro - Pot-Pourri") == core
    assert _normalize_track_title("Samba de Janeiro (feat. Guest Artist)") == core
    assert _normalize_track_title("Medley of Samba Classics") != core


def test_track_title_normalization_keeps_non_annotation_words():
    from novatag.store.album_search import _normalize_track_title

    assert _normalize_track_title("Medley of Samba Classics") == "medleyofsambaclassics"


def test_lookup_apple_music_url_requires_official_album_url(tmp_path):
    from novatag.store.album_search import lookup_album_candidate_url

    local = LocalAlbum(
        tmp_path,
        "Example Artist",
        "Example Album",
        (LocalTrack("First Song", 1, 1),),
        (),
        2024,
    )
    try:
        lookup_album_candidate_url("https://example.com/us/album/example/123", local)
    except ValueError as error:
        assert "official" in str(error)
    else:
        raise AssertionError("A non-Apple URL must be rejected")


def test_lookup_apple_music_url_verifies_track_positions(monkeypatch, tmp_path):
    from novatag.store import album_search

    local = LocalAlbum(
        tmp_path,
        "Example Artist",
        "Example Album",
        (LocalTrack("First Song", 1, 1),),
        (),
        2024,
    )
    requested = []

    def request(url):
        requested.append(url)
        return {
            "results": [
                {
                    "wrapperType": "collection",
                    "collectionId": 123,
                    "collectionName": "Example Album",
                    "artistName": "Example Artist",
                    "trackCount": 1,
                    "releaseDate": "2024-01-01",
                },
                {
                    "wrapperType": "track",
                    "collectionId": 123,
                    "discNumber": 1,
                    "trackNumber": 1,
                    "trackName": "First Song (Medley)",
                },
            ]
        }

    monkeypatch.setattr(album_search, "_request_json", request)
    result = album_search.lookup_album_candidate_url(
        "https://music.apple.com/sa/album/example/123?uo=4", local
    )

    assert result.candidate.collection_id == 123
    assert result.matched_tracks == 1
    assert result.track_count_match
    assert "country=sa" in requested[0]


def test_lookup_apple_music_url_rejects_mismatched_track_listing(monkeypatch, tmp_path):
    from novatag.store import album_search

    local = LocalAlbum(
        tmp_path,
        "Example Artist",
        "Example Album",
        (LocalTrack("First Song", 1, 1),),
        (),
        2024,
    )
    monkeypatch.setattr(
        album_search,
        "_request_json",
        lambda url: {
            "results": [
                {
                    "wrapperType": "collection",
                    "collectionId": 123,
                    "collectionName": "Example Album",
                    "artistName": "Example Artist",
                    "trackCount": 1,
                    "releaseDate": "2024-01-01",
                },
                {
                    "wrapperType": "track",
                    "collectionId": 123,
                    "discNumber": 1,
                    "trackNumber": 1,
                    "trackName": "Different Song",
                },
            ]
        },
    )
    try:
        album_search.lookup_album_candidate_url(
            "https://music.apple.com/us/album/example/123", local
        )
    except ValueError as error:
        assert "1 track mismatch(es)" in str(error)
        assert "disc 1, track 1" in str(error)
        assert "local='First Song'" in str(error)
        assert "Apple='Different Song'" in str(error)
    else:
        raise AssertionError("A mismatched album URL must be rejected")


def test_discovery_uses_exact_artist_catalogue_when_text_search_misses(
    monkeypatch, tmp_path
):
    from novatag.store import album_search

    audio = tmp_path / "01 - Shut Up.m4a"
    audio.touch()
    local = LocalAlbum(
        tmp_path,
        "Chase & Status",
        "RTRN II JUNGLE",
        (LocalTrack("Shut Up", 1, 1, 210000),),
        (audio,),
        2019,
    )
    target = AlbumCandidate(
        collection_id=1460813009,
        title="RTRN II JUNGLE",
        artist="Chase & Status",
        track_count=1,
        release_date="2019-04-26",
        country="US",
        url="https://music.apple.com/us/album/rtrn-ii-jungle/1460813009",
        raw={},
    )
    monkeypatch.setattr(album_search, "inspect_local_album", lambda folder: local)
    monkeypatch.setattr(
        album_search,
        "search_artist_ids",
        lambda term, country="us", limit=25: (
            [(121546679, "Chase & Status")] if "chase" in term.casefold() else []
        ),
    )
    monkeypatch.setattr(
        album_search,
        "lookup_artist_albums",
        lambda artist_id, country="us", limit=200: [target],
    )
    monkeypatch.setattr(
        album_search, "search_album_candidates", lambda *args, **kwargs: []
    )
    monkeypatch.setattr(
        album_search, "search_track_album_candidates", lambda *args, **kwargs: []
    )
    monkeypatch.setattr(
        album_search,
        "lookup_album_tracks",
        lambda collection_id, country="us": [
            {
                "wrapperType": "track",
                "discNumber": 1,
                "trackNumber": 1,
                "trackName": "Shut Up",
                "trackTimeMillis": 210000,
            }
        ],
    )

    result, ranked = album_search.discover_album_editions(tmp_path)

    assert result is local
    assert len(ranked) == 1
    assert ranked[0].candidate.collection_id == 1460813009
    assert ranked[0].matched_tracks == 1
    assert ranked[0].album_title_match is True
    assert ranked[0].album_artist_match is True


def test_search_artist_ids_rejects_similar_but_not_exact_artist_names(monkeypatch):
    from novatag.store import album_search

    monkeypatch.setattr(
        album_search,
        "_request_json",
        lambda url: {
            "results": [
                {"wrapperType": "artist", "artistId": 10, "artistName": "Chase"},
                {
                    "wrapperType": "artist",
                    "artistId": 11,
                    "artistName": "Chase & Status",
                },
                {
                    "wrapperType": "artist",
                    "artistId": 12,
                    "artistName": "Chase & Status Remixers",
                },
            ]
        },
    )

    assert album_search.search_artist_ids("Chase & Status") == [(11, "Chase & Status")]


def test_lookup_artist_albums_uses_id_lookup_and_filters_non_albums(monkeypatch):
    from novatag.store import album_search

    requested = []

    def request(url):
        requested.append(url)
        return {
            "results": [
                {"wrapperType": "artist", "artistId": 11, "artistName": "Example"},
                {
                    "wrapperType": "collection",
                    "collectionType": "Album",
                    "collectionId": 20,
                    "collectionName": "Example Album",
                    "artistName": "Example",
                    "trackCount": 8,
                },
                {
                    "wrapperType": "collection",
                    "collectionType": "Music Video",
                    "collectionId": 21,
                    "collectionName": "Video",
                    "artistName": "Example",
                    "trackCount": 1,
                },
            ]
        }

    monkeypatch.setattr(album_search, "_request_json", request)
    found = album_search.lookup_artist_albums(11, country="fr")

    assert "id=11" in requested[0]
    assert "entity=album" in requested[0]
    assert "country=fr" in requested[0]
    assert [item.collection_id for item in found] == [20]


def test_track_search_recovers_album_by_collection_id(monkeypatch):
    from novatag.store import album_search

    def request(url):
        return {
            "results": [
                {
                    "wrapperType": "track",
                    "trackName": "Original Business",
                    "artistName": "Chase & Status",
                    "collectionArtistName": "Chase & Status",
                    "collectionId": 1460813009,
                    "collectionName": "RTRN II JUNGLE",
                    "trackCount": 12,
                    "releaseDate": "2019-04-26",
                    "collectionViewUrl": "https://music.apple.com/us/album/rtrn-ii-jungle/1460813009",
                },
                {
                    "wrapperType": "track",
                    "trackName": "Original Business",
                    "artistName": "Different Artist",
                    "collectionArtistName": "Different Artist",
                    "collectionId": 999,
                    "collectionName": "Different Album",
                    "trackCount": 1,
                },
                {
                    "wrapperType": "track",
                    "trackName": "Different Song",
                    "artistName": "Chase & Status",
                    "collectionId": 998,
                    "collectionName": "Different Album",
                    "trackCount": 1,
                },
            ]
        }

    monkeypatch.setattr(album_search, "_request_json", request)
    found = album_search.search_track_album_candidates(
        "Original Business", "Chase & Status"
    )
    assert len(found) == 1
    assert found[0].collection_id == 1460813009
    assert found[0].title == "RTRN II JUNGLE"


def test_discovery_uses_song_index_when_artist_and_album_search_miss(
    monkeypatch, tmp_path
):
    from novatag.store import album_search

    audio = tmp_path / "01 - Original Business.m4a"
    audio.touch()
    local = LocalAlbum(
        tmp_path,
        "Chase & Status",
        "RTRN II JUNGLE",
        (LocalTrack("Original Business", 1, 1, 240000),),
        (audio,),
        2019,
    )
    target = AlbumCandidate(
        collection_id=1460813009,
        title="RTRN II JUNGLE",
        artist="Chase & Status",
        track_count=1,
        release_date="2019-04-26",
        country="US",
        url="https://music.apple.com/us/album/rtrn-ii-jungle/1460813009",
        raw={},
    )
    monkeypatch.setattr(album_search, "inspect_local_album", lambda folder: local)
    monkeypatch.setattr(album_search, "search_artist_ids", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        album_search, "search_album_candidates", lambda *args, **kwargs: []
    )
    monkeypatch.setattr(
        album_search, "search_track_album_candidates", lambda *args, **kwargs: [target]
    )
    monkeypatch.setattr(
        album_search,
        "lookup_album_tracks",
        lambda collection_id, country="us": [
            {
                "wrapperType": "track",
                "discNumber": 1,
                "trackNumber": 1,
                "trackName": "Original Business",
                "trackTimeMillis": 240000,
            }
        ],
    )
    _, ranked = album_search.discover_album_editions(tmp_path)
    assert len(ranked) == 1
    assert ranked[0].candidate.collection_id == 1460813009
    assert ranked[0].matched_tracks == 1


def test_full_core_match_is_automatic_despite_different_album_artist_credit():
    local = [
        LocalTrack("First Song", 1, 1, 180000),
        LocalTrack("Second Song", 1, 2, 200000),
    ]
    apple = [
        {
            "discNumber": 1,
            "trackNumber": 1,
            "trackName": "First Song",
            "trackTimeMillis": 180000,
        },
        {
            "discNumber": 1,
            "trackNumber": 2,
            "trackName": "Second Song",
            "trackTimeMillis": 200000,
        },
    ]
    result = score_album_candidate(
        candidate(900, 2, title="Swingueira"),
        local,
        apple,
        local_album_artist="Wanda Sá & Roberto Menescal",
        local_album_title="Swingueira",
        local_year=2024,
    )
    assert result.album_artist_match is False
    assert result.score == 100
    assert select_confident_candidate([result]) is result


def test_low_scoring_second_candidate_does_not_block_full_core_match():
    local = [
        LocalTrack("First Song", 1, 1, 180000),
        LocalTrack("Second Song", 1, 2, 200000),
    ]
    apple = [
        {
            "discNumber": 1,
            "trackNumber": 1,
            "trackName": "First Song",
            "trackTimeMillis": 180000,
        },
        {
            "discNumber": 1,
            "trackNumber": 2,
            "trackName": "Second Song",
            "trackTimeMillis": 200000,
        },
    ]
    best = score_album_candidate(
        candidate(901, 2, title="Swingueira"),
        local,
        apple,
        local_album_artist="Wanda Sá & Roberto Menescal",
        local_album_title="Swingueira",
        local_year=2006,
    )
    weak = score_album_candidate(
        candidate(902, 1, title="Unrelated Album"),
        local,
        [{"discNumber": 1, "trackNumber": 1, "trackName": "Unrelated Track"}],
        local_album_artist="Wanda Sá",
        local_album_title="Swingueira",
        local_year=2002,
    )
    assert weak.score < 60
    assert select_confident_candidate([best, weak]) is best


def test_track_title_normalization_ignores_leading_and_extended_medley_labels():
    from novatag.store.album_search import _normalize_track_title

    core = _normalize_track_title("Samba de Janeiro")
    for annotated in (
        "Pot-pourri: Samba de Janeiro",
        "Pot Pourri - Samba de Janeiro",
        "Medley: Samba de Janeiro",
        "Samba de Janeiro (Medley of classics)",
        "Samba de Janeiro - Pot-pourri de samba",
        "Samba de Janeiro / Medley",
    ):
        assert _normalize_track_title(annotated) == core


def test_track_title_normalization_keeps_medley_as_part_of_core_title():
    from novatag.store.album_search import _normalize_track_title

    assert _normalize_track_title("Medley of Samba Classics") == (
        "medleyofsambaclassics"
    )


def test_minor_spelling_difference_is_accepted_only_with_strong_album_evidence():
    local = [
        LocalTrack(f"Track {index}", 1, index, 180000 + index * 1000)
        for index in range(1, 15)
    ]
    apple = [
        {
            "discNumber": 1,
            "trackNumber": index,
            "trackName": "Trak 14" if index == 14 else f"Track {index}",
            "trackTimeMillis": 180000 + index * 1000 if index < 14 else 240000,
        }
        for index in range(1, 15)
    ]
    result = score_album_candidate(
        candidate(990, 14, title="Apoteose Ao Samba"),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Apoteose Ao Samba",
        local_year=2024,
    )
    assert result.matched_tracks == 13
    assert result.duration_compared == 14
    assert result.duration_matches == 13
    assert select_confident_candidate([result]) is result


def test_single_title_difference_is_not_accepted_without_strong_duration_evidence():
    local = [
        LocalTrack(f"Track {index}", 1, index, 180000 + index * 1000)
        for index in range(1, 15)
    ]
    apple = [
        {
            "discNumber": 1,
            "trackNumber": index,
            "trackName": "Different Song" if index == 14 else f"Track {index}",
            "trackTimeMillis": 180000 + index * 1000 if index < 12 else 240000,
        }
        for index in range(1, 15)
    ]
    result = score_album_candidate(
        candidate(991, 14, title="Apoteose Ao Samba"),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Apoteose Ao Samba",
        local_year=2024,
    )
    assert result.matched_tracks == 13
    assert result.duration_matches == 11
    assert select_confident_candidate([result]) is None


def test_minor_spelling_difference_is_accepted_by_shared_review_gate():
    local = [
        LocalTrack(f"Track {index}", 1, index, 180000 + index * 1000)
        for index in range(1, 15)
    ]
    apple = [
        {
            "discNumber": 1,
            "trackNumber": index,
            "trackName": "Trak 14" if index == 14 else f"Track {index}",
            "trackTimeMillis": 180000 + index * 1000 if index < 14 else 240000,
        }
        for index in range(1, 15)
    ]
    result = score_album_candidate(
        candidate(992, 14, title="Apoteose Ao Samba"),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Apoteose Ao Samba",
        local_year=2024,
    )
    from novatag.store.album_search import candidate_track_match_is_acceptable

    assert candidate_track_match_is_acceptable(result)
    assert result.track_mismatches == (
        "disc 1, track 14: local='Track 14' (core='track14'); "
        "Apple='Trak 14' (core='trak14')",
    )


def test_golden_explicit_and_clean_versions_match_and_wrong_count_ranks_lower():
    titles = [
        "Standing Next to You",
        "Yes or No",
        "Seven",
        "3D",
        "Please Don't Change",
        "Hate You",
        "Somebody",
        "Too Sad to Dance",
        "Shot Glass of Tears",
        "Closer to You",
        "Seven",
    ]
    local = [
        LocalTrack(title, 1, index, 180000 + index * 1000)
        for index, title in enumerate(titles, 1)
    ]
    apple = [
        {
            "discNumber": 1,
            "trackNumber": index,
            "trackName": (
                "Seven (Explicit Ver.)"
                if index == 3
                else "Seven (Clean Ver.)"
                if index == 11
                else title
            ),
            "trackTimeMillis": 180000 + index * 1000,
        }
        for index, title in enumerate(titles, 1)
    ]
    correct = score_album_candidate(
        candidate(1001, 11, title="GOLDEN"),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="GOLDEN",
        local_year=2024,
    )
    expanded_tracks = apple + [
        {
            "discNumber": 1,
            "trackNumber": index,
            "trackName": f"Bonus Track {index}",
            "trackTimeMillis": 200000 + index * 1000,
        }
        for index in range(12, 15)
    ]
    expanded = score_album_candidate(
        candidate(1002, 14, title="GOLDEN"),
        local,
        expanded_tracks,
        local_album_artist="Example Artist",
        local_album_title="GOLDEN",
        local_year=2024,
    )

    assert correct.matched_tracks == 11
    assert correct.track_mismatches == ()
    assert correct.score == 100
    assert expanded.track_count_match is False
    assert correct.score - expanded.score >= 8
    assert select_confident_candidate([correct, expanded]) is correct


def test_dynamic_parenthetical_suffix_is_inferred_from_matching_core_and_album_evidence():
    local = [
        LocalTrack("First Song", 1, 1, 180000),
        LocalTrack("Second Song", 1, 2, 200000),
        LocalTrack("Third Song", 1, 3, 220000),
    ]
    apple = [
        {"discNumber": 1, "trackNumber": 1, "trackName": "First Song"},
        {
            "discNumber": 1,
            "trackNumber": 2,
            "trackName": "Second Song (Recorded for the film)",
        },
        {"discNumber": 1, "trackNumber": 3, "trackName": "Third Song"},
    ]
    apple[0]["trackTimeMillis"] = 180000
    apple[1]["trackTimeMillis"] = 200000
    apple[2]["trackTimeMillis"] = 220000
    result = score_album_candidate(
        candidate(1003, 3, title="Example Album"),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Example Album",
        local_year=2024,
    )

    assert result.matched_tracks == 2
    assert result.track_title_similarities == (1.0,)
    assert candidate_track_match_is_acceptable(result)


def test_multiple_minor_spelling_differences_are_accepted_with_full_corroboration():
    local_titles = [
        "Lua do Meus Sonhos",
        "Another Song",
        "Third Song",
        "Fourth Song",
    ]
    apple_titles = [
        "Lua dos Meus Sonhos",
        "Anothr Song",
        "Third Song",
        "Fourth Song",
    ]
    local = [
        LocalTrack(title, 1, index, 180000 + index * 1000)
        for index, title in enumerate(local_titles, 1)
    ]
    apple = [
        {
            "discNumber": 1,
            "trackNumber": index,
            "trackName": title,
            "trackTimeMillis": 180000 + index * 1000,
        }
        for index, title in enumerate(apple_titles, 1)
    ]
    result = score_album_candidate(
        candidate(1004, 4, title="Example Album"),
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Example Album",
        local_year=2024,
    )

    assert result.matched_tracks == 2
    assert len(result.track_title_similarities) == 2
    assert all(value >= 0.90 for value in result.track_title_similarities)
    assert candidate_track_match_is_acceptable(result)
    assert select_confident_candidate([result]) is result



def test_single_track_candidate_matches_recording_artist_and_duration():
    from novatag.store.album_search import score_single_track_candidate

    recording = AlbumCandidate(
        collection_id=500,
        title="Example Album",
        artist="Example Artist",
        track_count=12,
        release_date="2024-01-01",
        country="US",
        url="https://music.apple.com/us/album/example/500",
        raw={
            "trackId": 9001,
            "trackName": "Example Song (Extended Mix)",
            "artistName": "Example Artist",
            "trackNumber": 4,
            "discNumber": 1,
            "trackTimeMillis": 240000,
        },
        track_id=9001,
    )
    local = LocalTrack("Example Song (Extended Mix)", 1, 1, 240500, "Example Artist")

    result = score_single_track_candidate(recording, local, "Example Artist")

    assert result.single_track_match
    assert result.matched_tracks == 1
    assert result.score == 100
    assert select_confident_candidate([result]) is result


def test_single_track_candidate_rejects_remix_vs_original():
    from novatag.store.album_search import score_single_track_candidate

    recording = AlbumCandidate(
        collection_id=501,
        title="Example Album",
        artist="Example Artist",
        track_count=12,
        release_date="2024-01-01",
        country="US",
        url="https://music.apple.com/us/album/example/501",
        raw={
            "trackId": 9002,
            "trackName": "Example Song (Remix)",
            "artistName": "Example Artist",
            "trackNumber": 4,
            "discNumber": 1,
            "trackTimeMillis": 240000,
        },
        track_id=9002,
    )
    local = LocalTrack("Example Song", 1, 1, 240000, "Example Artist")

    result = score_single_track_candidate(recording, local, "Example Artist")

    assert result.matched_tracks == 0
    assert "recording version differs" in " ".join(result.reasons)
    assert select_confident_candidate([result]) is None


def test_album_candidate_matching_rejects_remix_version_mismatch():
    result = score_album_candidate(
        candidate(502, track_count=1),
        [LocalTrack("Example Song", 1, 1, 180000)],
        [
            {
                "discNumber": 1,
                "trackNumber": 1,
                "trackName": "Example Song (Live)",
                "trackTimeMillis": 180000,
            }
        ],
        local_album_artist="Example Artist",
        local_album_title="Edition 502",
    )
    assert result.matched_tracks == 0
    assert "recording version differs" in result.track_mismatches[0]



def test_search_track_candidates_keeps_apple_recording_and_collection_ids(monkeypatch):
    from novatag.store import album_search

    monkeypatch.setattr(
        album_search,
        "_request_json",
        lambda url: {
            "results": [
                {
                    "wrapperType": "track",
                    "trackId": 901,
                    "collectionId": 501,
                    "collectionName": "Release",
                    "collectionArtistName": "Album Artist",
                    "artistName": "Track Artist",
                    "trackCount": 8,
                    "trackNumber": 3,
                    "discNumber": 1,
                    "trackTimeMillis": 180000,
                    "collectionViewUrl": "https://music.apple.com/br/album/release/501",
                    "releaseDate": "2024-01-01",
                }
            ]
        },
    )

    results = album_search.search_track_candidates(
        "Track", "Track Artist", country="br"
    )

    assert len(results) == 1
    assert results[0].track_id == 901
    assert results[0].collection_id == 501
    assert results[0].raw["_novatag_storefront"] == "br"


def test_single_track_auto_selection_requires_close_duration():
    from novatag.store.album_search import score_single_track_candidate

    recording = AlbumCandidate(
        collection_id=503,
        title="Example Album",
        artist="Example Artist",
        track_count=10,
        release_date="2024-01-01",
        country="US",
        url="https://music.apple.com/us/album/example/503",
        raw={
            "trackId": 9003,
            "trackName": "Example Song",
            "artistName": "Example Artist",
            "trackNumber": 2,
            "discNumber": 1,
            "trackTimeMillis": 190000,
        },
        track_id=9003,
    )
    local = LocalTrack("Example Song", 1, 1, 195000, "Example Artist")
    result = score_single_track_candidate(recording, local, "Example Artist")

    assert result.matched_tracks == 1
    assert result.score == 90
    assert select_confident_candidate([result]) is None
