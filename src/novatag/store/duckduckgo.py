"""DuckDuckGo fallback discovery for official Apple Music catalogue URLs.

Search results are treated only as URL/ID discovery leads. Apple Music's lookup
API and Nova Tag's normal edition validator remain authoritative.
"""
from __future__ import annotations

import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote_plus, unquote, urljoin, urlsplit

_LOG = logging.getLogger(__name__)
_SEARCH_URL = "https://html.duckduckgo.com/html/?q="
_TIMEOUT_SECONDS = 12


@dataclass(frozen=True)
class AppleMusicLink:
    item_id: int
    item_type: str
    storefront: str
    url: str
    query: str


class _ResultParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        href = dict(attrs).get("href")
        if href:
            self.links.append(href)


def _unwrap_result_url(value: str) -> str:
    absolute = urljoin("https://duckduckgo.com", value)
    parsed = urlsplit(absolute)
    if parsed.hostname in {"duckduckgo.com", "www.duckduckgo.com"}:
        target = parse_qs(parsed.query).get("uddg", [])
        if target:
            return unquote(target[0])
    return unquote(value)


def extract_apple_music_links(html: str, query: str = "") -> list[AppleMusicLink]:
    """Extract unique official Apple Music album/song IDs from result markup."""
    parser = _ResultParser()
    parser.feed(html)
    candidates = list(parser.links)
    candidates.extend(
        re.findall(r"https?://music\.apple\.com/[^\s\"<>]+", html)
    )
    found: dict[tuple[str, int, str], AppleMusicLink] = {}
    for raw_url in candidates:
        url = _unwrap_result_url(raw_url).replace("&amp;", "&").rstrip(").,;")
        try:
            parsed = urlsplit(url)
            port = parsed.port
        except ValueError:
            continue
        if (
            parsed.scheme != "https"
            or parsed.hostname != "music.apple.com"
            or parsed.username is not None
            or parsed.password is not None
            or port is not None
        ):
            continue
        parts = [part for part in parsed.path.split("/") if part]
        if (
            len(parts) < 4
            or parts[1] not in {"album", "song"}
            or not parts[-1].isdigit()
        ):
            continue
        storefront = parts[0].lower()
        if len(storefront) != 2 or not storefront.isalpha():
            continue
        item_type = parts[1]
        item_id = int(parts[-1])
        key = (item_type, item_id, storefront)
        found.setdefault(
            key,
            AppleMusicLink(item_id, item_type, storefront, url, query),
        )
    return list(found.values())


def _search_one(query: str) -> list[AppleMusicLink]:
    request = urllib.request.Request(  # noqa: S310 - fixed HTTPS search endpoint.
        _SEARCH_URL + quote_plus(query),
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; NovaTag/0.1; Apple Music discovery)",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    try:
        with urllib.request.urlopen(  # noqa: S310 - fixed HTTPS search endpoint.
            request, timeout=_TIMEOUT_SECONDS
        ) as response:
            html = response.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        _LOG.warning("DuckDuckGo fallback search failed for %r: %s", query, error)
        return []
    links = extract_apple_music_links(html, query)
    _LOG.info(
        "DuckDuckGo fallback query %r returned %d Apple Music link(s): %s",
        query,
        len(links),
        ", ".join(f"{link.item_type}:{link.item_id}" for link in links) or "none",
    )
    return links


def search_apple_music_links(queries: list[str]) -> list[AppleMusicLink]:
    """Run the supplied full/core queries in order and deduplicate catalogue IDs."""
    found: dict[tuple[str, int, str], AppleMusicLink] = {}
    for query in queries:
        for link in _search_one(query):
            found.setdefault((link.item_type, link.item_id, link.storefront), link)
    return list(found.values())
