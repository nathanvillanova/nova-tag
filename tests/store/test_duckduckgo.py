from novatag.store.duckduckgo import extract_apple_music_links


def test_extracts_apple_music_album_url_from_duckduckgo_redirect():
    html = (
        '<a class="result__a" href="//duckduckgo.com/l/?uddg='
        'https%3A%2F%2Fmusic.apple.com%2Fus%2Falbum%2Fexample%2F1694391509'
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
        'https://music.apple.com/us/album/example/1694391509</div>'
    )
    links = extract_apple_music_links(html)
    assert [link.item_id for link in links] == [1694391509]
