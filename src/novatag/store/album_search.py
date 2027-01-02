"""Free iTunes Search API album discovery and edition scoring.

This module deliberately separates candidate discovery from selection. It
never silently chooses an edition when the evidence is ambiguous.
"""

from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
import stat
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

from mutagen import File as MutagenFile

from novatag.store.constants import VALID_COLLECTION_TYPES_FOR_MUSIC_RELEASE

from novatag.errors import novatagStoreConnectionError
from novatag.store.apple_music_cache import get_json

ITUNES_SEARCH_URL = "https://itunes.apple.com/search"
ITUNES_LOOKUP_URL = "https://itunes.apple.com/lookup"


@dataclass(frozen=True)
class LocalTrack:
    """Track information available from a staged local album."""

    title: str
    disc_number: int = 1
    track_number: int = 0
    duration_ms: int | None = None
    artist: str = ""


@dataclass(frozen=True)
class AlbumCandidate:
    collection_id: int
    title: str
    artist: str
    track_count: int
    release_date: str
    country: str
    url: str
    raw: Mapping[str, Any]
    track_id: int | None = None


@dataclass(frozen=True)
class CandidateScore:
    candidate: AlbumCandidate
    score: float
    matched_tracks: int
    compared_tracks: int
    track_count_match: bool
    duration_matches: int
    reasons: tuple[str, ...]
    album_artist_match: bool | None = None
    year_match: bool | None = None
    total_local_tracks: int = 0
    positions_unambiguous: bool = True
    album_title_match: bool | None = None
    duration_compared: int = 0
    track_mismatches: tuple[str, ...] = ()
    track_title_similarities: tuple[float, ...] = ()
    single_track_match: bool = False


def _album_candidates_from_results(
    results: object, country: str
) -> list[AlbumCandidate]:
    if not isinstance(results, list):
        return []
    candidates: list[AlbumCandidate] = []
    seen: set[int] = set()
    for item in results:
        if not isinstance(item, Mapping) or item.get("wrapperType") != "collection":
            continue
        if item.get("collectionType") not in VALID_COLLECTION_TYPES_FOR_MUSIC_RELEASE:
            continue
        try:
            collection_id = int(item["collectionId"])
            track_count = int(item.get("trackCount", 0))
        except (KeyError, TypeError, ValueError):
            continue
        if collection_id in seen:
            continue
        seen.add(collection_id)
        candidates.append(
            AlbumCandidate(
                collection_id=collection_id,
                title=str(item.get("collectionName", "")),
                artist=str(item.get("artistName", "")),
                track_count=track_count,
                release_date=str(item.get("releaseDate", "")),
                country=str(item.get("country", country)).upper(),
                url=str(item.get("collectionViewUrl", "")),
                raw={**item, "_novatag_storefront": country.lower()},
            )
        )
    return candidates


def search_album_candidates(
    term: str,
    country: str = "us",
    limit: int = 50,
    *,
    attribute: str | None = None,
) -> list[AlbumCandidate]:
    """Search Apple's music catalogue for album editions."""
    if not term.strip():
        return []
    parameters: dict[str, str | int] = {
        "term": term,
        "media": "music",
        "entity": "album",
        "limit": max(1, min(int(limit), 200)),
        "country": country.lower(),
    }
    if attribute:
        parameters["attribute"] = attribute
    query = urlencode(parameters)
    payload = _request_json(f"{ITUNES_SEARCH_URL}?{query}")
    return _album_candidates_from_results(payload.get("results"), country)


def search_artist_ids(
    term: str, country: str = "us", limit: int = 25
) -> list[tuple[int, str]]:
    """Find exact-name Apple Music artist IDs for catalogue-wide lookup."""
    if not term.strip():
        return []
    query = urlencode(
        {
            "term": term,
            "media": "music",
            "entity": "musicArtist",
            "attribute": "artistTerm",
            "limit": max(1, min(int(limit), 200)),
            "country": country.lower(),
        }
    )
    payload = _request_json(f"{ITUNES_SEARCH_URL}?{query}")
    results = payload.get("results", [])
    if not isinstance(results, list):
        return []
    matches: list[tuple[int, str]] = []
    seen: set[int] = set()
    for item in results:
        if not isinstance(item, Mapping) or item.get("wrapperType") != "artist":
            continue
        name = str(item.get("artistName", ""))
        try:
            artist_id = int(item["artistId"])
        except (KeyError, TypeError, ValueError):
            continue
        if artist_id not in seen and _normalize_title(name) == _normalize_title(term):
            seen.add(artist_id)
            matches.append((artist_id, name))
    return matches


def lookup_artist_albums(
    artist_id: int, country: str = "us", limit: int = 200
) -> list[AlbumCandidate]:
    """Retrieve an artist's complete available album catalogue from Apple."""
    query = urlencode(
        {
            "id": int(artist_id),
            "entity": "album",
            "limit": max(1, min(int(limit), 200)),
            "country": country.lower(),
        }
    )
    payload = _request_json(f"{ITUNES_LOOKUP_URL}?{query}")
    return _album_candidates_from_results(payload.get("results"), country)


