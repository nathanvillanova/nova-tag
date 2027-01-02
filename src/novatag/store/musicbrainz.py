"""Helpers for reading structured MusicBrainz artist credits.

MusicBrainz artist credits are structured records.  In particular, their
``joinphrase`` values are presentation text, not delimiters to split on.
"""

from collections.abc import Mapping, Sequence
from email.utils import parsedate_to_datetime
from dataclasses import dataclass, field
import json
import logging
import os
from pathlib import Path
import tempfile
import threading
import time
from typing import Any
import urllib.error
import urllib.request
import uuid

from novatag.errors import novatagMusicBrainzConnectionError
from novatag.store.dependencies import app_data_directory

MUSICBRAINZ_API = (
    "https://musicbrainz.org/ws/2/release/{}?inc=artist-credits+recordings&fmt=json"
)
MUSICBRAINZ_USER_AGENT = "NovaTag/0.11.0 (https://github.com/nathanvillanova/nova-tag)"
_REQUEST_INTERVAL_SECONDS = 1.1
_RETRY_BACKOFF_SECONDS = 2.0
_request_lock = threading.Lock()
MUSICBRAINZ_CACHE_TTL_SECONDS = 30 * 24 * 60 * 60
_last_request_at = 0.0
_cache_maintenance_done = False


@dataclass(frozen=True)
class MusicBrainzArtist:
    """One artist identity as credited on a MusicBrainz release or recording."""

    credited_name: str
    artist_id: str | None
    joinphrase: str = ""


def parse_artist_credit(value: Any) -> list[MusicBrainzArtist]:
    """Parse MusicBrainz ``artist-credit`` JSON without guessing identities.

    The API may append a plain string to an artist-credit list for a trailing
    join phrase.  That text is presentation-only and is deliberately not
    treated as an artist.
    """
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        return []

    artists: list[MusicBrainzArtist] = []
    for item in value:
        if not isinstance(item, Mapping):
            continue

        artist = item.get("artist")
        if not isinstance(artist, Mapping):
            continue

        credited_name = item.get("name")
        if not isinstance(credited_name, str) or not credited_name.strip():
            credited_name = artist.get("name")
        if not isinstance(credited_name, str) or not credited_name.strip():
            continue

        artist_id = artist.get("id")
        if not isinstance(artist_id, str) or not artist_id.strip():
            artist_id = None

        joinphrase = item.get("joinphrase", "")
        if not isinstance(joinphrase, str):
            joinphrase = ""

        artists.append(
            MusicBrainzArtist(
                credited_name=credited_name.strip(),
                artist_id=artist_id,
                joinphrase=joinphrase,
            )
        )

    return artists


def artist_credit_display(artists: Sequence[MusicBrainzArtist]) -> str:
    """Rebuild the MusicBrainz display credit from credited names/join phrases."""
    return "".join(artist.credited_name + artist.joinphrase for artist in artists)


def artist_credit_names(artists: Sequence[MusicBrainzArtist]) -> list[str]:
    """Preserve credited names; deduplicate only repeated known artist IDs."""
    names: list[str] = []
    seen_ids: set[str] = set()
    for artist in artists:
        if artist.artist_id:
            if artist.artist_id in seen_ids:
                continue
            seen_ids.add(artist.artist_id)
        # Without an ID, equal display names do not prove equal identity.
        # Preserve both and let the downstream credit policy require review
        # when the display string cannot distinguish the participants.
        names.append(artist.credited_name)
    return names


@dataclass(frozen=True)
class MusicBrainzReleaseCredits:
    """Structured album and per-track credits parsed from a release response."""

    album_artists: list[str]
    track_artists: dict[tuple[int, int], list[str]]
    album_artist_ids: list[str]
    track_artist_ids: dict[tuple[int, int], list[str]]
    album_artist_display: str = ""
    track_artist_display: dict[tuple[int, int], str] = field(default_factory=dict)


