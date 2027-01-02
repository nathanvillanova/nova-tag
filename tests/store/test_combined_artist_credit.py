from novatag.store.album_search import AlbumCandidate
from novatag.store.album_search import LocalTrack
from novatag.store.album_search import score_album_candidate
from novatag.store.album_search import select_confident_candidate


def test_album_artist_matches_local_identity_inside_combined_apple_credit():
    local = [LocalTrack("First Song", 1, 1)]
    apple = [{"discNumber": 1, "trackNumber": 1, "trackName": "First Song"}]
    combined = AlbumCandidate(
        collection_id=17,
        title="Edition 17",
        artist="Example Artist & Guest Artist",
        track_count=1,
        release_date="2024-01-01",
        country="US",
        url="https://music.apple.com/us/album/example/17",
        raw={},
    )

    result = score_album_candidate(
        combined,
        local,
        apple,
        local_album_artist="Example Artist",
        local_album_title="Edition 17",
    )

    assert result.album_artist_match is True
    assert result.score == 90
    assert select_confident_candidate([result]) is result