def search_track_album_candidates(
    track_title: str,
    local_album_artist: str,
    country: str = "us",
    limit: int = 50,
) -> list[AlbumCandidate]:
    """Reverse-discover albums through exact local track titles in Apple's song index."""
    if not track_title.strip() or not local_album_artist.strip():
        return []
    query = urlencode(
        {
            "term": track_title,
            "media": "music",
            "entity": "song",
            "attribute": "songTerm",
            "limit": max(1, min(int(limit), 200)),
            "country": country.lower(),
        }
    )
    payload = _request_json(f"{ITUNES_SEARCH_URL}?{query}")
    results = payload.get("results", [])
    if not isinstance(results, list):
        return []
    candidates: list[AlbumCandidate] = []
    seen: set[int] = set()
    for item in results:
        if not isinstance(item, Mapping) or item.get("wrapperType") != "track":
            continue
        if _normalize_track_title(
            str(item.get("trackName", ""))
        ) != _normalize_track_title(track_title):
            continue
        album_artist = str(
            item.get("collectionArtistName") or item.get("artistName") or ""
        )
        if _normalize_title(album_artist) != _normalize_title(local_album_artist):
            continue
        try:
            collection_id = int(item["collectionId"])
            track_count = int(item.get("trackCount", 0))
        except (KeyError, TypeError, ValueError):
            continue
        if collection_id in seen or not str(item.get("collectionName", "")).strip():
            continue
        seen.add(collection_id)
        candidates.append(
            AlbumCandidate(
                collection_id=collection_id,
                title=str(item["collectionName"]),
                artist=album_artist,
                track_count=track_count,
                release_date=str(item.get("releaseDate", "")),
                country=str(item.get("country", country)).upper(),
                url=str(item.get("collectionViewUrl", "")),
                raw={**item, "_novatag_storefront": country.lower()},
            )
        )
    return candidates


def search_track_candidates(
    track_title: str,
    track_artist: str,
    country: str = "us",
    limit: int = 50,
) -> list[AlbumCandidate]:
    """Search Apple's song index for individual recording candidates."""
    if not track_title.strip():
        return []
    query = urlencode(
        {
            "term": track_title,
            "media": "music",
            "entity": "song",
            "attribute": "songTerm",
            "limit": max(1, min(int(limit), 200)),
            "country": country.lower(),
        }
    )
    payload = _request_json(f"{ITUNES_SEARCH_URL}?{query}")
    results = payload.get("results", [])
    if not isinstance(results, list):
        return []
    candidates: list[AlbumCandidate] = []
    seen: set[int] = set()
    for item in results:
        if not isinstance(item, Mapping) or item.get("wrapperType") != "track":
            continue
        try:
            track_id = int(item["trackId"])
            collection_id = int(item["collectionId"])
            track_count = int(item.get("trackCount", 0))
        except (KeyError, TypeError, ValueError):
            continue
        if track_id in seen or not str(item.get("collectionName", "")).strip():
            continue
        seen.add(track_id)
        candidates.append(
            AlbumCandidate(
                collection_id=collection_id,
                title=str(item.get("collectionName", "")),
                artist=str(
                    item.get("collectionArtistName") or item.get("artistName") or ""
                ),
                track_count=track_count,
                release_date=str(item.get("releaseDate", "")),
                country=str(item.get("country", country)).upper(),
                url=str(item.get("collectionViewUrl", "")),
                raw={**item, "_novatag_storefront": country.lower()},
                track_id=track_id,
            )
        )
    return candidates


def _recording_version_signature(value: str) -> tuple[str, ...]:
    """Keep recording-defining suffixes distinct while ignoring guest credits."""
    annotations = re.findall(r"[\(\[]([^()\[\]]+)[\)\]]", value)
    separated = re.search(r"\s+[-\u2013\u2014:]\s+(.+)$", value)
    if separated:
        annotations.append(separated.group(1))
    folded = " ".join(annotations).casefold()
    checks = (
        ("remix", r"\bremix(?:ed)?\b"),
        ("live", r"\blive\b|\bao vivo\b"),
        ("acoustic", r"\bacoustic\b"),
        ("instrumental", r"\binstrumental\b"),
        ("karaoke", r"\bkaraoke\b"),
        ("demo", r"\bdemo\b"),
        ("radio-edit", r"\bradio\s+edit\b"),
        ("extended", r"\bextended\s+(?:mix|version|edit)\b"),
        ("original", r"\boriginal\s+(?:mix|version|recording)\b"),
        ("remaster", r"\bremaster(?:ed)?\b"),
        ("clean", r"\bclean\s+(?:ver(?:sion)?|edit)\b"),
        ("explicit", r"\bexplicit\s+(?:ver(?:sion)?|edit)\b"),
    )
    return tuple(label for label, pattern in checks if re.search(pattern, folded))

def _normalize_primary_track_artist(value: str) -> str:
    """Ignore an optional featured-credit suffix when comparing lead artists."""
    primary = re.split(
        r"\b(?:feat(?:uring)?|ft)\.?\s+", value, maxsplit=1, flags=re.I
    )[0]
    return _normalize_title(primary)