def parse_release_credits(payload: Mapping[str, Any]) -> MusicBrainzReleaseCredits:
    """Extract release artist credits and recording credits by disc/track.

    MusicBrainz release responses use ``media[].position`` for the disc and
    ``tracks[].position`` for the track.  Recording-level credits take
    precedence over track-level credits when present.
    """
    album_credit = parse_artist_credit(payload.get("artist-credit"))
    album_artists = artist_credit_names(album_credit)
    album_artist_ids = _artist_ids(album_credit)
    track_artists: dict[tuple[int, int], list[str]] = {}
    track_artist_ids: dict[tuple[int, int], list[str]] = {}
    track_artist_display: dict[tuple[int, int], str] = {}

    media = payload.get("media", [])
    if not isinstance(media, Sequence) or isinstance(media, (str, bytes)):
        media = []

    for medium_index, medium in enumerate(media, start=1):
        if not isinstance(medium, Mapping):
            continue
        disc_number = _positive_position(medium.get("position"), medium_index)
        tracks = medium.get("tracks", [])
        if not isinstance(tracks, Sequence) or isinstance(tracks, (str, bytes)):
            continue

        for track_index, track in enumerate(tracks, start=1):
            if not isinstance(track, Mapping):
                continue
            track_number = _positive_position(track.get("position"), track_index)
            recording = track.get("recording")
            recording_credit = (
                recording.get("artist-credit")
                if isinstance(recording, Mapping)
                else None
            )
            credit = recording_credit or track.get("artist-credit")
            parsed_credit = parse_artist_credit(credit)
            names = artist_credit_names(parsed_credit)
            ids = _artist_ids(parsed_credit)
            if names:
                track_artists[(disc_number, track_number)] = names
                track_artist_display[(disc_number, track_number)] = (
                    artist_credit_display(parsed_credit)
                )
            if ids:
                track_artist_ids[(disc_number, track_number)] = ids

    return MusicBrainzReleaseCredits(
        album_artists=album_artists,
        track_artists=track_artists,
        album_artist_ids=album_artist_ids,
        track_artist_ids=track_artist_ids,
        album_artist_display=artist_credit_display(album_credit),
        track_artist_display=track_artist_display,
    )


def _artist_ids(artists: Sequence[MusicBrainzArtist]) -> list[str]:
    """Return unique MusicBrainz artist IDs in credited order."""
    return list(
        dict.fromkeys(artist.artist_id for artist in artists if artist.artist_id)
    )


def _positive_position(value: Any, fallback: int) -> int:
    try:
        position = int(value)
    except (TypeError, ValueError):
        return fallback
    return position if position > 0 else fallback


@dataclass(frozen=True)
class ContributorAudit:
    """Audit-only composer/producer credits; never written to audio tags."""

    composers: dict[tuple[int, int], list[str]]
    producers: dict[tuple[int, int], list[str]]


def _collect_artist_relations(value: Any, found: dict[str, list[str]]) -> None:
    """Collect composer/producer artist relationships from nested MB objects."""
    if isinstance(value, Mapping):
        relations = value.get("relations", [])
        if isinstance(relations, Sequence) and not isinstance(relations, (str, bytes)):
            for relation in relations:
                if not isinstance(relation, Mapping):
                    continue
                role = str(relation.get("type", "")).casefold()
                artist = relation.get("artist")
                if role in {"composer", "producer"} and isinstance(artist, Mapping):
                    name = artist.get("name")
                    if isinstance(name, str) and name.strip():
                        found.setdefault(role, []).append(name.strip())
                # A recording may link to a work whose own relations hold
                # composer credits. Recurse into nested work/recording data.
                for key in ("work", "recording"):
                    nested = relation.get(key)
                    if isinstance(nested, Mapping):
                        _collect_artist_relations(nested, found)
        for key in ("work", "recording"):
            nested = value.get(key)
            if isinstance(nested, Mapping):
                _collect_artist_relations(nested, found)
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for item in value:
            _collect_artist_relations(item, found)


def parse_contributor_audit(payload: Mapping[str, Any]) -> ContributorAudit:
    """Extract composer/producer relationships by disc and track for review only."""
    composers: dict[tuple[int, int], list[str]] = {}
    producers: dict[tuple[int, int], list[str]] = {}
    media = payload.get("media", [])
    if not isinstance(media, Sequence) or isinstance(media, (str, bytes)):
        return ContributorAudit(composers, producers)
    for medium_index, medium in enumerate(media, start=1):
        if not isinstance(medium, Mapping):
            continue
        disc = _positive_position(medium.get("position"), medium_index)
        tracks = medium.get("tracks", [])
        if not isinstance(tracks, Sequence) or isinstance(tracks, (str, bytes)):
            continue
        for track_index, track in enumerate(tracks, start=1):
            if not isinstance(track, Mapping):
                continue
            position = _positive_position(track.get("position"), track_index)
            found: dict[str, list[str]] = {}
            recording = track.get("recording")
            _collect_artist_relations(recording, found)
            for role, destination in (("composer", composers), ("producer", producers)):
                names = list(dict.fromkeys(found.get(role, [])))
                if names:
                    destination[(disc, position)] = names
    return ContributorAudit(composers=composers, producers=producers)


