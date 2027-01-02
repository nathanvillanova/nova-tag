from novatag.store.duckduckgo import extract_apple_music_links


def test_extracts_apple_music_album_url_from_duckduckgo_redirect():
    html = (
        '<a class="result__a" href="//duckduckgo.com/l/?uddg='
        "https%3A%2F%2Fmusic.apple.com%2Fus%2Falbum%2Fexample%2F1694391509"
        '&amp;rut=abc">Apple Music</a>'
    )
    links = extract_apple_music_links(html, "Apple Music Example")
    assert len(links) == 1
    assert links[0].item_id == 1694391509
    assert links[0].item_type == "album"
    assert links[0].storefront == "us"


def test_extracts_song_id_and_deduplicates_results():
    html = """
    <a href="https://music.apple.com/gb/song/example/1694391518">Song</a>
    <a href="https://music.apple.com/gb/song/example/1694391518?i=1694391518">Song again</a>
    """
    links = extract_apple_music_links(html, "Apple Music Example")
    assert len(links) == 1
    assert links[0].item_id == 1694391518
    assert links[0].item_type == "song"
    assert links[0].storefront == "gb"


def test_rejects_non_apple_hosts_and_invalid_paths():
    html = """
    <a href="https://notapple.com/us/album/example/123">Wrong host</a>
    <a href="https://music.apple.com/us/artist/example/123">Artist</a>
    <a href="http://music.apple.com/us/album/example/123">HTTP</a>
    <a href="https://music.apple.com/us/album/example/not-an-id">Invalid ID</a>
    """
    assert extract_apple_music_links(html) == []


def test_extracts_links_embedded_in_snippets():
    html = (
        '<div class="result__snippet">Listen at '
        "https://music.apple.com/us/album/example/1694391509</div>"
    )
    links = extract_apple_music_links(html)
    assert [link.item_id for link in links] == [1694391509]


def test_discovery_uses_duckduckgo_only_when_apple_has_no_credible_candidate(
    monkeypatch, tmp_path
):
    from novatag.store import album_search
    from novatag.store.duckduckgo import AppleMusicLink

    local = album_search.LocalAlbum(
        path=tmp_path,
        artist="deadmau5",
        album="I Remember (John Summit Remix)",
        tracks=(
            album_search.LocalTrack(
                "I Remember (John Summit Remix)", 1, 1, 240000, "deadmau5"
            ),
        ),
        audio_files=(),
        year=2023,
    )
    monkeypatch.setattr(album_search, "inspect_local_album", lambda folder: local)
    monkeypatch.setattr(album_search, "search_artist_ids", lambda *a, **k: [])
    monkeypatch.setattr(album_search, "lookup_artist_albums", lambda *a, **k: [])
    monkeypatch.setattr(album_search, "search_album_candidates", lambda *a, **k: [])
    monkeypatch.setattr(
        album_search, "search_track_album_candidates", lambda *a, **k: []
    )
    queries = []

    def search_links(values):
        queries.extend(values)
        return [
            AppleMusicLink(
                1694391509,
                "album",
                "us",
                "https://music.apple.com/us/album/i-remember-john-summit-remix-single/1694391509",
                values[0],
            )
        ]

    monkeypatch.setattr(album_search, "search_apple_music_links", search_links)
    monkeypatch.setattr(
        album_search,
        "_request_json",
        lambda url: {
            "results": [
                {
                    "wrapperType": "collection",
                    "collectionType": "Album",
                    "collectionId": 1694391509,
                    "collectionName": "I Remember (John Summit Remix) - Single",
                    "artistName": "deadmau5 & Kaskade",
                    "trackCount": 1,
                    "releaseDate": "2023-07-07T00:00:00Z",
                    "collectionViewUrl": "https://music.apple.com/us/album/i-remember-john-summit-remix-single/1694391509",
                }
            ]
        },
    )
    monkeypatch.setattr(
        album_search,
        "lookup_album_tracks",
        lambda collection_id, country="us": [
            {
                "wrapperType": "track",
                "discNumber": 1,
                "trackNumber": 1,
                "trackName": "I Remember (John Summit Remix)",
                "trackTimeMillis": 240000,
            }
        ],
    )

    _, ranked = album_search.discover_album_editions(tmp_path)

    assert queries == [
        "Apple Music deadmau5 I Remember (John Summit Remix)",
        "Apple Music deadmau5 I Remember",
    ]
    assert ranked[0].candidate.collection_id == 1694391509
    assert ranked[0].matched_tracks == 1
    assert ranked[0].track_count_match
    assert ranked[0].album_title_match is True


def test_song_link_resolves_to_collection_before_track_validation(monkeypatch):
    from novatag.store import album_search
    from novatag.store.duckduckgo import AppleMusicLink

    requests = []

    def lookup(url):
        requests.append(url)
        if "id=1694391518" in url:
            return {
                "results": [
                    {
                        "wrapperType": "track",
                        "trackId": 1694391518,
                        "collectionId": 1694391509,
                    }
                ]
            }
        return {
            "results": [
                {
                    "wrapperType": "collection",
                    "collectionId": 1694391509,
                    "collectionName": "I Remember (John Summit Remix) - Single",
                    "artistName": "deadmau5 & Kaskade",
                    "trackCount": 1,
                    "releaseDate": "2023-07-07T00:00:00Z",
                }
            ]
        }

    monkeypatch.setattr(album_search, "_request_json", lookup)
    link = AppleMusicLink(
        1694391518,
        "song",
        "us",
        "https://music.apple.com/us/song/i-remember-john-summit-remix/1694391518",
        "Apple Music deadmau5 I Remember",
    )
    candidate = album_search._lookup_discovered_apple_candidate(link)

    assert len(requests) == 2
    assert candidate is not None
    assert candidate.collection_id == 1694391509
    assert candidate.track_count == 1



def test_release_search_terms_strip_single_and_remix_annotations():
    from novatag.store.album_search import _release_title_search_terms

    assert _release_title_search_terms("I Remember (John Summit Remix) - Single") == (
        "I Remember (John Summit Remix) - Single",
        "I Remember",
    )
    assert _release_title_search_terms("Example Album - EP") == (
        "Example Album - EP",
        "Example Album",
    )


def test_release_search_terms_preserve_meaningful_parenthetical_title():
    from novatag.store.album_search import _release_title_search_terms

    assert _release_title_search_terms("Everything (But the Girl)") == (
        "Everything (But the Girl)",
    )