def score_single_track_candidate(
    candidate: AlbumCandidate, local_track: LocalTrack, local_artist: str
) -> CandidateScore:
    """Score one Apple recording without requiring its parent collection tracklist."""
    remote_title = str(candidate.raw.get("trackName", "")).strip()
    remote_artist = str(candidate.raw.get("artistName", "")).strip()
    title_match = bool(remote_title) and (
        _normalize_track_title(local_track.title)
        == _normalize_track_title(remote_title)
    )
    version_match = _recording_version_signature(local_track.title) == (
        _recording_version_signature(remote_title)
    )
    artist_match = bool(local_artist.strip() and remote_artist) and (
        _normalize_primary_track_artist(local_artist)
        == _normalize_primary_track_artist(remote_artist)
    )
    remote_duration = candidate.raw.get("trackTimeMillis")
    local_duration = local_track.duration_ms
    remote_duration_ms = (
        int(remote_duration)
        if isinstance(remote_duration, (int, float)) and remote_duration > 0
        else None
    )
    duration_compared = bool(local_duration and remote_duration_ms)
    duration_difference = (
        abs(local_duration - remote_duration_ms)
        if local_duration is not None and remote_duration_ms is not None
        else None
    )
    duration_matches = int(
        duration_difference is not None and duration_difference <= 3000
    )
    duration_close = bool(
        duration_difference is not None and duration_difference <= 10000
    )
    reasons: list[str] = []
    score = 0.0
    if title_match:
        score += 40
        reasons.append("track title matches")
    else:
        reasons.append(
            f"track title differs (local={local_track.title!r}; Apple={remote_title!r})"
        )
    if version_match:
        score += 10
        reasons.append("recording version matches")
    else:
        reasons.append("recording version differs (for example, remix/live/original)")
    if artist_match:
        score += 30
        reasons.append("track artist matches")
    else:
        reasons.append(
            f"track artist differs (local={local_artist!r}; Apple={remote_artist!r})"
        )
    if duration_matches:
        score += 20
        reasons.append("track duration matches within 3 seconds")
    elif duration_close:
        score += 10
        reasons.append("track duration is within 10 seconds")
    elif duration_compared:
        reasons.append("track duration differs by more than 10 seconds")
    else:
        reasons.append("no comparable track duration")
    if (
        title_match
        and version_match
        and artist_match
        and (not duration_compared or duration_close)
    ):
        matched = 1
    else:
        matched = 0
    track_number = candidate.raw.get("trackNumber")
    disc_number = candidate.raw.get("discNumber", 1)
    try:
        positions_unambiguous = bool(
            track_number and int(track_number) > 0 and int(disc_number) > 0
        )
    except (TypeError, ValueError):
        positions_unambiguous = False
    return CandidateScore(
        candidate=candidate,
        score=round(score, 2),
        matched_tracks=matched,
        compared_tracks=1,
        track_count_match=candidate.track_count == 1,
        duration_matches=duration_matches,
        reasons=tuple(reasons),
        total_local_tracks=1,
        positions_unambiguous=positions_unambiguous,
        album_title_match=None,
        duration_compared=int(duration_compared),
        track_mismatches=(
            () if matched else (f"local={local_track.title!r}; Apple={remote_title!r}",)
        ),
        single_track_match=True,
    )


def discover_single_track_editions(
    local_album: LocalAlbum, country: str = "us", limit: int = 50
) -> list[CandidateScore]:
    """Discover and rank individual recordings across supported storefronts."""
    if len(local_album.tracks) != 1:
        raise ValueError("Individual-track discovery requires exactly one audio file.")
    local_track = local_album.tracks[0]
    artist = local_track.artist or local_album.artist
    storefronts = tuple(
        dict.fromkeys((country.lower(), "br", "pt", "us", "gb", "es", "sa"))
    )
    by_track_id: dict[int, AlbumCandidate] = {}
    for storefront in storefronts:
        for candidate in search_track_candidates(
            local_track.title, artist, country=storefront, limit=limit
        ):
            if candidate.track_id is not None:
                by_track_id.setdefault(candidate.track_id, candidate)
    ranked = [
        score_single_track_candidate(candidate, local_track, artist)
        for candidate in by_track_id.values()
    ]
    # A different recording/version is never offered as a selectable alternative.
    ranked = [score for score in ranked if score.matched_tracks == 1]
    return sorted(ranked, key=lambda score: score.score, reverse=True)[: max(1, limit)]


def lookup_album_tracks(
    collection_id: int, country: str = "us"
) -> list[Mapping[str, Any]]:
    """Retrieve the full track listing for one candidate edition."""
    query = urlencode(
        {"id": int(collection_id), "entity": "song", "country": country.lower()}
    )
    payload = _request_json(f"{ITUNES_LOOKUP_URL}?{query}")
    results = payload.get("results", [])
    if not isinstance(results, list):
        return []
    return [
        item
        for item in results
        if isinstance(item, Mapping) and item.get("wrapperType") == "track"
    ]