def audit_composer_producer_metadata(songs, payload: Mapping[str, Any]) -> None:
    """Log coverage and discrepancies without modifying COMPOSER/PRODUCER tags."""
    audit = parse_contributor_audit(payload)
    apple_composer_count = sum(bool(song.composer_name.strip()) for song in songs)
    mb_composer_count = sum(
        bool(audit.composers.get((int(song.disc_number), int(song.track_number))))
        for song in songs
    )
    mb_producer_count = sum(
        bool(audit.producers.get((int(song.disc_number), int(song.track_number))))
        for song in songs
    )
    logging.info(
        "Composer/producer audit (read-only): Apple composerName on %d/%d tracks; "
        "MusicBrainz composer relationships on %d/%d; producer relationships on %d/%d",
        apple_composer_count,
        len(songs),
        mb_composer_count,
        len(songs),
        mb_producer_count,
        len(songs),
    )
    for song in songs:
        key = (int(song.disc_number), int(song.track_number))
        mb_composers = audit.composers.get(key, [])
        if (
            song.composer_name
            and mb_composers
            and _normalize_credit(song.composer_name)
            not in {_normalize_credit(name) for name in mb_composers}
        ):
            logging.warning(
                "Composer audit difference on disc %s track %s: Apple=%r; MusicBrainz=%r",
                song.disc_number,
                song.track_number,
                song.composer_name,
                mb_composers,
            )
    logging.info("Composer and producer tags were not modified.")


def _release_cache_path(release_id: str) -> Path:
    """Return the private per-install cache location for one release response."""
    return app_data_directory() / "MusicBrainzCache" / f"{release_id}.json"


def prune_musicbrainz_cache(*, now: float | None = None) -> int:
    """Remove expired release-cache entries and return the number removed."""
    cache_dir = app_data_directory() / "MusicBrainzCache"
    if not cache_dir.is_dir():
        return 0
    current_time = time.time() if now is None else now
    removed = 0
    try:
        entries = tuple(cache_dir.iterdir())
    except OSError as error:
        logging.warning("Could not inspect MusicBrainz cache: %s", error)
        return 0
    for entry in entries:
        if not entry.is_file() or entry.suffix.casefold() != ".json":
            continue
        try:
            if current_time - entry.stat().st_mtime > MUSICBRAINZ_CACHE_TTL_SECONDS:
                entry.unlink()
                removed += 1
        except OSError as error:
            logging.warning(
                "Could not clean MusicBrainz cache entry %s: %s", entry.name, error
            )
    return removed


def _load_cached_release(release_id: str) -> Mapping[str, Any] | None:
    """Load a fresh cached response only when its embedded release ID matches."""
    path = _release_cache_path(release_id)
    try:
        if time.time() - path.stat().st_mtime > MUSICBRAINZ_CACHE_TTL_SECONDS:
            path.unlink(missing_ok=True)
            return None
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, Mapping) or payload.get("id") != release_id:
        logging.warning("Ignoring invalid or mismatched MusicBrainz cache: %s", path)
        return None
    return payload


