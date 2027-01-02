"""Match an Apple/iTunes edition and finalize selected local album tracks."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
import functools
import logging
import os
import shutil
import tempfile
import threading
from urllib.parse import urlsplit

from mutagen.mp4 import MP4
from mutagen.mp4 import MP4Cover
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from pathlib import Path

from novatag.command_result import CommandResult
from novatag.errors import novatagStoreConnectionError
from novatag.metadata import Song
from novatag.metadata.genre import genre_values
from novatag.commands.tag.action import TagAction
from novatag.commands.tag.command import to_artwork, to_songs
from novatag.store.album_search import (
    CandidateScore,
    candidate_track_match_is_acceptable,
    discover_album_editions,
    inspect_local_album,
    lookup_album_candidate_url,
    select_confident_candidate,
)
from novatag.store.audio_conversion import ConversionResult, convert_flac_to_alac
from novatag.file_types.mp4.atom_inspection import read_item_list_data_atoms
from novatag.file_types.mp4.atom_inspection import read_item_list_text_values
from novatag.file_types.mp4.id3_atoms import has_id32_unsynced_lyrics
from novatag.store.musicbrainz import enrich_songs_with_musicbrainz
from novatag.store.motion_artwork import create_animated_cover
from novatag.store.processing_state import ProcessingStateStore
from novatag.store.constants import (
    ITEM_KIND_MAPPING,
    RATING_MAPPING,
    to_item_kind,
    to_rating,
)
from novatag.types import DiscNumber, TrackNumber


def _apple_music_storefront(album_url: str, fallback: str) -> str:
    """Prefer the two-letter storefront in the selected Apple Music URL."""
    parsed = urlsplit(album_url)
    parts = parsed.path.strip("/").split("/")
    if (
        parsed.hostname == "music.apple.com"
        and parts
        and len(parts[0]) == 2
        and parts[0].isalpha()
    ):
        return parts[0].lower()
    return fallback.lower()


def format_candidate(score: CandidateScore, index: int) -> str:
    candidate = score.candidate
    if score.single_track_match:
        track_title = str(candidate.raw.get("trackName", candidate.title))
        track_artist = str(candidate.raw.get("artistName", candidate.artist))
        position = (
            f"{candidate.raw.get('discNumber', 1)}-"
            f"{candidate.raw.get('trackNumber', '?')}"
        )
        reasons = "; ".join(score.reasons) or "no comparable recording evidence"
        return (
            f"{index}. {track_title} — {track_artist}\n"
            f"   Release: {candidate.title} — {candidate.artist}\n"
            f"   {candidate.country} | {candidate.release_date[:10] or 'date unknown'} | "
            f"track {position} of {candidate.track_count} | score {score.score:.1f}/100\n"
            f"   {reasons}\n   {candidate.url or 'No storefront URL supplied'}"
        )
    reasons = "; ".join(score.reasons) or "no comparable track evidence"
    mismatch_details = ""
    if score.track_mismatches:
        mismatch_details = "\n   Unmatched track details:\n   " + "\n   ".join(
            score.track_mismatches
        )
    return (
        f"{index}. {candidate.title} — {candidate.artist}\n"
        f"   {candidate.country} | {candidate.release_date[:10] or 'date unknown'} | "
        f"{candidate.track_count} tracks | score {score.score:.1f}/100\n"
        f"   {reasons}{mismatch_details}\n"
        f"   {candidate.url or 'No storefront URL supplied'}"
    )


def _normalise_freeform_name(value: str) -> str:
    """Normalise MP4 freeform field labels across case and separator variants."""
    return "".join(character for character in value.casefold() if character.isalnum())


def _normalize_artist_credit(value: str) -> str:
    return " ".join(value.casefold().split())


def _tag_text_values(tags, key: str) -> list[str]:
    value = tags.get(key, [])
    if not value and key.casefold().startswith("txxx:"):
        description = key.split(":", 1)[1]
        getall = getattr(tags, "getall", None)
        if getall is not None:
            value = next(
                (
                    frame
                    for frame in getall("TXXX")
                    if frame.desc.casefold() == description.casefold()
                ),
                [],
            )
    values = list(value) if isinstance(value, (list, tuple)) else [value]
    result: list[str] = []
    for item in values:
        text_values = getattr(item, "text", item)
        items = (
            list(text_values)
            if isinstance(text_values, (list, tuple))
            else [text_values]
        )
        for text_value in items:
            text = _decode_mp4_text(text_value).strip()
            if text:
                result.append(text)
    return result


def _mp4_freeform_values(tags, field_name: str) -> list[str]:
    keys = [
        key
        for key in tags
        if str(key).casefold().startswith("----:com.apple.itunes:")
        and _normalise_freeform_name(str(key).rsplit(":", 1)[-1])
        == _normalise_freeform_name(field_name)
    ]
    return [value for key in keys for value in _tag_text_values(tags, key)]


def _original_tag_values(tags, suffix: str, field_name: str) -> list[str]:
    """Read ORIGINALDATE/ORIGINALYEAR without depending on tag-key casing."""
    if suffix == ".mp3":
        getall = getattr(tags, "getall", None)
        if getall is None:
            return []
        return list(
            dict.fromkeys(
                text
                for frame in getall("TXXX")
                if frame.desc.casefold() == field_name
                for value in frame.text
                if (text := str(value).strip())
            )
        )
    if suffix == ".m4a":
        keys = [
            key
            for key in tags
            if str(key).casefold().startswith("----:com.apple.itunes:")
            and _normalise_freeform_name(str(key).rsplit(":", 1)[-1])
            == _normalise_freeform_name(field_name)
        ]
    else:
        keys = [key for key in tags if str(key).casefold() == field_name]
    values = [value for key in keys for value in _tag_text_values(tags, key)]
    return list(dict.fromkeys(values))


def _preserve_existing_artist_metadata(
    songs: list[Song], files: tuple[Path, ...]
) -> None:
    """Carry forward existing richer artist credits when online enrichment fails."""
    if len(songs) != len(files):
        raise ValueError("Song metadata and local files do not align.")

    original_dates: set[str] = set()
    original_years: set[str] = set()
    catalogue_album_artist = songs[0].album.album_artist if songs else ""
    catalogue_album_artists = list(songs[0].album.album_artists) if songs else []
    catalogue_album_artist_ids = list(songs[0].album.album_artist_ids) if songs else []
    for song, path in zip(songs, files, strict=True):
        song.catalogue_artist = song.artist
        song.catalogue_artists = list(song.artists)
        song.catalogue_artist_ids = list(song.artist_ids)
        song.catalogue_album_artist = catalogue_album_artist
        song.catalogue_album_artists = list(catalogue_album_artists)
        song.catalogue_album_artist_ids = list(catalogue_album_artist_ids)
        suffix = path.suffix.casefold()
        if suffix not in {".m4a", ".flac", ".mp3"}:
            continue
        try:
            if suffix == ".m4a":
                tags = MP4(path).tags or {}
            elif suffix == ".flac":
                tags = FLAC(path).tags or {}
            else:
                tags = MP3(path).tags or {}
        except Exception as error:
            raise ValueError(
                f"Could not inspect existing artist tags in {path.name}: {error}"
            ) from error

        original_dates.update(_original_tag_values(tags, suffix, "originaldate"))
        original_years.update(_original_tag_values(tags, suffix, "originalyear"))
        if suffix == ".m4a":
            artists_key = "----:com.apple.iTunes:ARTISTS"
            artist_ids_key = "----:com.apple.iTunes:MusicBrainz Artist Id"
            display_artist_key = "\xa9ART"
            album_artists_key = "----:com.apple.iTunes:ALBUMARTISTS"
            album_artist_ids_key = "----:com.apple.iTunes:MusicBrainz Album Artist Id"
            album_artist_key = "aART"
        elif suffix == ".flac":
            artists_key = "ARTISTS"
            artist_ids_key = "MUSICBRAINZ_ARTISTID"
            display_artist_key = "ARTIST"
            album_artists_key = "ALBUMARTISTS"
            album_artist_ids_key = "MUSICBRAINZ_ALBUMARTISTID"
            album_artist_key = "ALBUMARTIST"
        else:
            artists_key = "TXXX:ARTISTS"
            artist_ids_key = "TXXX:MusicBrainz Artist Id"
            display_artist_key = "TPE1"
            album_artists_key = "TXXX:ALBUMARTISTS"
            album_artist_ids_key = "TXXX:MusicBrainz Album Artist Id"
            album_artist_key = "TPE2"

        # Keep richer established genre credits when Apple's catalogue supplies
        # only a broad primary genre (for example, Dance).
        genre_key = (
            "\xa9gen" if suffix == ".m4a" else "TCON" if suffix == ".mp3" else "GENRE"
        )
        existing_genres = genre_values(_tag_text_values(tags, genre_key))
        current_genres = genre_values(song.genres or song.genre)
        if len(existing_genres) > len(current_genres):
            song.genres = existing_genres
            logging.info(
                "Preserving richer existing genre values for %s: %s",
                path.name,
                existing_genres,
            )

        if suffix == ".m4a":
            existing_artists = _mp4_freeform_values(tags, "ARTISTS")
            existing_artist_ids = _mp4_freeform_values(tags, "MusicBrainz Artist Id")
        else:
            existing_artists = _tag_text_values(tags, artists_key)
            existing_artist_ids = _tag_text_values(tags, artist_ids_key)
        existing_display_artist = _tag_text_values(tags, display_artist_key)
        catalogue_names = list(song.artists)
        if existing_artists:
            song.artists = _unique_artist_names(existing_artists + catalogue_names)
        elif len(existing_display_artist) > 1:
            song.artists = _unique_artist_names(
                existing_display_artist + catalogue_names
            )
        if existing_artist_ids:
            song.artist_ids = (
                existing_artist_ids if song.artists == existing_artists else []
            )

        if existing_display_artist:
            display = existing_display_artist[0]
            candidates = (
                song.artists
                + list(getattr(song, "catalogue_artists", []))
                + list(getattr(song, "catalogue_album_artists", []))
                + list(song.album.album_artists)
                + [song.album.album_artist]
            )
            resolved_display = _resolve_composite_artist_credit(display, candidates)
            if resolved_display:
                song.artists = _unique_artist_names(song.artists + resolved_display)
            if len(_compact_artist_credit(display)) > len(
                _compact_artist_credit(song.artist)
            ):
                song.artist = display

        if suffix == ".m4a":
            existing_album_artists = _mp4_freeform_values(tags, "ALBUMARTISTS")
            existing_album_artist_ids = _mp4_freeform_values(
                tags, "MusicBrainz Album Artist Id"
            )
        else:
            existing_album_artists = _tag_text_values(tags, album_artists_key)
            existing_album_artist_ids = _tag_text_values(tags, album_artist_ids_key)
        existing_album_artist = _tag_text_values(tags, album_artist_key)
        catalogue_album_names = list(song.album.album_artists)
        if existing_album_artists:
            song.album.album_artists = _unique_artist_names(
                existing_album_artists + catalogue_album_names
            )
        if existing_album_artist_ids:
            song.album.album_artist_ids = existing_album_artist_ids
        if existing_album_artist:
            display = existing_album_artist[0]
            candidates = (
                song.album.album_artists
                + list(getattr(song, "catalogue_album_artists", []))
                + list(getattr(song, "catalogue_artists", []))
                + [song.album.album_artist]
            )
            resolved_display = _resolve_composite_artist_credit(display, candidates)
            if resolved_display:
                song.album.album_artists = _unique_artist_names(
                    song.album.album_artists + resolved_display
                )
            if len(_compact_artist_credit(display)) > len(
                _compact_artist_credit(song.album.album_artist)
            ):
                song.album.album_artist = display

    if len(original_dates) > 1:
        raise ValueError(
            f"Tracks contain conflicting ORIGINALDATE values: {sorted(original_dates)!r}"
        )
    if len(original_years) > 1:
        raise ValueError(
            f"Tracks contain conflicting ORIGINALYEAR values: {sorted(original_years)!r}"
        )
    original_date = next(iter(original_dates), "")
    original_year = next(iter(original_years), "")
    if original_date:
        date_year = original_date[:4]
        if len(date_year) != 4 or not date_year.isdigit():
            raise ValueError(f"Invalid existing ORIGINALDATE: {original_date!r}")
        if original_year and original_year != date_year:
            raise ValueError(
                f"ORIGINALDATE year {date_year} conflicts with ORIGINALYEAR "
                f"{original_year!r}."
            )
    if original_year:
        if len(original_year) != 4 or not original_year.isdigit():
            raise ValueError(f"Invalid existing ORIGINALYEAR: {original_year!r}")
        songs[0].album.original_release_year = original_year

    if original_date:
        songs[0].album.original_release_date = original_date

    if songs[0].album.original_release_date or songs[0].album.original_release_year:
        logging.info(
            "Using existing original release date/year for YEAR: %s",
            songs[0].album.original_release_date
            or songs[0].album.original_release_year,
        )


def _unique_artist_names(values: list[str]) -> list[str]:
    """Merge individual artist names while preserving first-source order."""
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        name = str(value).strip()
        key = _normalize_artist_credit(name)
        if key and key not in seen:
            result.append(name)
            seen.add(key)
    return result


def _resolve_composite_artist_credit(
    credit: str, candidates: list[str]
) -> list[str] | None:
    """Resolve a combined credit only when known whole names give one solution."""
    target = _compact_artist_credit(credit)
    unique: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized = _compact_artist_credit(candidate)
        if normalized and normalized != target and normalized not in seen:
            unique.append(candidate.strip())
            seen.add(normalized)
    if not target or not unique:
        return None

    compact_names = [_compact_artist_credit(name) for name in unique]

    @functools.cache
    def solve(offset: int) -> tuple[tuple[int, ...], ...]:
        if offset == len(target):
            return ((),)
        solutions: list[tuple[int, ...]] = []
        for index, name in enumerate(compact_names):
            if target.startswith(name, offset):
                for tail in solve(offset + len(name)):
                    solution = (index, *tail)
                    if solution not in solutions:
                        solutions.append(solution)
                    if len(solutions) > 1:
                        return tuple(solutions)
        return tuple(solutions)

    solutions = solve(0)
    if len(solutions) != 1 or len(solutions[0]) < 2:
        return None
    return [unique[index] for index in solutions[0]]


def _reconcile_album_artist_credits(songs: list[Song]) -> int:
    """Complete missing track credits using unique names and repeated album evidence.

    A combined value is expanded only when it uniquely matches complete artist
    names already found elsewhere in the catalogue or album credits. An album
    artist is propagated only when independently credited as a track artist on
    at least half the album, with a minimum of two confirming tracks.
    """
    if not songs:
        return 0

    candidates: list[str] = []
    album_artist_names: list[str] = []
    for song in songs:
        candidates.extend(getattr(song, "catalogue_artists", []))
        candidates.append(getattr(song, "catalogue_artist", ""))
        candidates.extend(getattr(song, "catalogue_album_artists", []))
        candidates.append(getattr(song, "catalogue_album_artist", ""))
        candidates.extend(song.artists)
        candidates.append(song.artist)
        candidates.extend(song.album.album_artists)
        candidates.append(song.album.album_artist)
        album_artist_names.extend(getattr(song, "catalogue_album_artists", []))
        album_artist_names.append(getattr(song, "catalogue_album_artist", ""))

    candidates = list(
        dict.fromkeys(name.strip() for name in candidates if name and name.strip())
    )
    album_artist_names = list(
        dict.fromkeys(
            name.strip() for name in album_artist_names if name and name.strip()
        )
    )

    def resolve_names(values: list[str]) -> list[str]:
        resolved: list[str] = []
        for value in values:
            if not value or not value.strip():
                continue
            parts = _resolve_composite_artist_credit(value, candidates)
            for name in parts or [value.strip()]:
                key = _normalize_artist_credit(name)
                if key and key not in {
                    _normalize_artist_credit(existing) for existing in resolved
                }:
                    resolved.append(name)
        return resolved

    album = songs[0].album
    original_album_names = list(album.album_artists)
    resolved_album_names = resolve_names(
        [*original_album_names, album.album_artist, *album_artist_names]
    )
    if resolved_album_names:
        album.album_artists = resolved_album_names
        if album.album_artist_ids and resolved_album_names != original_album_names:
            id_by_name = {
                _normalize_artist_credit(name): artist_id
                for name, artist_id in zip(
                    original_album_names, album.album_artist_ids, strict=False
                )
                if artist_id
            }
            catalogue_names = list(getattr(songs[0], "catalogue_album_artists", []))
            catalogue_ids = list(getattr(songs[0], "catalogue_album_artist_ids", []))
            if len(catalogue_names) == len(catalogue_ids):
                id_by_name.update(
                    {
                        _normalize_artist_credit(name): artist_id
                        for name, artist_id in zip(
                            catalogue_names, catalogue_ids, strict=True
                        )
                        if artist_id
                    }
                )
            album.album_artist_ids = (
                [
                    id_by_name[_normalize_artist_credit(name)]
                    for name in resolved_album_names
                ]
                if all(
                    _normalize_artist_credit(name) in id_by_name
                    for name in resolved_album_names
                )
                else []
            )

    catalogue_track_credits: list[list[str]] = []
    for song in songs:
        raw = list(getattr(song, "catalogue_artists", []))
        catalogue_artist = getattr(song, "catalogue_artist", "")
        if catalogue_artist:
            raw.append(catalogue_artist)
        catalogue_track_credits.append(resolve_names(raw))

    corroborated_album_artists: list[str] = []
    minimum_evidence = max(2, (len(songs) + 1) // 2)
    for album_artist in album_artist_names:
        key = _normalize_artist_credit(album_artist)
        if not key:
            continue
        evidence = sum(
            key in {_normalize_artist_credit(name) for name in credits}
            for credits in catalogue_track_credits
        )
        if (
            evidence >= minimum_evidence
            and album_artist not in corroborated_album_artists
        ):
            corroborated_album_artists.append(album_artist)

    updated = 0
    for song in songs:
        original_names = list(song.artists)
        resolved_names = resolve_names([song.artist, *original_names]) or original_names
        known = {_normalize_artist_credit(name) for name in resolved_names}
        for album_artist in corroborated_album_artists:
            key = _normalize_artist_credit(album_artist)
            if key and key not in known:
                resolved_names.append(album_artist)
                known.add(key)

        if resolved_names != original_names:
            song.artists = resolved_names
            # Existing IDs are retained only if they still map positionally to
            # every resolved artist. A combined-credit ID is never reassigned.
            if song.artist_ids:
                if len(song.artist_ids) == len(original_names) and all(song.artist_ids):
                    id_by_name = {
                        _normalize_artist_credit(name): artist_id
                        for name, artist_id in zip(
                            original_names, song.artist_ids, strict=True
                        )
                    }
                    album_names = list(getattr(song, "catalogue_album_artists", []))
                    album_ids = list(getattr(song, "catalogue_album_artist_ids", []))
                    if len(album_names) == len(album_ids):
                        id_by_name.update(
                            {
                                _normalize_artist_credit(name): artist_id
                                for name, artist_id in zip(
                                    album_names, album_ids, strict=True
                                )
                                if artist_id
                            }
                        )
                    if all(
                        _normalize_artist_credit(name) in id_by_name
                        for name in resolved_names
                    ):
                        song.artist_ids = [
                            id_by_name[_normalize_artist_credit(name)]
                            for name in resolved_names
                        ]
                    else:
                        song.artist_ids = []
                else:
                    song.artist_ids = []
            updated += 1
            logging.info(
                "Completed artist credits for track %s using corroborated album/catalogue evidence: %s",
                song.track_number,
                resolved_names,
            )

    if updated:
        logging.info(
            "Album-wide artist reconciliation completed missing credits on %d track(s).",
            updated,
        )
    return updated


def _validate_artist_credits(
    songs: list[Song], files: tuple[Path, ...] | list[Path] | None = None
) -> None:
    """Refuse to erase featured identities when structured credits are unavailable."""
    import re

    for index, song in enumerate(songs):
        source_name = (
            f" ({files[index].name})"
            if files is not None and index < len(files)
            else ""
        )
        track_label = f"Track {song.track_number}{source_name}"
        title_credits = _artists_from_track_title(song.title)
        combined_artists = list(song.artists)
        known = {_normalize_artist_credit(name) for name in combined_artists}
        for name in title_credits:
            normalized = _normalize_artist_credit(name)
            if normalized and normalized not in known:
                combined_artists.append(name)
                known.add(normalized)
        if (
            len(song.artists) == 1
            and song.artist.strip()
            and _normalize_artist_credit(song.artist)
            != _normalize_artist_credit(song.artists[0])
            and not _composite_artist_credit_matches_subset(
                song.artist, combined_artists
            )
        ):
            raise ValueError(
                f"{track_label} has display ARTIST {song.artist!r}, "
                f"but its structured and title-derived artist identities "
                f"({combined_artists!r}) cannot reconcile the credit safely; "
                "existing files are unchanged."
            )
        has_feature_credit = re.search(
            r"\b(?:feat(?:uring)?|ft)\.?\b", song.title, flags=re.IGNORECASE
        )
        if has_feature_credit and len(combined_artists) < 2:
            raise ValueError(
                f"{track_label} ({song.title!r}) includes a featured "
                "artist credit, but fewer than two individual artist identities "
                "are available. Existing files will not be modified."
            )


def _deduplicate_credit_names_and_ids(
    names: list[str], artist_ids: list[str]
) -> tuple[list[str], list[str]]:
    """Deduplicate repeated identities only when names and IDs align completely.

    Partial or malformed ID lists are retained verbatim: removing an ID without
    a positional name mapping could silently attach it to the wrong contributor.
    """
    if len(names) != len(artist_ids) or not all(artist_ids):
        return list(names), list(artist_ids)
    seen: set[str] = set()
    result_names: list[str] = []
    result_ids: list[str] = []
    for name, artist_id in zip(names, artist_ids, strict=True):
        if artist_id not in seen:
            result_names.append(name)
            result_ids.append(artist_id)
            seen.add(artist_id)
    return result_names, result_ids


def _compact_artist_credit(value: str) -> str:
    """Remove presentation joiners while retaining the artist-name characters."""
    import re

    value = re.sub(
        r"\b(?:feat(?:uring)?|ft)\.?(?=\s|$)", "", value, flags=re.IGNORECASE
    )
    return "".join(character for character in value.casefold() if character.isalnum())


def _composite_artist_credit_matches_subset(display: str, artists: list[str]) -> bool:
    """Match a display credit to an ordered subset of known complete artist names.

    Separators such as ampersands are presentation only. Matching whole known
    names means an artist whose actual name contains an ampersand (for example
    "Chase & Status") remains one identity and is never blindly split.
    """
    from functools import cache

    target = _compact_artist_credit(display)
    names = [_compact_artist_credit(name) for name in artists]
    if not target or not names or any(not name for name in names):
        return False

    @cache
    def match(artist_index: int, offset: int, matched: bool) -> bool:
        if offset == len(target):
            return matched
        if artist_index >= len(names):
            return False
        # A display credit may omit later featured/contributing artists.
        if match(artist_index + 1, offset, matched):
            return True
        name = names[artist_index]
        return target.startswith(name, offset) and match(
            artist_index + 1, offset + len(name), True
        )

    return match(0, 0, False)


def _composite_artist_credit_matches_all(display: str, artists: list[str]) -> bool:
    """Return whether a display ARTIST contains every structured artist in order."""
    target = _compact_artist_credit(display)
    names = [_compact_artist_credit(name) for name in artists]
    return bool(target and names and all(names) and target == "".join(names))


def _artists_from_track_title(title: str) -> list[str]:
    """Extract explicit featured/remix artist names from a track title."""
    import re

    value = str(title or "").strip()
    found: list[str] = []
    featured = re.search(
        r"\b(?:feat(?:uring)?|ft)\.?\s+(.+?)\s*[)\]]?\s*$",
        value,
        flags=re.IGNORECASE,
    )
    if featured:
        credit_text = featured.group(1).strip(" \t()[]")
        found.extend(
            part.strip()
            for part in re.split(
                r"\s*(?:,|&|\band\b)\s*", credit_text, flags=re.IGNORECASE
            )
            if part.strip()
        )

    remix = re.search(
        r"[([]\s*(.+?)\s+remix(?:\s+(?:edit|version))?\s*[)\]]\s*$",
        value,
        flags=re.IGNORECASE,
    )
    if remix is None:
        remix = re.search(
            r"[-\u2013—]\s*(.+?)\s+remix(?:\s+(?:edit|version))?\s*$",
            value,
            flags=re.IGNORECASE,
        )
    if remix:
        name = remix.group(1).strip()
        if name:
            found.append(name)

    result: list[str] = []
    seen: set[str] = set()
    for name in found:
        key = _normalize_artist_credit(name)
        if key and key not in seen:
            result.append(name)
            seen.add(key)
    return result


def _apply_artist_tag_policy(
    songs: list[Song],
    output_fn: Callable[[str], None],
    files: tuple[Path, ...] | list[Path] | None = None,
) -> int:
    """Preserve complete displays; expand only when richer individual credits exist."""
    updated_tracks = 0
    updated_album = False
    for index, song in enumerate(songs):
        source_name = (
            f" ({files[index].name})"
            if files is not None and index < len(files)
            else ""
        )
        track_label = f"Track {song.track_number}{source_name}"
        song.artist_values = []
        artists, artist_ids = _deduplicate_credit_names_and_ids(
            [name.strip() for name in song.artists if name.strip()],
            song.artist_ids,
        )
        # Preserve duplicate names when their MusicBrainz IDs identify distinct artists.
        song.artists = artists
        song.artist_ids = artist_ids

        known = {_normalize_artist_credit(name) for name in artists}
        for credit in _artists_from_track_title(song.title):
            normalized = _normalize_artist_credit(credit)
            if normalized and normalized not in known:
                artists.append(credit)
                known.add(normalized)
        song.artists = artists

        if not artists:
            song.artist_values = [song.artist] if song.artist else []
        elif _composite_artist_credit_matches_all(song.artist, artists):
            song.artist_values = [song.artist]
        elif _composite_artist_credit_matches_subset(song.artist, artists):
            for name in artists:
                compact_name = _compact_artist_credit(name)
                identity_count = sum(
                    _compact_artist_credit(other) == compact_name for other in artists
                )
                if (
                    identity_count > 1
                    and _compact_artist_credit(song.artist).count(compact_name)
                    < identity_count
                ):
                    raise ValueError(
                        f"{track_label} has multiple distinct artist identities sharing "
                        f"the same credited name {name!r}, but its ARTIST display "
                        "credit cannot distinguish them. Review the credits before writing; "
                        "existing files are unchanged."
                    )
            song.artist_values = list(artists)
            updated_tracks += 1
        elif len(artists) == 1 and _normalize_artist_credit(
            song.artist
        ) == _normalize_artist_credit(artists[0]):
            song.artist_values = [song.artist]
        elif len(artists) > 1 and not song.artist:
            song.artist_values = list(artists)
        elif len(artists) > 1:
            raise ValueError(
                f"{track_label} has ARTIST {song.artist!r}, which cannot be "
                "confidently reconciled with the structured artist credits "
                f"{artists!r}. Review the credits before writing; existing files are unchanged."
            )
        elif song.artist:
            song.artist_values = [song.artist]
        else:
            raise ValueError(
                f"{track_label} has no usable artist credit. Existing files are unchanged."
            )

        album = song.album
        album_artist = getattr(album, "album_artist", "")
        album.album_artist_values = []
        album_names, album_ids = _deduplicate_credit_names_and_ids(
            [name.strip() for name in album.album_artists if name.strip()],
            album.album_artist_ids,
        )
        album.album_artists = album_names
        album.album_artist_ids = album_ids
        if not album_names:
            album.album_artist_values = [album_artist] if album_artist else []
        elif _composite_artist_credit_matches_all(album_artist, album_names):
            album.album_artist_values = [album_artist]
        elif _composite_artist_credit_matches_subset(album_artist, album_names):
            album.album_artist_values = list(album_names)
            updated_album = True
        elif len(album_names) == 1 and _normalize_artist_credit(
            album_artist
        ) == _normalize_artist_credit(album_names[0]):
            album.album_artist_values = [album_artist]
        elif len(album_names) > 1:
            album.album_artist_values = list(album_names)
            updated_album = True
        elif album_artist:
            album.album_artist_values = [album_artist]

    if updated_tracks:
        output_fn(
            f"Nova Tag artist policy: expanded ARTIST credits on {updated_tracks} "
            "track(s) using structured individual artist identities."
        )
    if updated_album:
        output_fn(
            "Nova Tag artist policy: expanded ALBUMARTIST credits using structured "
            "individual album-artist identities."
        )
    return updated_tracks


def _decode_mp4_text(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _id3_text_values(tags, frame_id: str) -> list[str]:
    frame = tags.get(frame_id)
    if frame is None:
        return []
    values = getattr(frame, "text", [])
    items = list(values) if isinstance(values, (list, tuple)) else [values]
    return [str(value) for value in items]


def _id3_txxx_values(tags, description: str) -> list[str]:
    return [
        str(value)
        for frame in tags.getall("TXXX")
        if frame.desc.casefold() == description.casefold()
        for value in frame.text
    ]


def _validate_artist_contributor_values(song) -> None:
    """Require the standard ARTIST and structured ARTISTS lists to agree."""
    expected_artist_values = song.artist_values or [song.artist]
    expected_artists = song.artists or [song.artist]
    if expected_artist_values != expected_artists and not (
        len(expected_artist_values) == 1
        and _composite_artist_credit_matches_all(
            expected_artist_values[0], expected_artists
        )
    ):
        raise ValueError(
            "ARTIST and ARTISTS contributor values differ: "
            f"ARTIST={expected_artist_values!r}, ARTISTS={expected_artists!r}. "
            "Every contributor must be represented in both tags; a complete combined ARTIST display is allowed when ARTISTS contains all individual values."
        )


def _verify_mp3_metadata(action: TagAction) -> dict[str, list[str]]:
    """Reopen an MP3 and verify every metadata field Nova Tag writes."""
    song = action.song
    if song is None:
        raise ValueError("MP3 metadata verification has no Song model.")
    _validate_artist_contributor_values(song)
    audio = MP3(action.file)
    tags = audio.tags
    if tags is None:
        raise ValueError("Saved MP3 has no ID3 tags.")

    failures: list[str] = []
    expected_frames = {
        "TIT2": [song.title],
        "TALB": [song.album_name],
        "TPE2": song.album_artist_values or [song.album_artist],
        "TDRC": [song.release_year],
        "TCOP": [song.copyright],
        "TCON": genre_values(song.genres or song.genre),
        "TRCK": [f"{song.track_number}/{song.track_total}"],
        "TPOS": [f"{song.disc_number}/{song.disc_total}"],
    }
    expected_artists = song.artist_values or [song.artist]
    actual_artists = _id3_text_values(tags, "TPE1")
    if actual_artists != expected_artists:
        failures.append(
            f"ARTIST: expected {expected_artists!r}, read back {actual_artists!r}"
        )
    for frame_id, expected in expected_frames.items():
        actual = _id3_text_values(tags, frame_id)
        if actual != expected:
            failures.append(f"{frame_id}: expected {expected!r}, read back {actual!r}")

    for description, expected in (
        ("ARTISTS", song.artists),
        ("ALBUMARTISTS", song.album_artists),
        ("MusicBrainz Artist Id", song.artist_ids),
        ("MusicBrainz Album Artist Id", song.album_artist_ids),
        ("ORIGINALDATE", song.album.original_release_date),
        ("ORIGINALYEAR", song.album.original_release_year),
    ):
        if not expected:
            continue
        actual = _id3_txxx_values(tags, description)
        expected_values = expected if isinstance(expected, list) else [expected]
        if actual != expected_values:
            failures.append(
                f"{description}: expected {expected!r}, read back {actual!r}"
            )

    if song.compilation:
        actual_compilation = _id3_text_values(tags, "TCMP")
        if actual_compilation != ["1"]:
            failures.append(f"TCMP: expected ['1'], read back {actual_compilation!r}")
    elif tags.get("TCMP") is not None:
        failures.append("TCMP: unexpected compilation flag remains.")

    if tags.getall("USLT"):
        failures.append("Embedded unsynchronised USLT lyrics remain.")
    remaining_lyrics = [
        frame.desc
        for frame in tags.getall("TXXX")
        if frame.desc.casefold() in {"lyrics", "unsyncedlyrics"}
    ]
    if remaining_lyrics:
        failures.append(
            f"Embedded unsynchronised TXXX lyrics remain: {remaining_lyrics!r}"
        )

    if action.artwork is not None:
        covers = tags.getall("APIC")
        expected_mime = action.artwork.mimetype.value.casefold()
        if expected_mime == "image/jpg":
            expected_mime = "image/jpeg"
        matching_front_covers = [
            cover
            for cover in covers
            if getattr(cover, "type", None) == 3
            and cover.data == action.artwork.content
            and (
                "image/jpeg"
                if str(cover.mime).casefold() == "image/jpg"
                else str(cover.mime).casefold()
            )
            == expected_mime
        ]
        if len(covers) != 1 or len(matching_front_covers) != 1:
            cover_summary = [
                {
                    "type": getattr(cover, "type", None),
                    "mime": getattr(cover, "mime", None),
                    "bytes": len(getattr(cover, "data", b"")),
                }
                for cover in covers
            ]
            failures.append(
                "Embedded MP3 front-cover verification failed: expected exactly "
                "one matching front-cover image "
                f"({expected_mime}, {len(action.artwork.content)} bytes); "
                f"found {len(covers)} APIC frame(s): {cover_summary!r}."
            )

    if failures:
        raise ValueError("; ".join(failures))
    return {
        "title": _id3_text_values(tags, "TIT2"),
        "artist": actual_artists,
        "year": _id3_text_values(tags, "TDRC"),
        "genre": _id3_text_values(tags, "TCON"),
    }


def _verify_mp4_metadata(action: TagAction) -> dict[str, list[str]]:
    """Read back critical M4A tags after saving; fail rather than report false success."""
    if action.file.suffix.casefold() == ".mp3":
        return _verify_mp3_metadata(action)
    song = action.song
    if song is None or action.file.suffix.casefold() != ".m4a":
        raise ValueError(
            f"Unsupported audio format for metadata verification: {action.file.suffix}"
        )
    _validate_artist_contributor_values(song)
    # Inspect serialized ItemList payloads directly. This parser is independent
    # of Mutagen, the library used to write the tags.
    raw_atoms = read_item_list_data_atoms(action.file)
    raw_tags = read_item_list_text_values(action.file)
    failures: list[str] = []

    def raw_values(key: str) -> list[str]:
        return raw_tags.get(key, [])

    def raw_freeform_values(field_name: str) -> list[str]:
        return [
            value
            for key, values in raw_tags.items()
            if key.casefold().startswith("----:com.apple.itunes:")
            and _normalise_freeform_name(key.rsplit(":", 1)[-1])
            == _normalise_freeform_name(field_name)
            for value in values
        ]

    def raw_freeform_atom_count(field_name: str) -> int:
        return sum(
            len(atoms)
            for key, atoms in raw_atoms.items()
            if key.casefold().startswith("----:com.apple.itunes:")
            and _normalise_freeform_name(key.rsplit(":", 1)[-1])
            == _normalise_freeform_name(field_name)
        )

    def raw_single_payload(key: str, data_type: int) -> bytes | None:
        atoms = raw_atoms.get(key, [])
        if len(atoms) != 1 or len(atoms[0]) != 1 or atoms[0][0][0] != data_type:
            return None
        return atoms[0][0][1]

    expected_text = {
        "\xa9nam": song.title,
        "\xa9ART": song.artist,
        "\xa9alb": song.album_name,
        "aART": song.album_artist,
        "\xa9day": song.release_year,
        "cprt": song.copyright,
    }
    for key, expected in expected_text.items():
        actual_values = raw_values(key)
        expected_values = (
            song.artist_values or [song.artist]
            if key == "\xa9ART"
            else song.album_artist_values or [song.album_artist]
            if key == "aART"
            else [expected]
        )
        atom_count = len(raw_atoms.get(key, []))
        if actual_values != expected_values:
            failures.append(
                f"{key}: expected {expected_values!r}, read back {actual_values!r}"
            )
        if atom_count != 1:
            failures.append(f"{key}: expected exactly one MP4 atom, found {atom_count}")

    for field_name, expected in (
        ("ARTISTS", song.artists),
        ("ALBUMARTISTS", song.album_artists),
    ):
        actual = raw_freeform_values(field_name)
        atom_count = raw_freeform_atom_count(field_name)
        expected_atom_count = 1 if expected else 0
        if actual != expected:
            failures.append(
                f"{field_name}: expected {expected!r}, read back {actual!r}"
            )
        if atom_count != expected_atom_count:
            failures.append(
                f"{field_name}: expected {expected_atom_count} MP4 atom(s), "
                f"found {atom_count}"
            )

    for field_name, expected in (
        ("MusicBrainz Artist Id", song.artist_ids),
        ("MusicBrainz Album Artist Id", song.album_artist_ids),
    ):
        actual = raw_freeform_values(field_name)
        atom_count = raw_freeform_atom_count(field_name)
        expected_atom_count = 1 if expected else 0
        if actual != expected:
            failures.append(
                f"{field_name}: expected {expected!r}, read back {actual!r}"
            )
        if atom_count != expected_atom_count:
            failures.append(
                f"{field_name}: expected {expected_atom_count} MP4 atom(s), "
                f"found {atom_count}"
            )

    expected_binary_tags = {
        "cpil": (21, b"\x01" if song.compilation else b"\x00"),
        "stik": (
            21,
            int(ITEM_KIND_MAPPING[to_item_kind(song.media_kind)]).to_bytes(1, "big"),
        ),
    }
    for key, (data_type, expected) in expected_binary_tags.items():
        actual = raw_single_payload(key, data_type)
        if actual != expected:
            failures.append(f"{key}: expected {expected!r}, read back {actual!r}")

    # Mutagen writes large signed MP4 integer values (including modern Apple
    # catalogue IDs) as 8-byte payloads. Do not assume cnID is always 4 bytes.
    content_id_payload = raw_single_payload("cnID", 21)
    if content_id_payload is None or len(content_id_payload) not in {1, 2, 3, 4, 8}:
        failures.append(
            f"cnID: expected one valid integer payload for {song.content_id!r}, "
            f"read back {content_id_payload!r}"
        )
    else:
        actual_content_id = int.from_bytes(content_id_payload, "big", signed=True)
        if actual_content_id != int(song.content_id):
            failures.append(
                f"cnID: expected {int(song.content_id)!r}, "
                f"read back {actual_content_id!r}"
            )

    expected_genres = genre_values(song.genres or song.genre)
    actual_genres = raw_values("\xa9gen")
    if actual_genres != expected_genres:
        failures.append(
            f"\xa9gen: expected {expected_genres!r}, read back {actual_genres!r}"
        )
    genre_atom_count = len(raw_atoms.get("\xa9gen", []))
    if genre_atom_count != 1:
        failures.append(
            f"\xa9gen: expected exactly one MP4 atom, found {genre_atom_count}"
        )

    for field_name, expected in (
        ("ORIGINALDATE", song.album.original_release_date),
        ("ORIGINALYEAR", song.album.original_release_year),
    ):
        actual = raw_freeform_values(field_name)
        atom_count = raw_freeform_atom_count(field_name)
        if expected and (actual != [expected] or atom_count != 1):
            failures.append(
                f"{field_name}: expected one atom with {[expected]!r}, "
                f"read back {actual!r} in {atom_count} atom(s)"
            )
        elif not expected and (actual or atom_count):
            failures.append(
                f"{field_name}: unexpected value(s) remain: {actual!r} "
                f"in {atom_count} atom(s)"
            )

    expected_positions = {
        "trkn": (int(song.track_number), int(song.track_total)),
        "disk": (int(song.disc_number), int(song.disc_total)),
    }
    for key, expected in expected_positions.items():
        payload = raw_single_payload(key, 0)
        if payload is not None and (
            (key == "trkn" and len(payload) == 8)
            or (key == "disk" and len(payload) == 6)
        ):
            actual = (
                int.from_bytes(payload[2:4], "big"),
                int.from_bytes(payload[4:6], "big"),
            )
        else:
            actual = None
        if actual != expected:
            failures.append(f"{key}: expected {expected!r}, read back {actual!r}")

    expected_advisory = RATING_MAPPING[to_rating(song.rating)]
    advisory_payload = raw_single_payload("rtng", 21)
    actual_advisory = (
        int.from_bytes(advisory_payload, "big")
        if advisory_payload is not None
        else None
    )
    if actual_advisory != expected_advisory:
        failures.append(
            f"ITUNESADVISORY/rtng: expected {expected_advisory}, read back {actual_advisory!r}"
        )

    for key, atoms in raw_atoms.items():
        is_standard_lyrics = key == "\xa9lyr"
        is_legacy_lyrics = key.casefold().startswith("----:") and (
            _normalise_freeform_name(key.rsplit(":", 1)[-1])
            in {"lyrics", "unsyncedlyrics"}
        )
        if atoms and (is_standard_lyrics or is_legacy_lyrics):
            failures.append(f"embedded unsynchronised lyrics remain in {key}")

    if action.file.is_file() and has_id32_unsynced_lyrics(action.file):
        failures.append("embedded unsynchronised lyrics remain in an ID32 atom")

    if action.artwork is not None:
        cover_entries = raw_atoms.get("covr", [])
        expected_cover_type = (
            MP4Cover.FORMAT_JPEG
            if action.artwork.mimetype.value == "image/jpeg"
            else MP4Cover.FORMAT_PNG
        )
        if (
            len(cover_entries) != 1
            or len(cover_entries[0]) != 1
            or cover_entries[0][0][0] != expected_cover_type
            or cover_entries[0][0][1] != action.artwork.content
        ):
            failures.append(
                "embedded artwork is missing or does not match the downloaded Apple artwork"
            )

    if failures:
        raise ValueError("; ".join(failures))

    # Return values from the independently reopened file, not the in-memory
    # Song model, so success logs report what was actually persisted.
    return {
        "title": raw_values("\xa9nam"),
        "artist": raw_values("\xa9ART"),
        "year": raw_values("\xa9day"),
        "genre": raw_values("\xa9gen"),
    }


def _safe_filename_title(title: str) -> str:
    """Replace Windows-invalid filename characters without stripping Unicode."""
    invalid = set('<>:"/\\|?*')
    safe_title = "".join(
        "_" if character in invalid or ord(character) < 32 else character
        for character in title
    ).rstrip(" .")
    safe_title = safe_title or "Untitled"
    reserved_names = {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "CONIN$",
        "CONOUT$",
        *(f"COM{number}" for number in range(1, 10)),
        *(f"LPT{number}" for number in range(1, 10)),
        *(f"COM{number}" for number in ("¹", "²", "³")),
        *(f"LPT{number}" for number in ("¹", "²", "³")),
    }
    device_name = safe_title.split(".", 1)[0].rstrip(" .").upper()
    if device_name in reserved_names:
        safe_title = f"_{safe_title}"
    return safe_title


def _final_filename(action: TagAction) -> Path:
    song = action.song
    if song is None:
        raise ValueError(f"No metadata is available for {action.file.name}")
    track_number = f"{int(song.track_number):02d}"
    if int(song.disc_total) > 1:
        track_number = f"{int(song.disc_number)}-{track_number}"
    title = _safe_filename_title(song.title)
    target = action.file.with_name(f"{track_number} - {title}{action.file.suffix}")
    if len(str(target)) > 240:
        raise ValueError(
            f"Final path exceeds the safe Windows path limit: {target}. "
            "Shorten the track title or album folder path before processing."
        )
    return target


def _plan_finalized_tracks(
    actions: list[TagAction], output_fn: Callable[[str], None]
) -> list[tuple[Path, Path]] | None:
    """Preflight every filename destination before modifying audio metadata."""
    planned: list[tuple[Path, Path]] = []
    destinations: set[str] = set()
    for action in actions:
        try:
            target = _final_filename(action)
        except ValueError as error:
            output_fn(str(error))
            return None
        key = target.name.casefold()
        if key in destinations:
            output_fn(f"Filename collision: multiple tracks would become {target.name}")
            return None
        destinations.add(key)
        source_key = os.path.normcase(str(action.file.resolve()))
        target_key = os.path.normcase(str(target.resolve()))
        if target.exists() and target_key != source_key:
            output_fn(f"Filename collision: destination already exists: {target.name}")
            return None
        planned.append((action.file, target))
    return planned


def _rename_finalized_tracks(
    planned: list[tuple[Path, Path]], output_fn: Callable[[str], None]
) -> bool:
    """Rename tracks and verify every exact destination directory entry."""
    for source, target in planned:
        source_key = os.path.normcase(str(source.resolve()))
        target_key = os.path.normcase(str(target.resolve()))
        if source_key == target_key:
            if source.name == target.name:
                continue
            # Windows treats a case-only rename as the same path. Use a short,
            # same-directory temporary name so the requested casing is applied.
            temporary = source.with_name(f".{source.name}.novatag-tmp")
            if temporary.exists():
                output_fn(
                    f"Rename failed for {source.name}: temporary path already exists."
                )
                return False
            try:
                source.rename(temporary)
                temporary.rename(target)
            except OSError as error:
                if temporary.exists():
                    try:
                        temporary.rename(source)
                    except OSError as rollback_error:
                        output_fn(
                            f"Rename failed for {source.name}: {error}; "
                            f"temporary-file rollback also failed: {rollback_error}"
                        )
                        return False
                output_fn(f"Rename failed for {source.name}: {error}")
                return False
        else:
            try:
                source.rename(target)
            except OSError as error:
                output_fn(f"Rename failed for {source.name}: {error}")
                return False
        output_fn(f"Renamed: {source.name} -> {target.name}")

    for _, target in planned:
        try:
            directory_names = {entry.name for entry in target.parent.iterdir()}
        except OSError as error:
            output_fn(f"Could not verify finalized directory {target.parent}: {error}")
            return False
        if not target.is_file() or target.name not in directory_names:
            output_fn(
                f"Final filename verification failed: expected exact path {target.name}."
            )
            return False
    return True


def _raise_staged_error(message: str) -> None:
    raise RuntimeError(message)


def _rollback_staged_publish(
    transaction_dir: Path,
    backups: list[tuple[Path, Path]],
    published: list[Path],
    output_fn: Callable[[str], None],
) -> bool:
    """Restore original album paths after an incomplete staged-file publish."""
    failures: list[str] = []
    for target in reversed(published):
        try:
            target.unlink(missing_ok=True)
        except OSError as error:
            failures.append(f"could not remove {target.name}: {error}")
    for backup, original in reversed(backups):
        try:
            if backup.exists():
                backup.replace(original)
        except OSError as error:
            failures.append(f"could not restore {original.name}: {error}")
    if failures:
        output_fn(
            "Automatic rollback was incomplete. Recovery files were retained at "
            f"{transaction_dir}: {'; '.join(failures)}"
        )
        return False
    shutil.rmtree(transaction_dir, ignore_errors=True)
    return True


def _run_cancellable(operation: Callable[[], object], cancel_event=None):
    """Run a read-only blocking operation without freezing cancellation feedback."""
    if cancel_event is None:
        return operation()

    completed = threading.Event()
    outcome: dict[str, object] = {}

    def run() -> None:
        try:
            outcome["value"] = operation()
        except BaseException as error:
            outcome["error"] = error
        finally:
            completed.set()

    threading.Thread(
        target=run,
        name="NovaTagCancellableLookup",
        daemon=True,
    ).start()
    while not completed.wait(0.1):
        _raise_if_cancelled(cancel_event)
    _raise_if_cancelled(cancel_event)
    error = outcome.get("error")
    if isinstance(error, BaseException):
        raise error
    return outcome.get("value")


def _raise_if_cancelled(cancel_event) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise InterruptedError(
            "Album processing was cancelled. No further changes will be made."
        )


def _stage_tag_and_publish(
    actions: list[TagAction],
    planned_renames: list[tuple[Path, Path]],
    album_folder: Path,
    output_fn: Callable[[str], None],
    cancel_event=None,
) -> tuple[Path, list[tuple[Path, Path]], list[Path], list[TagAction]]:
    """Tag and verify working copies, then publish them with originals recoverable."""
    transaction_dir = Path(
        tempfile.mkdtemp(prefix=".novatag-", dir=album_folder.parent)
    )
    staged_root = transaction_dir / "staged"
    backup_root = transaction_dir / "originals"
    staged_actions: list[TagAction] = []
    backups: list[tuple[Path, Path]] = []
    published: list[Path] = []

    try:
        for index, (action, (original, target)) in enumerate(
            zip(actions, planned_renames, strict=True), start=1
        ):
            _raise_if_cancelled(cancel_event)
            staged_folder = staged_root / f"{index:03d}"
            staged_folder.mkdir(parents=True)
            staged_file = staged_folder / original.name
            shutil.copy2(original, staged_file)
            staged_action = TagAction(
                file=staged_file,
                song=action.song,
                should_backup=False,
                artwork=action.artwork,
                disc_number=action.disc,
                track_number=action.track,
            )
            output_fn(
                f"Applying metadata to staged copy {index}/{len(actions)}: "
                f"{original.name}"
            )
            staged_action.apply()
            if staged_action.successful is not True:
                _raise_staged_error(
                    f"Metadata tagging failed for {original.name}: "
                    f"{staged_action.result}"
                )
            try:
                saved_values = (
                    _verify_mp3_metadata(staged_action)
                    if staged_file.suffix.casefold() == ".mp3"
                    else _verify_mp4_metadata(staged_action)
                )
            except Exception as error:
                raise RuntimeError(
                    f"Saved metadata verification failed for {original.name}: {error}"
                ) from error

            file_stat = staged_file.stat()
            output_fn(
                f"Verified staged file {original.name}: "
                f"size={file_stat.st_size}; modified_ns={file_stat.st_mtime_ns}"
            )
            year_label = (
                f"YEAR={saved_values['year']!r} (MP4 YEAR atom)"
                if staged_file.suffix.casefold() == ".m4a"
                else f"YEAR={saved_values['year']!r}"
            )
            output_fn(
                f"Verified saved tags for {original.name}: "
                f"TITLE={saved_values['title']!r}; "
                f"ARTIST={saved_values['artist']!r}; "
                f"{year_label}; GENRE={saved_values['genre']!r}"
            )

            staged_target = staged_file.with_name(target.name)
            if staged_target != staged_file:
                staged_file.replace(staged_target)
            staged_action.file = staged_target
            staged_actions.append(staged_action)

        _raise_if_cancelled(cancel_event)
        backup_root.mkdir()
        for index, (original, _) in enumerate(planned_renames, start=1):
            backup = backup_root / f"{index:03d}-{original.name}"
            original.replace(backup)
            backups.append((backup, original))

        _raise_if_cancelled(cancel_event)
        for (_, target), staged_action in zip(
            planned_renames, staged_actions, strict=True
        ):
            _raise_if_cancelled(cancel_event)
            staged_action.file.replace(target)
            published.append(target)
            output_fn(f"Published validated file: {target.name}")

        for target in published:
            if not target.is_file() or target.name not in {
                entry.name for entry in target.parent.iterdir()
            }:
                _raise_staged_error(
                    f"Final file verification failed for {target.name}."
                )
    except Exception:
        if backups or published:
            _rollback_staged_publish(transaction_dir, backups, published, output_fn)
        else:
            shutil.rmtree(transaction_dir, ignore_errors=True)
        raise
    else:
        return transaction_dir, backups, published, staged_actions


def review_album(
    folder: Path,
    country: str = "us",
    limit: int = 50,
    *,
    input_fn=input,
    output_fn=print,
    converter=None,
    conversion_quality: str = "alac",
    interactive: bool = True,
    state_store: ProcessingStateStore | None = None,
    force: bool = False,
    select_candidate_fn: Callable[[list[CandidateScore]], int | str | None]
    | None = None,
    preview_only: bool = False,
    progress_fn: Callable[[str], None] | None = None,
    cancel_event=None,
) -> tuple[CandidateScore | None, CommandResult]:
    """Select an edition and either preview the plan or finalize the album.

    Preview mode performs local reads and metadata lookups only. It never saves
    approval state, converts/deletes files, writes tags, renames tracks, or saves
    artwork to disk.
    """
    _raise_if_cancelled(cancel_event)
    single_track_mode = folder.is_file()
    if state_store is not None and not force and not single_track_mode:
        inspected_album = inspect_local_album(folder)
        if state_store.is_completed(inspected_album, country):
            output_fn(
                "This album is already finalized and its output files are unchanged."
            )
            return None, CommandResult.SUCCESS
    local_album, ranked = _run_cancellable(
        lambda: discover_album_editions(folder, country=country, limit=limit),
        cancel_event,
    )
    _raise_if_cancelled(cancel_event)
    output_fn(
        f"Local album: {local_album.artist or 'Unknown artist'} — {local_album.album}"
    )
    output_fn(f"Folder: {local_album.path}")
    output_fn(f"Tracks inspected: {len(local_album.tracks)}")
    selected = select_confident_candidate(ranked)
    manual_url_selected = False
    if not ranked and selected is None:
        if single_track_mode:
            output_fn(
                "No matching Apple Music recordings were found. No files were changed."
            )
            return None, CommandResult.FAIL
        if not interactive or select_candidate_fn is None:
            output_fn(
                "No Apple/iTunes album editions were found. No files were changed."
            )
            return None, CommandResult.FAIL
        output_fn(
            "No search candidates were found. You can provide an Apple Music album URL."
        )
        choice = select_candidate_fn([])
        if not isinstance(choice, str) or not choice.strip():
            output_fn("Review cancelled. No files were changed.")
            return None, CommandResult.SUCCESS
        choice_url = choice
        try:
            selected = _run_cancellable(
                lambda: lookup_album_candidate_url(choice_url, local_album, country),
                cancel_event,
            )
        except (ValueError, TypeError, novatagStoreConnectionError) as error:
            output_fn(f"Apple Music URL validation failed: {error}")
            return None, CommandResult.FAIL
        manual_url_selected = True
        output_fn("Manually supplied Apple Music URL passed track validation:")
        output_fn(format_candidate(selected, 1))
    if selected is not None:
        if not manual_url_selected:
            output_fn("\nHigh-confidence edition match; selected automatically:")
            output_fn(format_candidate(selected, 1))
    else:
        approved_id = (
            state_store.approved_candidate_id(local_album, country)
            if state_store is not None and not single_track_mode
            else None
        )
        if approved_id is not None:
            selected = next(
                (
                    score
                    for score in ranked
                    if score.candidate.collection_id == approved_id
                ),
                None,
            )
            if selected is not None:
                output_fn("\nRestored the previously approved edition:")
                output_fn(format_candidate(selected, 1))

        if selected is None and not interactive:
            output_fn(
                "\nManual edition review is required. No edition was selected and "
                "no files were changed. Run 'novatag review' interactively to approve "
                "an edition; the approval will be remembered for automatic retries."
            )
            for index, score in enumerate(ranked, start=1):
                output_fn(format_candidate(score, index))
            return None, CommandResult.NEEDS_REVIEW

        if selected is None:
            output_fn(
                "\nThe edition match is ambiguous. Please choose the correct edition:"
            )
            for index, score in enumerate(ranked, start=1):
                output_fn(format_candidate(score, index))
            if select_candidate_fn is not None:
                choice = select_candidate_fn(ranked)
                if choice is None or choice == 0:
                    output_fn("Review cancelled. No files were changed.")
                    return None, CommandResult.SUCCESS
                if isinstance(choice, str):
                    if single_track_mode:
                        output_fn(
                            "Enter a candidate number for an individual track; "
                            "album URLs are not accepted here."
                        )
                        return None, CommandResult.FAIL
                    choice_url = choice
                    try:
                        selected = _run_cancellable(
                            lambda: lookup_album_candidate_url(
                                choice_url, local_album, country
                            ),
                            cancel_event,
                        )
                    except (
                        ValueError,
                        TypeError,
                        novatagStoreConnectionError,
                    ) as error:
                        output_fn(f"Apple Music URL validation failed: {error}")
                        return None, CommandResult.FAIL
                    manual_url_selected = True
                    output_fn(
                        "Manually supplied Apple Music URL passed track validation:"
                    )
                    output_fn(format_candidate(selected, 1))
                elif not 1 <= choice <= len(ranked):
                    output_fn("The edition selector returned an invalid choice.")
                    return None, CommandResult.FAIL
            else:
                output_fn(
                    "\nChoose the correct edition by number, or enter 0 to cancel."
                )
                while True:
                    answer = input_fn(f"Selection [0-{len(ranked)}]: ").strip()
                    if answer.isdigit() and 0 <= int(answer) <= len(ranked):
                        break
                    output_fn("Enter a valid candidate number, or 0 to cancel.")
                choice = int(answer)
                if choice == 0:
                    output_fn("Review cancelled. No files were changed.")
                    return None, CommandResult.SUCCESS
            if not isinstance(choice, str):
                selected = ranked[choice - 1]
                output_fn("\nManually selected edition:")
                output_fn(format_candidate(selected, choice))

    if selected is None:
        output_fn("No edition was selected. No files were changed.")
        return None, CommandResult.FAIL

    if selected.single_track_match:
        try:
            disc_number = int(selected.candidate.raw.get("discNumber", 1))
            track_number = int(selected.candidate.raw["trackNumber"])
        except (KeyError, TypeError, ValueError):
            output_fn(
                "The selected Apple recording has no valid track position. "
                "No files were changed."
            )
            return None, CommandResult.FAIL
        if disc_number < 1 or track_number < 1:
            output_fn(
                "The selected Apple recording has no valid track position. "
                "No files were changed."
            )
            return None, CommandResult.FAIL
        local_track = replace(
            local_album.tracks[0], disc_number=disc_number, track_number=track_number
        )
        local_album = replace(local_album, tracks=(local_track,))

    if not selected.positions_unambiguous:
        output_fn(
            "Duplicate disc/track positions prevent safe metadata matching. No files were changed."
        )
        return None, CommandResult.FAIL
    if selected.compared_tracks != len(
        local_album.tracks
    ) or not candidate_track_match_is_acceptable(selected):
        mismatch_details = (
            " | ".join(selected.track_mismatches)
            or "No comparable track titles were available."
        )
        output_fn(
            "The selected edition failed track-title verification. "
            f"Unmatched tracks: {mismatch_details}. No files were changed."
        )
        return None, CommandResult.FAIL
    if not selected.candidate.url:
        output_fn(
            "The selected edition has no Apple/iTunes URL. No files were changed."
        )
        return None, CommandResult.FAIL

    _raise_if_cancelled(cancel_event)
    output_fn("Retrieving metadata for the selected edition...")
    try:
        songs = _run_cancellable(lambda: to_songs(selected.candidate.url), cancel_event)
    except InterruptedError:
        raise
    except Exception as error:
        output_fn(f"Metadata retrieval failed: {error}. No files were changed.")
        return None, CommandResult.FAIL
    _raise_if_cancelled(cancel_event)
    if not songs:
        output_fn(
            "The selected edition returned no track metadata. No files were changed."
        )
        return None, CommandResult.FAIL
    collection_ids = {song.collection_id for song in songs}
    if collection_ids != {selected.candidate.collection_id}:
        output_fn(
            "The Apple/iTunes lookup returned a different collection ID than the selected edition. "
            "No files were changed."
        )
        return None, CommandResult.FAIL

    songs_by_position: dict[tuple[int, int], Song] = {}
    for song in songs:
        position = (int(song.disc_number), int(song.track_number))
        if position in songs_by_position and not selected.single_track_match:
            output_fn(
                f"Apple/iTunes metadata contains duplicate position {position[0]}-{position[1]}. "
                "No files were changed."
            )
            return None, CommandResult.FAIL
        songs_by_position.setdefault(position, song)

    matched_songs: list[Song] = []
    if selected.single_track_match:
        song = next(
            (song for song in songs if song.content_id == selected.candidate.track_id),
            None,
        )
        if song is None:
            output_fn(
                "The selected Apple recording ID was not present in the parent collection lookup. "
                "No files were changed."
            )
            return None, CommandResult.FAIL
        matched_songs.append(song)
    else:
        for track in local_album.tracks:
            song = songs_by_position.get((track.disc_number, track.track_number))
            if song is None:
                output_fn(
                    f"No Apple/iTunes metadata exists for disc {track.disc_number}, "
                    f"track {track.track_number}. No files were changed."
                )
                return None, CommandResult.FAIL
            matched_songs.append(song)

    # Album mode requires every local position to resolve. Individual-track mode
    # resolves the exact Apple track ID above, not merely a matching position.
    if not selected.single_track_match and len(matched_songs) != len(
        local_album.tracks
    ):
        output_fn(
            "The selected edition did not resolve every local track. "
            "No files were changed."
        )
        return None, CommandResult.FAIL

    _raise_if_cancelled(cancel_event)
    output_fn("Retrieving square artwork from the Apple/iTunes catalogue...")
    try:
        artwork = _run_cancellable(lambda: to_artwork(songs, 100000), cancel_event)
    except InterruptedError:
        raise
    except Exception as error:
        output_fn(f"Artwork retrieval failed: {error}. No files were changed.")
        return None, CommandResult.FAIL
    _raise_if_cancelled(cancel_event)
    if artwork is None:
        output_fn(
            "No Apple Music page or catalogue artwork was available; "
            "existing embedded artwork will be retained."
        )

    _raise_if_cancelled(cancel_event)
    # Preserve existing M4A artist values before online enrichment can replace them.
    # MusicBrainz identities take precedence when available; on service failure,
    # existing values remain intact and incomplete featured credits block writes.
    try:
        _preserve_existing_artist_metadata(matched_songs, local_album.audio_files)
        _run_cancellable(
            lambda: enrich_songs_with_musicbrainz(
                matched_songs, local_album.audio_files
            ),
            cancel_event,
        )
        _reconcile_album_artist_credits(matched_songs)
        _validate_artist_credits(matched_songs, local_album.audio_files)
    except InterruptedError:
        raise
    except Exception as error:
        output_fn(
            f"Artist metadata safety check failed: {error}. No files were changed."
        )
        return None, CommandResult.FAIL
    _raise_if_cancelled(cancel_event)
    _apply_artist_tag_policy(matched_songs, output_fn, local_album.audio_files)

    # FFmpeg writes each FLAC beside its source with an M4A extension. Plan the
    # final paths now so filename collisions are found before conversion deletes
    # any original FLAC source.
    tagging_files = [
        source.with_suffix(".m4a") if source.suffix.casefold() == ".flac" else source
        for source in local_album.audio_files
    ]
    actions = [
        TagAction(
            file=audio_path,
            song=song,
            should_backup=False,
            artwork=artwork,
            disc_number=DiscNumber(track.disc_number),
            track_number=TrackNumber(track.track_number),
        )
        for track, audio_path, song in zip(
            local_album.tracks, tagging_files, matched_songs, strict=True
        )
    ]
    planned_renames = _plan_finalized_tracks(actions, output_fn)
    if planned_renames is None:
        output_fn("Filename preflight failed. No files were changed.")
        return None, CommandResult.FAIL

    if preview_only:
        output_fn(
            "\nREAD-ONLY PREVIEW — no album files or processing state were changed."
        )
        output_fn(
            f"Selected Apple Music edition: {selected.candidate.title} — "
            f"{selected.candidate.artist}"
        )
        output_fn(f"Apple Music URL: {selected.candidate.url}")
        output_fn(f"Tracks planned: {len(actions)}")
        for action, (_, target) in zip(actions, planned_renames, strict=True):
            song = action.song
            if song is None:
                output_fn(
                    f"  {action.file.name} -> {target.name}: metadata unavailable"
                )
                continue
            artists = song.artist_values or [song.artist]
            genres = genre_values(song.genres or song.genre)
            output_fn(
                f"  {action.file.name} -> {target.name} | "
                f"TITLE={song.title!r} | ARTIST={artists!r} | "
                f"ALBUM={song.album_name!r} | YEAR={song.release_year!r} | "
                f"GENRE={genres!r}"
            )
        if artwork is None:
            output_fn(
                "Artwork: no new Apple Music artwork; existing embedded art "
                "would be retained."
            )
        else:
            output_fn(
                f"Artwork: Apple Music image available ({artwork.mimetype.value}, "
                f"{len(artwork.content)} bytes)."
            )
        flac_count = sum(
            path.suffix.casefold() == ".flac" for path in local_album.audio_files
        )
        output_fn(
            f"Conversion plan: {flac_count} FLAC file(s) would be converted "
            "to ALAC M4A."
        )
        output_fn(
            "Preview complete. To make changes, use the separate Process album button."
        )
        return selected, CommandResult.SUCCESS

    _raise_if_cancelled(cancel_event)
    if state_store is not None and not single_track_mode:
        state_store.save_approval(
            local_album, selected.candidate.collection_id, country
        )

    flac_files = tuple(
        path for path in local_album.audio_files if path.suffix.casefold() == ".flac"
    )
    conversions: list[ConversionResult] = []
    if flac_files:
        output_fn(
            f"Converting {len(flac_files)} FLAC track(s) to "
            f"{'AAC M4A 400 kbps' if conversion_quality == 'aac_400' else 'ALAC M4A'} "
            "before metadata tagging."
        )
        try:
            active_converter = converter or convert_flac_to_alac
            if converter is None:
                conversions = active_converter(
                    flac_files,
                    cancel_event=cancel_event,
                    conversion_quality=conversion_quality,
                )
            else:
                conversions = (
                    active_converter(flac_files, cancel_event=cancel_event)
                    if cancel_event is not None
                    else active_converter(flac_files)
                )
        except InterruptedError:
            raise
        except Exception as error:
            output_fn(f"Conversion failed: {error}")
            output_fn(
                "Original FLAC files have been retained. No metadata was changed."
            )
            return None, CommandResult.FAIL
        converted_sources = {result.source for result in conversions}
        if converted_sources != set(flac_files):
            output_fn(
                "The converter did not return a validated output for every FLAC source. "
                "Metadata was not changed."
            )
            return None, CommandResult.FAIL
        expected_outputs = {source.with_suffix(".m4a") for source in flac_files}
        actual_outputs = {result.output for result in conversions}
        if actual_outputs != expected_outputs:
            output_fn(
                "The converter returned unexpected M4A destinations. Metadata was not changed."
            )
            return None, CommandResult.FAIL
        for result in conversions:
            output_fn(
                f"Converted: {result.source.name} -> {result.output.name} "
                f"({result.sample_rate} Hz, {result.channels} channel(s))"
            )
        output_fn(
            "Original FLAC files were deleted after all converted outputs passed validation."
        )

    output_fn(
        f"Preparing and verifying metadata on temporary copies of {len(actions)} track(s)..."
    )
    try:
        transaction_dir, backups, published, staged_actions = _stage_tag_and_publish(
            actions,
            planned_renames,
            local_album.path,
            output_fn,
            cancel_event=cancel_event,
        )
    except InterruptedError:
        raise
    except Exception as error:
        output_fn(f"Staged metadata processing failed: {error}")
        output_fn(
            "The run stopped before reporting success. Any publication-stage rollback "
            "result is reported above."
        )
        return None, CommandResult.FAIL

    actions = staged_actions
    formats = {action.file.suffix.casefold() for action in actions}
    if formats == {".m4a"}:
        output_fn(
            "Metadata, artist tags, explicitness and embedded artwork verified on all M4A tracks."
        )
    elif formats == {".mp3"}:
        output_fn(
            "Metadata, artist tags, year, genres and embedded artwork verified on all MP3 tracks."
        )
    else:
        output_fn("Metadata and required tags verified on all tracks.")
    original_video = local_album.path / "cover-animated-original.mp4"
    try:
        animated_cover = create_animated_cover(
            selected.candidate.collection_id,
            _apple_music_storefront(selected.candidate.url, country),
            local_album.path,
            progress_fn=progress_fn,
        )
    except Exception as error:
        output_fn(
            "Animated Apple Music artwork could not be saved; the static embedded "
            f"cover remains available: {error}"
        )
    else:
        if animated_cover is None:
            output_fn(
                "Apple Music did not provide animated artwork for this edition; "
                "the static embedded cover remains available."
            )
        else:
            output_fn(f"Animated artwork sidecar ready: {animated_cover.name}")

    if original_video.is_file():
        output_fn(
            "Original animated cover video retained in the album folder: "
            f"{original_video.name}. The original and converted artwork are both kept."
        )

    if state_store is not None and not single_track_mode:
        try:
            state_store.mark_completed(
                local_album, selected.candidate.collection_id, country
            )
        except Exception as error:
            output_fn(f"Could not record album completion: {error}")
            _rollback_staged_publish(transaction_dir, backups, published, output_fn)
            return None, CommandResult.FAIL

    try:
        shutil.rmtree(transaction_dir)
    except OSError as error:
        output_fn(
            f"Temporary recovery files could not be cleaned automatically: "
            f"{transaction_dir} ({error})"
        )
    output_fn("Album finalization complete: metadata applied and filenames updated.")
    return selected, CommandResult.SUCCESS