def score_album_candidate(
    candidate: AlbumCandidate,
    local_tracks: Sequence[LocalTrack],
    apple_tracks: Sequence[Mapping[str, Any]],
    *,
    local_album_artist: str = "",
    local_album_title: str = "",
    local_year: int | None = None,
) -> CandidateScore:
    """Score album identity and track positions, titles, year, and durations.

    Album title/artist, exact track count, unique positions, and complete
    ordered track agreement are required for automatic selection. Release
    year and durations provide corroboration.
    """
    local_ordered = sorted(
        local_tracks, key=lambda track: (track.disc_number, track.track_number)
    )
    remote_by_position: dict[tuple[int, int], Mapping[str, Any]] = {}
    valid_remote_positions = 0
    for item in apple_tracks:
        try:
            key = (int(item.get("discNumber", 1)), int(item["trackNumber"]))
        except (KeyError, TypeError, ValueError):
            continue
        valid_remote_positions += 1
        remote_by_position[key] = item

    local_positions = [
        (track.disc_number, track.track_number) for track in local_ordered
    ]
    positions_unambiguous = (
        len(set(local_positions)) == len(local_positions)
        and len(remote_by_position) == valid_remote_positions
    )

    compared = matched = duration_matches = duration_compared = 0
    track_mismatches: list[str] = []
    track_title_similarities: list[float] = []
    for local in local_ordered:
        remote = remote_by_position.get((local.disc_number, local.track_number))
        if remote is None:
            track_mismatches.append(
                f"disc {local.disc_number}, track {local.track_number}: "
                f"local={local.title!r}; Apple=<missing track at this position>"
            )
            continue
        compared += 1
        remote_title = str(remote.get("trackName", "")).strip()
        core_titles_match = _normalize_track_title(
            local.title
        ) == _normalize_track_title(remote_title)
        version_matches = _recording_version_signature(local.title) == (
            _recording_version_signature(remote_title)
        )
        if core_titles_match and version_matches:
            # Parenthetical/bracketed title annotations are presentation details;
            # edition identity is established by the normalized core title and
            # the exact disc/track position.
            matched += 1
        else:
            local_normalized = _normalize_track_title(local.title)
            remote_normalized = _normalize_track_title(remote_title)
            version_note = (
                " (recording version differs)"
                if core_titles_match and not version_matches
                else ""
            )
            track_mismatches.append(
                f"disc {local.disc_number}, track {local.track_number}: "
                f"local={local.title!r} (core={local_normalized!r}); "
                f"Apple={remote_title!r} (core={remote_normalized!r}){version_note}"
            )
            track_title_similarities.append(
                _track_title_similarity(local.title, remote_title)
            )
        remote_duration = remote.get("trackTimeMillis")
        if (
            local.duration_ms
            and isinstance(remote_duration, (int, float))
            and remote_duration > 0
        ):
            duration_compared += 1
            if abs(local.duration_ms - int(remote_duration)) <= 3000:
                duration_matches += 1

    count_match = candidate.track_count == len(local_tracks)
    reasons: list[str] = []
    score = 0.0
    if count_match:
        score += 25
        reasons.append("track count matches")
    else:
        difference = abs(candidate.track_count - len(local_tracks))
        score += max(0.0, 25.0 - difference * 10.0)
        reasons.append(f"track count differs by {difference}")
    if local_tracks:
        corroborated_title_matches = matched + sum(
            similarity for similarity in track_title_similarities if similarity >= 0.90
        )
        score += 35 * min(1.0, corroborated_title_matches / len(local_tracks))
        reasons.append(
            f"{matched}/{len(local_tracks)} track titles match exactly at the correct positions"
        )
        if track_title_similarities:
            reasons.append(
                f"minor title differences have a mean similarity of "
                f"{sum(track_title_similarities) / len(track_title_similarities):.3f}"
            )
    if track_mismatches:
        reasons.append("track-title mismatch details: " + " | ".join(track_mismatches))
    if duration_compared:
        score += 5 * (duration_matches / duration_compared)
        reasons.append(
            f"{duration_matches}/{duration_compared} comparable durations match"
        )
    title_match: bool | None = None
    if local_album_title:
        title_match = _normalize_album_title(
            local_album_title
        ) == _normalize_album_title(candidate.title)
        if title_match:
            score += 10
            reasons.append("album title matches")
        else:
            reasons.append("album title differs")

    artist_match: bool | None = None
    if local_album_artist:
        artist_match = _normalize_title(local_album_artist) == _normalize_title(
            candidate.artist
        )
        if artist_match:
            score += 20
            reasons.append("album artist matches")
        elif (
            count_match
            and local_tracks
            and matched == len(local_tracks)
            and positions_unambiguous
            and title_match is True
            and duration_compared > 0
            and duration_matches == duration_compared
        ):
            # A shorter/different artist display must not downgrade an edition
            # when every independent core album and track detail agrees.
            score += 20
            reasons.append(
                "album artist credit differs; complete title, track-position, "
                "track-title and duration evidence confirms the edition"
            )
        else:
            reasons.append("album artist differs")

    year_match: bool | None = None
    candidate_year = _parse_year(candidate.release_date)
    if local_year is not None and candidate_year is not None:
        year_match = local_year == candidate_year
        if year_match:
            score += 5
            reasons.append("release year matches")
        else:
            reasons.append(
                f"release year differs ({local_year} vs {candidate_year}); treated as corroborating evidence only"
            )

    if not positions_unambiguous:
        reasons.append("duplicate disc/track positions make this match ambiguous")

    return CandidateScore(
        candidate=candidate,
        score=round(min(score, 100.0), 2),
        matched_tracks=matched,
        compared_tracks=compared,
        track_count_match=count_match,
        duration_matches=duration_matches,
        duration_compared=duration_compared,
        track_mismatches=tuple(track_mismatches),
        track_title_similarities=tuple(track_title_similarities),
        reasons=tuple(reasons),
        album_artist_match=artist_match,
        year_match=year_match,
        total_local_tracks=len(local_tracks),
        positions_unambiguous=positions_unambiguous,
        album_title_match=title_match,
    )


def rank_album_candidates(
    candidates: Sequence[AlbumCandidate],
    local_tracks: Sequence[LocalTrack],
    tracks_by_collection: Mapping[int, Sequence[Mapping[str, Any]]],
    *,
    local_album_artist: str = "",
    local_album_title: str = "",
    local_year: int | None = None,
) -> list[CandidateScore]:
    """Rank candidates using all available album and track evidence."""
    scores = [
        score_album_candidate(
            candidate,
            local_tracks,
            tracks_by_collection.get(candidate.collection_id, []),
            local_album_artist=local_album_artist,
            local_album_title=local_album_title,
            local_year=local_year,
        )
        for candidate in candidates
    ]
    return sorted(scores, key=lambda result: result.score, reverse=True)