def _save_cached_release(release_id: str, payload: Mapping[str, Any]) -> None:
    """Atomically save a verified MusicBrainz response without risking partial JSON."""
    if payload.get("id") != release_id:
        raise ValueError("MusicBrainz response release ID does not match the request")
    path = _release_cache_path(release_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{release_id}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(payload, temporary, ensure_ascii=False)
            temporary.write("\n")
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _retry_after_seconds(error: urllib.error.HTTPError) -> float | None:
    """Return a valid Retry-After delay (seconds or HTTP date), if supplied."""
    value = error.headers.get("Retry-After") if error.headers else None
    if not value:
        return None
    try:
        return max(0.0, float(value.strip()))
    except (AttributeError, ValueError):
        try:
            retry_at = parsedate_to_datetime(value)
            return max(0.0, retry_at.timestamp() - time.time())
        except (TypeError, ValueError, OverflowError):
            return None


def _wait_for_musicbrainz_slot() -> None:
    """Serialize this process's requests and maintain a conservative request gap."""
    global _last_request_at
    _request_lock.acquire()
    elapsed = time.monotonic() - _last_request_at
    if _last_request_at and elapsed < _REQUEST_INTERVAL_SECONDS:
        time.sleep(_REQUEST_INTERVAL_SECONDS - elapsed)
    # Record the attempt, not only successful responses. Errors count too.
    _last_request_at = time.monotonic()


def download_release(release_id: str) -> Mapping[str, Any]:
    """Fetch one MusicBrainz release with pacing and resilient transient retries.

    Requests from this process are serialized and spaced by at least 1.1
    seconds. This cannot coordinate with other applications sharing the same
    public IP (for example Lidarr), so Retry-After is also respected.
    """
    if not release_id or not isinstance(release_id, str):
        raise ValueError("A MusicBrainz release ID is required")
    try:
        release_id = str(uuid.UUID(release_id))
    except ValueError as error:
        raise ValueError("Invalid MusicBrainz release ID") from error

    global _cache_maintenance_done
    if not _cache_maintenance_done:
        removed = prune_musicbrainz_cache()
        _cache_maintenance_done = True
        if removed:
            logging.info("Removed %d expired MusicBrainz cache entr(y/ies).", removed)

    cached = _load_cached_release(release_id)
    if cached is not None:
        logging.info("Using cached MusicBrainz release credits for %s.", release_id)
        return cached

    url = MUSICBRAINZ_API.format(release_id)
    request = urllib.request.Request(  # noqa: S310 - URL uses the fixed HTTPS API endpoint.
        url,
        headers={"User-Agent": MUSICBRAINZ_USER_AGENT, "Accept": "application/json"},
    )
    payload: Any = None
    last_error: Exception | None = None
    for attempt in range(3):
        _wait_for_musicbrainz_slot()
        try:
            with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310
                payload = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as error:
            last_error = error
            if error.code not in {429, 500, 502, 503, 504} or attempt == 2:
                break
            backoff = _RETRY_BACKOFF_SECONDS * (2**attempt)
            retry_after = _retry_after_seconds(error)
            delay = max(backoff, retry_after or 0.0)
            logging.warning(
                "MusicBrainz temporarily returned HTTP %s; retrying release lookup "
                "(attempt %d/3) after %.1f seconds%s.",
                error.code,
                attempt + 2,
                delay,
                " (Retry-After)" if retry_after is not None else "",
            )
            time.sleep(delay)
        except (urllib.error.URLError, TimeoutError) as error:
            last_error = error
            if attempt == 2:
                break
            delay = _RETRY_BACKOFF_SECONDS * (2**attempt)
            logging.warning(
                "MusicBrainz connection failed temporarily; retrying release lookup "
                "(attempt %d/3) after %.1f seconds: %s",
                attempt + 2,
                delay,
                error,
            )
            time.sleep(delay)
        except json.JSONDecodeError as error:
            last_error = error
            break
        finally:
            _request_lock.release()

    if last_error is not None and payload is None:
        logging.warning(
            "MusicBrainz release lookup failed for %s after retries: %s",
            release_id,
            last_error,
        )
        cached = _load_cached_release(release_id)
        if cached is not None:
            logging.warning(
                "Using previously verified MusicBrainz credits from the local cache for %s.",
                release_id,
            )
            return cached
        raise novatagMusicBrainzConnectionError(str(last_error)) from last_error

    if not isinstance(payload, Mapping) or payload.get("id") != release_id:
        raise novatagMusicBrainzConnectionError(
            "MusicBrainz returned an unexpected response or a different release ID"
        )
    try:
        _save_cached_release(release_id, payload)
    except OSError as error:
        logging.warning("Could not save MusicBrainz release cache: %s", error)
    return payload


def read_release_id(audio_path: str) -> str | None:
    """Read a MusicBrainz album/release ID from MP3, MP4, or FLAC tags.

    Supports Picard-style ID3 TXXX, MP4 freeform tags, and Vorbis comments.
    Unknown formats and files without the tag simply return None.
    """
    from mutagen import File as MutagenFile

    try:
        audio = MutagenFile(audio_path)
    except (OSError, ValueError):
        return None
    if audio is None or audio.tags is None:
        return None

    for key, value in audio.tags.items():
        key_text = str(key)
        normalized_key = key_text.casefold().replace("_", " ")
        candidate_values: list[Any] = []

        if key_text.startswith("TXXX:"):
            description = getattr(value, "desc", "")
            if str(description).casefold().replace("_", " ") == "musicbrainz album id":
                candidate_values = list(getattr(value, "text", []))
        elif normalized_key in {
            "----:com.apple.itunes:musicbrainz album id",
            "----:com.apple.itunes:musicbrainz_albumid",
            "musicbrainz album id",
            "musicbrainz albumid",
            "musicbrainz release id",
            "musicbrainz releaseid",
        }:
            candidate_values = (
                list(value) if isinstance(value, (list, tuple)) else [value]
            )

        for candidate in candidate_values:
            if isinstance(candidate, bytes):
                candidate = candidate.decode("utf-8", errors="replace")
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
    return None


def _normalize_credit(value: str) -> str:
    """Normalize only case and whitespace for conservative credit comparison."""
    return " ".join(value.casefold().split())


def _merge_artist_names_and_ids(
    existing_names: list[str], existing_ids: list[str],
    incoming_names: list[str], incoming_ids: list[str],
) -> tuple[list[str], list[str]]:
    """Union individual credits and keep IDs only when positional mapping is complete."""
    names: list[str] = []
    seen: set[str] = set()
    id_by_name: dict[str, str] = {}
    for source_names, source_ids in (
        (existing_names, existing_ids), (incoming_names, incoming_ids)
    ):
        if len(source_names) == len(source_ids):
            for name, artist_id in zip(source_names, source_ids, strict=True):
                if artist_id:
                    id_by_name.setdefault(_normalize_credit(name), artist_id)
        for name in source_names:
            value = str(name).strip()
            key = _normalize_credit(value)
            if key and key not in seen:
                names.append(value)
                seen.add(key)
    ids = [id_by_name.get(_normalize_credit(name), "") for name in names]
    return names, ids if ids and all(ids) else []


def enrich_songs_with_musicbrainz(songs, files) -> None:
    """Populate individual artist lists from the MusicBrainz release on files.

    The Apple/iTunes combined display credits (``Song.artist`` and
    ``Album.album_artist``) are deliberately left untouched. If files do not
    agree on one release ID, or MusicBrainz has no matching credits, existing
    metadata is retained rather than guessing.
    """
    release_ids = {
        release_id
        for file in files
        if (release_id := read_release_id(str(file))) is not None
    }
    if not release_ids:
        logging.info("No MusicBrainz release ID found; keeping existing artist values")
        return
    if len(release_ids) != 1:
        logging.warning(
            "Files contain multiple MusicBrainz release IDs; skipping artist enrichment"
        )
        return

    release_id = release_ids.pop()
    try:
        payload = download_release(release_id)
        credits = parse_release_credits(payload)
    except (novatagMusicBrainzConnectionError, ValueError) as error:
        logging.warning("MusicBrainz artist enrichment skipped: %s", error)
        return

    if credits.album_artists and songs:
        album = songs[0].album
        existing_names = list(album.album_artists)
        existing_ids = list(album.album_artist_ids)
        if len(existing_names) == 1 and _normalize_credit(
            existing_names[0]
        ) == _normalize_credit(album.album_artist):
            existing_names, existing_ids = [], []
        album.album_artists, album.album_artist_ids = _merge_artist_names_and_ids(
            existing_names,
            existing_ids,
            list(credits.album_artists),
            list(credits.album_artist_ids),
        )
        if _normalize_credit(songs[0].album.album_artist) != _normalize_credit(
            credits.album_artist_display
        ):
            logging.info(
                "Apple/MusicBrainz album artist credit differs: Apple=%r; MusicBrainz=%r",
                songs[0].album.album_artist,
                credits.album_artist_display,
            )

    enriched_tracks = 0
    for song in songs:
        artists = credits.track_artists.get(
            (int(song.disc_number), int(song.track_number))
        )
        if artists:
            mb_display = (credits.track_artist_display or {}).get(
                (int(song.disc_number), int(song.track_number)), ""
            )
            if mb_display and _normalize_credit(song.artist) != _normalize_credit(
                mb_display
            ):
                logging.info(
                    "Apple/MusicBrainz artist credit differs on disc %s track %s: Apple=%r; MusicBrainz=%r",
                    song.disc_number,
                    song.track_number,
                    song.artist,
                    mb_display,
                )
            mb_artist_ids = list(
                credits.track_artist_ids.get(
                    (int(song.disc_number), int(song.track_number)), []
                )
            )
            existing_names = list(song.artists)
            existing_ids = list(song.artist_ids)
            if len(existing_names) == 1 and _normalize_credit(
                existing_names[0]
            ) == _normalize_credit(song.artist):
                existing_names, existing_ids = [], []
            if len(artists) < len(existing_names):
                logging.warning(
                    "MusicBrainz returned fewer individual artists for disc %s "
                    "track %s (%d) than existing metadata (%d); merging both sources.",
                    song.disc_number,
                    song.track_number,
                    len(artists),
                    len(existing_names),
                )
            song.artists, song.artist_ids = _merge_artist_names_and_ids(
                existing_names,
                existing_ids,
                list(artists),
                mb_artist_ids
            )
            enriched_tracks += 1

    logging.info(
        "MusicBrainz artist-credit enrichment was available for %d of %d tracks "
        "(this is not a check for embedded MusicBrainz tags)",
        enriched_tracks,
        len(songs),
    )
