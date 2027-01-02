import logging
from collections.abc import Iterable
from collections.abc import Sequence
from pathlib import Path

from .action import TagAction
from .command_reporter import print_actions_preview
from .reporter import TagActionReporter
from novatag.action import all_actions_successful
from novatag.action import any_action_needs_confirmation
from novatag.command_result import CommandResult
from novatag.errors import novatagError
from novatag.errors import novatagStoreConnectionError
from novatag.file_handling import extract_disc_and_track_number
from novatag.metadata import Artwork
from novatag.metadata import find_song
from novatag.metadata import Song
from novatag.mime_type import MimeType
from novatag.report import print_report
from novatag.store.data_parser import extract_songs
from novatag.store.download import download_artwork
from novatag.store.download import download_metadata
from novatag.store.download import generate_lookup_url
from novatag.store.musicbrainz import enrich_songs_with_musicbrainz
from novatag.url_utils import is_url
from novatag.user_input import ask_user_for_confirmation


# Apple may cap an oversized request to the largest rendition available.
# Try high-resolution requests first, then fall back to progressively smaller
# square catalogue images. 600px is a last resort, not the normal target.
ARTWORK_SIZE_FALLBACKS = (10000, 4000, 3000, 2000, 1200, 600)


def execute(
    files: Iterable[Path],
    verbose_level: int,
    source: str,
    has_backup_flag: bool,
    has_embed_artwork_flag: bool,
    artwork_size: int,
) -> CommandResult:
    files = list(files)
    songs = to_songs(source)
    enrich_songs_with_musicbrainz(songs, files)
    artwork = to_artwork(songs, artwork_size) if has_embed_artwork_flag else None

    actions: list[TagAction] = [
        create_action(file, songs, has_backup_flag, artwork) for file in files
    ]

    if any_action_needs_confirmation(actions):
        print_actions_preview(actions)
        ask_user_for_confirmation()

    for action in actions:
        logging.info("Executing: %s", action)
        action.apply()

    print_report(actions, TagActionReporter, verbose=verbose_level > 0)
    return (
        CommandResult.SUCCESS if all_actions_successful(actions) else CommandResult.FAIL
    )


def to_songs(source: str) -> list[Song]:
    metadata_json = get_metadata_json(source)
    return extract_songs(metadata_json)


def to_artwork(songs: Sequence[Song], artwork_size: int) -> Artwork | None:
    """Download the largest available square Apple catalogue artwork."""
    if not songs:
        return None
    first_song = songs[0]

    if not first_song.artwork_url:
        logging.info("No Apple/iTunes catalogue artwork URL is available.")
        return None

    sizes = list(dict.fromkeys((artwork_size, *ARTWORK_SIZE_FALLBACKS)))
    errors = []
    for size in sizes:
        catalogue_url = upscale_artwork_url(first_song, size)
        logging.info(
            "Trying Apple/iTunes square catalogue artwork (%spx): %s",
            size,
            catalogue_url,
        )
        try:
            artwork_content, image_type = download_artwork(catalogue_url)
        except novatagStoreConnectionError as exc:
            errors.append(f"{size}px: {exc}")
            logging.warning(
                "Apple catalogue artwork request failed at %spx: %s", size, exc
            )
            continue

        logging.info(
            "Downloaded Apple/iTunes catalogue artwork using the %spx request.", size
        )
        return Artwork(content=artwork_content, mimetype=MimeType(image_type))

    raise novatagStoreConnectionError(
        "Unable to download Apple catalogue artwork at any supported size. "
        + "; ".join(errors)
    )


def upscale_artwork_url(song: Song, size: int) -> str:
    return song.artwork_url.replace("100x100", f"{size}x{size}")


def get_metadata_json(source: str) -> str:
    logging.info("Input source: %s", source)
    if Path(source).exists():
        logging.info("Use downloaded metadata file: %s", source)
        try:
            return Path(source).read_text()
        except Exception:
            raise novatagError(f"Error while reading metadata file: {Path(source)}")
    elif is_url(source):
        logging.info("Use URL to download metadata: %s", source)
        query_url = generate_lookup_url(source)
        logging.info("Query URL: %s", query_url)
        return download_metadata(query_url)
    raise novatagError(f"Invalid input source: {source}")


def create_action(
    file: Path, songs: Iterable[Song], should_backup: bool, artwork: Artwork | None
) -> TagAction:
    disc, track = extract_disc_and_track_number(file)

    return TagAction(
        file,
        song=find_song(songs, disc=disc, track=track),
        should_backup=should_backup,
        artwork=artwork,
    )