def _allows_corroborated_track_title_variations(score: CandidateScore) -> bool:
    """Allow minor title differences only when independent album evidence is decisive."""
    total = score.total_local_tracks
    return (
        bool(score.track_mismatches)
        and total >= 2
        and score.track_count_match
        and score.compared_tracks == total
        and score.positions_unambiguous
        and score.album_title_match is True
        and score.album_artist_match is True
        and score.year_match is True
        and score.duration_compared >= total * 0.9
        and score.duration_matches >= score.duration_compared * 0.9
        and len(score.track_title_similarities) == len(score.track_mismatches)
        and all(similarity >= 0.90 for similarity in score.track_title_similarities)
    )


def candidate_track_match_is_acceptable(score: CandidateScore) -> bool:
    """Accept exact titles, or close variations backed by a complete album match."""
    return (
        score.matched_tracks == score.total_local_tracks
        or _allows_corroborated_track_title_variations(score)
    )


def select_confident_candidate(
    ranked: Sequence[CandidateScore],
    *,
    minimum_score: float = 90.0,
    minimum_margin: float = 8.0,
) -> CandidateScore | None:
    """Return the leading edition only when independent evidence is decisive."""
    if not ranked:
        return None
    best = ranked[0]
    if best.single_track_match:
        if (
            best.score < minimum_score
            or best.matched_tracks != 1
            or best.compared_tracks != 1
            or not best.positions_unambiguous
            or (best.duration_compared > 0 and best.duration_matches != 1)
        ):
            return None
        margin = best.score - ranked[1].score if len(ranked) > 1 else best.score
        return best if margin >= minimum_margin else None
    if (
        best.score < minimum_score
        or best.album_title_match is not True
        or not best.track_count_match
        or best.total_local_tracks == 0
        or best.compared_tracks != best.total_local_tracks
        or not candidate_track_match_is_acceptable(best)
        or not best.positions_unambiguous
    ):
        return None
    margin = best.score - ranked[1].score if len(ranked) > 1 else best.score
    return best if margin >= minimum_margin else None


def _normalize_title(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).casefold()
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "", normalized)


def _is_track_title_annotation(value: str) -> bool:
    """Recognize trailing credits and presentation labels, not core wording."""
    annotation = re.sub(r"\s+", " ", value).strip(" .")
    patterns = (
        r"(?:feat(?:uring)?|ft)\.?\s+.+",
        r"(?:medley|pot[\s-]?pourri|potpourri)(?:\s+(?:of|de|da|do|das|dos)\b.*|\s*[:\-\u2013\u2014].*)?",
        r"(?:live|ao vivo)(?:\s+version)?(?:\s+.*)?",
        r"(?:.+\s+)?remix(?:es)?(?:\s+.*)?",
        r"remaster(?:ed)?(?:\s+.*)?|radio edit|extended mix",
        r"(?:explicit|clean)\s+(?:ver(?:sion)?|edit)",
        r"instrumental|acoustic|karaoke|demo|bonus track|version|ver|mix",
    )
    return any(
        re.fullmatch(pattern, annotation, flags=re.IGNORECASE) for pattern in patterns
    )


def _track_title_similarity(local_title: str, apple_title: str) -> float:
    """Compare titles while detecting descriptive additions from their structure."""
    local_core = _normalize_track_title(local_title)
    apple_core = _normalize_track_title(apple_title)
    if local_core == apple_core:
        return 1.0

    def variants(value: str) -> set[str]:
        found = {_normalize_track_title(value)}
        current = value
        # A parenthetical/bracketed tail is a common catalogue annotation.
        # Compare its base title with the other catalogue's title rather than
        # maintaining an ever-growing list of every possible annotation.
        while True:
            bracketed = re.search(r"\s*[\(\[]([^()\[\]]+)[\)\]]\s*$", current)
            separated = re.search(r"\s+[-\u2013\u2014:]\s+(.+)$", current)
            match = bracketed or separated
            if not match:
                break
            current = current[: match.start()].strip()
            normalized = _normalize_track_title(current)
            if not normalized or normalized in found:
                break
            found.add(normalized)
        return found

    if variants(local_title) & variants(apple_title):
        return 1.0
    return SequenceMatcher(None, local_core, apple_core).ratio()


def _normalize_track_title(value: str) -> str:
    """Normalize core track titles, ignoring trailing or leading track labels.

    Medley and pot-pourri labels are descriptive metadata. Some catalogues put
    them in brackets or after a separator; others prefix the title (for example
    "Pot-pourri: Song A / Song B"). Featured-artist and version annotations are
    handled the same way. Words that are part of the actual title are retained.
    """
    previous = None
    while value != previous:
        previous = value.strip()
        value = previous
        bracketed = re.search(r"\s*[\(\[]([^()\[\]]+)[\)\]]\s*$", value)
        if bracketed and _is_track_title_annotation(bracketed.group(1)):
            value = value[: bracketed.start()]
            continue
        separated = re.search(r"\s*[-\u2013\u2014:]\s*(.+)$", value)
        if separated and _is_track_title_annotation(separated.group(1)):
            value = value[: separated.start()]
            continue
        # A leading Medley/Pot-pourri label is not part of the core title.
        prefix = re.match(
            r"^(?:medley|pot[\s-]?pourri|potpourri)\s*[:\-\u2013\u2014]\s*",
            value,
            flags=re.IGNORECASE,
        )
        if prefix:
            value = value[prefix.end() :]
            continue
        # Labels may include explanatory text, e.g. " - Medley of ...".
        suffix = re.search(
            r"\s+(medley|pot[\s-]?pourri|potpourri)\b.*$",
            value,
            re.IGNORECASE,
        )
        if suffix:
            value = value[: suffix.start()]
    return _normalize_title(value)


def _is_album_release_annotation(value: str) -> bool:
    """Return whether a trailing label describes a release, not its core title."""
    annotation = re.sub(r"\s+", " ", value).strip(" .")
    patterns = (
        r"(?:original\s+)?(?:motion\s+picture\s+)?soundtrack"
        r"(?:\s+from\s+(?:the|a)\s+motion\s+picture)?",
        r"soundtrack\s+from\s+(?:the|a)\s+motion\s+picture",
        r"(?:original\s+)?(?:motion\s+picture\s+)?score",
        r"music\s+from\s+(?:the\s+)?(?:original\s+)?motion\s+picture",
        r"from\s+the\s+motion\s+picture",
        r"single|double\s+single|maxi\s+single|ep|e\.p\.|ost",
        r"(?:deluxe|expanded|special|complete|limited|anniversary)\s+edition",
        r"(?:19|20)\d{2}\s+anniversary\s+edition",
        r"remaster(?:ed)?|bonus\s+tracks?|clean\s+version|explicit\s+version",
        r"radio\s+edit|instrumental\s+version",
    )
    return any(
        re.fullmatch(pattern, annotation, flags=re.IGNORECASE) for pattern in patterns
    )


def _normalize_album_title(value: str) -> str:
    """Compare core album titles while ignoring trailing release descriptors.

    Labels such as Single, Deluxe Edition and soundtrack descriptions are
    catalogue metadata, not part of the album's identity. Only recognized
    trailing release labels are removed; meaningful title text in brackets
    remains part of the comparison.
    """
    previous = None
    while value != previous:
        previous = value
        bracketed = re.search(r"\s*[\(\[]([^\(\)\[\]]+)[\)\]]\s*$", value)
        if bracketed and _is_album_release_annotation(bracketed.group(1)):
            value = value[: bracketed.start()]
            continue
        separated = re.search(r"\s*[:\-\u2013\u2014]\s*([^:\-\u2013\u2014]+)$", value)
        if separated and _is_album_release_annotation(separated.group(1)):
            value = value[: separated.start()]
    return _normalize_title(value)


def _parse_year(value: str) -> int | None:
    match = re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", value)
    return int(match.group()) if match else None


def _request_json(url: str) -> Mapping[str, Any]:
    parsed_url = urlsplit(url)
    if parsed_url.scheme != "https" or not parsed_url.hostname:
        raise ValueError("Metadata lookup URLs must use HTTPS.")

    def fetch() -> Mapping[str, Any]:
        request = urllib.request.Request(  # noqa: S310 - URL scheme is validated above.
            url, headers={"User-Agent": "novatag-Nova-Tagger/0.1.0 (metadata lookup)"}
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310
                payload = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise novatagStoreConnectionError(str(exc)) from exc
        return payload if isinstance(payload, Mapping) else {}

    return get_json(url, fetch)


@dataclass(frozen=True)
class LocalAlbum:
    """A local album folder summarized from its audio tags."""

    path: Path
    artist: str
    album: str
    tracks: tuple[LocalTrack, ...]
    audio_files: tuple[Path, ...]
    year: int | None = None

    @property
    def search_term(self) -> str:
        return " ".join(part for part in (self.artist, self.album) if part).strip()


def inspect_local_album(folder: Path) -> LocalAlbum:
    """Read basic tags and durations from MP3/M4A files without modifying them."""
    single_file = folder.is_file()
    if not single_file and not folder.is_dir():
        raise ValueError(
            f"Album path is not a directory or supported audio file: {folder}"
        )
    root = folder.parent.resolve() if single_file else folder.resolve()
    audio_files: list[Path] = []
    entries = (folder,) if single_file else tuple(folder.iterdir())
    for path in entries:
        if path.suffix.casefold() not in {".mp3", ".m4a", ".flac"}:
            continue
        try:
            file_info = path.lstat()
        except OSError as error:
            raise ValueError(
                f"Could not inspect album entry {path.name}: {error}"
            ) from error
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        if stat.S_ISLNK(file_info.st_mode) or (
            getattr(file_info, "st_file_attributes", 0) & reparse_flag
        ):
            raise ValueError(
                f"Audio file {path.name} is a symbolic link or Windows reparse point. "
                "External/reparse-point files are not processed."
            )
        if not stat.S_ISREG(file_info.st_mode):
            continue
        resolved = path.resolve()
        try:
            resolved.relative_to(root)
        except ValueError as error:
            raise ValueError(
                f"Audio file {path.name} resolves outside the selected album folder."
            ) from error
        audio_files.append(path)
    audio_files.sort(key=lambda path: path.name.casefold())
    if not audio_files:
        raise ValueError(f"No supported MP3/M4A/FLAC tracks found in: {folder}")

    local_tracks: list[LocalTrack] = []
    album_artists: list[str] = []
    track_artists: list[str] = []
    albums: list[str] = []
    years: list[int] = []
    for path in audio_files:
        audio = MutagenFile(path, easy=True)
        if audio is None:
            raise ValueError(f"Could not read audio metadata: {path.name}")
        tags = audio.tags or {}
        title = _first_tag(tags, "title") or path.stem
        album_artist = _first_tag(tags, "albumartist")
        track_artist = _first_tag(tags, "artist")
        album = _first_tag(tags, "album")
        year_value = (
            _first_tag(tags, "originaldate")
            or _first_tag(tags, "date")
            or _first_tag(tags, "year")
        )
        year = _parse_year(year_value)
        if year is not None:
            years.append(year)
        if album_artist:
            album_artists.append(album_artist)
        if track_artist:
            track_artists.append(track_artist)
        if album:
            albums.append(album)
        disc = _parse_position(_first_tag(tags, "discnumber"), default=1)
        if disc is None:
            disc = 1
        track = _parse_position(_first_tag(tags, "tracknumber"), default=None)
        if track is None:
            match = re.match(r"^(?:(\d+)[.-])?(\d+)", path.stem)
            if match:
                disc = int(match.group(1) or disc)
                track = int(match.group(2))
        if track is None and single_file:
            # The Apple recording lookup supplies the authoritative collection position.
            track = 1
        if track is None:
            raise ValueError(f"Missing track number in tags and filename: {path.name}")
        duration_ms = None
        info = getattr(audio, "info", None)
        length = getattr(info, "length", None)
        if isinstance(length, (int, float)) and length > 0:
            duration_ms = round(length * 1000)
        local_tracks.append(LocalTrack(title, disc, track, duration_ms, track_artist))

    artist = (
        _consistent_value(album_artists, "album artist")
        if album_artists
        else _consistent_optional_value(track_artists)
    )
    album = _consistent_value(albums, "album title")
    year = _consistent_year(years)
    return LocalAlbum(
        root, artist, album, tuple(local_tracks), tuple(audio_files), year
    )


def discover_album_editions(
    folder: Path,
    country: str = "us",
    limit: int = 50,
) -> tuple[LocalAlbum, list[CandidateScore]]:
    """Search Apple's artist catalogue first, then broaden text discovery."""
    local_album = inspect_local_album(folder)
    if folder.is_file():
        return local_album, discover_single_track_editions(local_album, country, limit)
    candidates_by_id: dict[int, AlbumCandidate] = {}

    # A text album search can omit an otherwise available release. Resolve the
    # exact artist identity first, then enumerate its Apple catalogue by ID.
    artist_terms = list(
        dict.fromkeys(
            term
            for term in (
                local_album.artist,
                re.sub(r"[^a-zA-Z0-9 ]+", " ", local_album.artist).strip(),
            )
            if term
        )
    )
    # Apple Music catalogues are storefront-specific. Search the supplied
    # storefront first, then principal markets including Brazil and Portugal.
    storefronts = tuple(
        dict.fromkeys((country.lower(), "br", "pt", "us", "gb", "es", "sa"))
    )
    artist_storefronts = tuple(dict.fromkeys((country.lower(), "br", "pt")))
    artist_ids: dict[int, str] = {}
    for storefront in artist_storefronts:
        for term in artist_terms:
            for artist_id, artist_name in search_artist_ids(
                term, country=storefront, limit=25
            ):
                artist_ids.setdefault(artist_id, artist_name)

    for artist_id in artist_ids:
        for storefront in artist_storefronts:
            for candidate in lookup_artist_albums(
                artist_id, country=storefront, limit=200
            ):
                if _normalize_title(candidate.artist) == _normalize_title(
                    local_album.artist
                ):
                    candidates_by_id.setdefault(candidate.collection_id, candidate)

    # Keep several independent Apple Search API query shapes. The explicit
    # albumTerm query reduces unrelated track/artist matches in broad results.
    search_queries = list(
        dict.fromkeys(
            (term, attribute)
            for term, attribute in (
                (local_album.search_term, None),
                (local_album.album, "albumTerm"),
                (
                    f"{local_album.artist} {local_album.album} {local_album.year or ''}".strip(),
                    None,
                ),
                (local_album.album, None),
            )
            if term
        )
    )
    for storefront in storefronts:
        for term, attribute in search_queries:
            for candidate in search_album_candidates(
                term, country=storefront, limit=limit, attribute=attribute
            ):
                candidates_by_id.setdefault(candidate.collection_id, candidate)

    # Reverse-search several distinctive local song titles. Apple's song
    # results expose collection IDs, allowing album recovery even when the
    # artist album catalogue and album-name index both omit a release.
    track_titles = list(
        dict.fromkeys(
            track.title
            for track in sorted(
                local_album.tracks,
                key=lambda track: len(_normalize_title(track.title)),
                reverse=True,
            )
            if track.title.strip()
        )
    )[:4]
    for storefront in tuple(dict.fromkeys((country.lower(), "br"))):
        for track_title in track_titles:
            for candidate in search_track_album_candidates(
                track_title, local_album.artist, country=storefront, limit=50
            ):
                candidates_by_id.setdefault(candidate.collection_id, candidate)

    # Search all artist-catalogue results before truncating. Exact title and
    # artist matches are prioritised, but every candidate is still track-checked.
    candidates = sorted(
        candidates_by_id.values(),
        key=lambda candidate: (
            _normalize_title(candidate.title) != _normalize_title(local_album.album),
            _normalize_title(candidate.artist) != _normalize_title(local_album.artist),
            abs((_parse_year(candidate.release_date) or 0) - (local_album.year or 0)),
            candidate.collection_id,
        ),
    )[: max(limit, 1)]
    tracks_by_collection = {
        candidate.collection_id: lookup_album_tracks(
            candidate.collection_id,
            country=str(candidate.raw.get("_novatag_storefront", country)).lower(),
        )
        for candidate in candidates
    }
    ranked = rank_album_candidates(
        candidates,
        local_album.tracks,
        tracks_by_collection,
        local_album_artist=local_album.artist,
        local_album_title=local_album.album,
        local_year=local_album.year,
    )
    return local_album, ranked


def lookup_album_candidate_url(
    url: str, local_album: LocalAlbum, country: str = "us"
) -> CandidateScore:
    """Resolve an official Apple Music album URL and verify its complete track list."""
    parsed = urlsplit(url.strip())
    if (
        parsed.scheme != "https"
        or parsed.hostname != "music.apple.com"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port is not None
    ):
        raise ValueError("Enter an official https://music.apple.com album URL.")

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 4 or parts[1] != "album":
        raise ValueError(
            "The URL must point to an Apple Music album, not a song or artist."
        )
    storefront = parts[0].lower()
    collection_text = parts[-1]
    if (
        len(storefront) != 2
        or not storefront.isalpha()
        or not collection_text.isdigit()
    ):
        raise ValueError(
            "The Apple Music album URL has an invalid storefront or collection ID."
        )
    collection_id = int(collection_text)
    query = urlencode({"id": collection_id, "entity": "song", "country": storefront})
    payload = _request_json(f"{ITUNES_LOOKUP_URL}?{query}")
    results = payload.get("results", [])
    if not isinstance(results, list):
        raise TypeError("Apple Music returned an invalid album lookup response.")
    collection = next(
        (
            item
            for item in results
            if isinstance(item, Mapping)
            and item.get("wrapperType") == "collection"
            and item.get("collectionId") == collection_id
        ),
        None,
    )
    tracks = [
        item
        for item in results
        if isinstance(item, Mapping) and item.get("wrapperType") == "track"
    ]
    if collection is None or not tracks:
        raise ValueError("Apple Music could not find that album or its track listing.")

    candidate = AlbumCandidate(
        collection_id=collection_id,
        title=str(collection.get("collectionName", "")),
        artist=str(collection.get("artistName", "")),
        track_count=int(collection.get("trackCount", 0)),
        release_date=str(collection.get("releaseDate", "")),
        country=storefront.upper(),
        url=str(collection.get("collectionViewUrl") or url.strip()),
        raw=collection,
    )
    score = score_album_candidate(
        candidate,
        local_album.tracks,
        tracks,
        local_album_artist=local_album.artist,
        local_album_title=local_album.album,
        local_year=local_album.year,
    )
    if (
        not score.positions_unambiguous
        or not score.track_count_match
        or score.compared_tracks != len(local_album.tracks)
        or not (
            score.matched_tracks == len(local_album.tracks)
            or _allows_corroborated_track_title_variations(score)
        )
    ):
        mismatches: list[str] = []
        remote_by_position: dict[tuple[int, int], Mapping[str, Any]] = {}
        for item in tracks:
            try:
                key = (int(item.get("discNumber", 1)), int(item["trackNumber"]))
            except (KeyError, TypeError, ValueError):
                continue
            remote_by_position[key] = item
        for local in sorted(
            local_album.tracks,
            key=lambda track: (track.disc_number, track.track_number),
        ):
            remote = remote_by_position.get((local.disc_number, local.track_number))
            remote_title = str(remote.get("trackName", "")) if remote else "<missing>"
            if remote is None or _normalize_track_title(
                local.title
            ) != _normalize_track_title(remote_title):
                mismatches.append(
                    f"disc {local.disc_number}, track {local.track_number}: "
                    f"local={local.title!r} "
                    f"(core={_normalize_track_title(local.title)!r}); "
                    f"Apple={remote_title!r} "
                    f"(core={_normalize_track_title(remote_title)!r})"
                )
        detail = "; ".join(mismatches[:8]) or (
            "track count or duplicate positions differ"
        )
        raise ValueError(
            "That Apple Music album does not meet the track-list verification rules after "
            "ignoring recognized title annotations. "
            f"{len(mismatches)} track mismatch(es): {detail}. "
            "Core values show the normalized titles used for comparison. "
            "No files were changed."
        )
    return score


def _first_tag(tags: Mapping[str, Any], key: str) -> str:
    value = tags.get(key)
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    return str(value).strip() if value is not None else ""


def _parse_position(value: str, default: int | None) -> int | None:
    if not value:
        return default
    match = re.match(r"^(\d+)", value)
    return int(match.group(1)) if match else default


def _consistent_year(values: list[int]) -> int | None:
    distinct = list(dict.fromkeys(values))
    return distinct[0] if len(distinct) == 1 else None


def _consistent_optional_value(values: list[str]) -> str:
    distinct = list(dict.fromkeys(value for value in values if value))
    return distinct[0] if len(distinct) == 1 else ""


def _consistent_value(values: list[str], label: str) -> str:
    distinct = list(dict.fromkeys(value for value in values if value))
    if len(distinct) > 1:
        raise ValueError(f"Local tracks contain conflicting {label} values: {distinct}")
    return distinct[0] if distinct else ""
