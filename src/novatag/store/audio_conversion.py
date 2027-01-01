"""Verified FLAC-to-M4A conversion used after edition approval."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

from novatag.process import run_hidden, run_hidden_cancellable
import tempfile
from typing import Any, NoReturn

from mutagen.flac import FLAC
from mutagen.mp4 import MP4, MP4FreeForm

from novatag.store.dependencies import resolve_executable
from novatag.file_types.mp4.atom_inspection import read_item_list_data_atoms


def _raise_conversion_error(message: str) -> NoReturn:
    raise RuntimeError(message)


@dataclass(frozen=True)
class ConversionResult:
    source: Path
    output: Path
    duration_seconds: float
    sample_rate: int
    channels: int


def _vorbis_values(tags, field_name: str) -> list[str]:
    values: list[str] = []
    for key, raw_value in tags.items():
        if str(key).casefold() != field_name.casefold():
            continue
        items = list(raw_value) if isinstance(raw_value, (list, tuple)) else [raw_value]
        values.extend(text for item in items if (text := str(item).strip()))
    return list(dict.fromkeys(values))


def _preserve_original_release_tags(source: Path, output: Path) -> None:
    """Copy ORIGINALDATE/ORIGINALYEAR into MP4 freeform atoms before source deletion."""
    source_tags = FLAC(source).tags or {}
    original_values = {
        "ORIGINALDATE": _vorbis_values(source_tags, "ORIGINALDATE"),
        "ORIGINALYEAR": _vorbis_values(source_tags, "ORIGINALYEAR"),
    }
    original_values = {key: values for key, values in original_values.items() if values}
    if not original_values:
        return

    audio = MP4(output)
    tags = audio.tags
    if tags is None:
        audio.add_tags()
        tags = audio.tags
    if tags is None:
        raise RuntimeError(f"Could not create MP4 tags for {output.name}.")

    for tag_name in list(tags.keys()):
        if tag_name.casefold().startswith("----:com.apple.itunes:") and tag_name.rsplit(
            ":", 1
        )[-1].casefold() in {"originaldate", "originalyear"}:
            del tags[tag_name]
    for key, values in original_values.items():
        tags[f"----:com.apple.iTunes:{key}"] = [
            MP4FreeForm(value.encode("utf-8")) for value in values
        ]
    audio.save()

    saved_atoms = read_item_list_data_atoms(output)
    for key, expected in original_values.items():
        matching_atoms = [
            atom_values
            for tag_name, atom_groups in saved_atoms.items()
            if tag_name.casefold() == f"----:com.apple.itunes:{key}".casefold()
            for atom_values in atom_groups
        ]
        actual = [
            payload.decode("utf-8").rstrip(chr(0))
            for atom_values in matching_atoms
            for data_type, payload in atom_values
            if data_type in (0, 1)
        ]
        if len(matching_atoms) != 1 or actual != expected:
            raise RuntimeError(
                f"Could not preserve {key} in one MP4 atom while converting "
                f"{source.name}: expected {expected!r}, independently read back "
                f"{actual!r} in {len(matching_atoms)} atom(s)."
            )


def convert_flac_to_alac(
    files: tuple[Path, ...] | list[Path],
    *,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    cancel_event=None,
    conversion_quality: str = "alac",
) -> list[ConversionResult]:
    """Convert FLAC files to AAC 400 kbps or ALAC M4A with validated cover art.

    All executable and destination checks happen before the first conversion.
    Each temporary output is probed before it is atomically moved into place.
    Original FLAC files are deleted only after every requested conversion validates.
    """
    quality = str(conversion_quality).strip().casefold()
    if quality not in {"aac_400", "alac"}:
        raise ValueError("Conversion quality must be 'aac_400' or 'alac'.")
    expected_codec = "aac" if quality == "aac_400" else "alac"
    sources = [path for path in files if path.suffix.casefold() == ".flac"]
    if not sources:
        return []

    ffmpeg_path = ffmpeg if ffmpeg is not None else resolve_executable("ffmpeg")
    ffprobe_path = ffprobe if ffprobe is not None else resolve_executable("ffprobe")
    if not ffmpeg_path or not ffprobe_path:
        raise RuntimeError(
            "FLAC conversion requires FFmpeg and FFprobe. Install them with "
            "'novatag dependencies install ffmpeg' or make both available on PATH. "
            "No files were converted."
        )

    destinations = [source.with_suffix(".m4a") for source in sources]
    destination_keys = [str(destination).casefold() for destination in destinations]
    if len(set(destination_keys)) != len(destination_keys):
        raise FileExistsError(
            "Multiple FLAC sources map to the same M4A destination. No files were converted."
        )
    collisions = [destination for destination in destinations if destination.exists()]
    if collisions:
        names = ", ".join(path.name for path in collisions)
        raise FileExistsError(
            f"Cannot convert because an M4A destination already exists: {names}. "
            "No files were converted."
        )

    results: list[ConversionResult] = []
    for source, destination in zip(sources, destinations, strict=True):
        if cancel_event is not None and cancel_event.is_set():
            for result in results:
                result.output.unlink(missing_ok=True)
            raise InterruptedError(
                "FLAC conversion was cancelled; original FLAC files were retained."
            )
        # Inspect the source first so we can explicitly map attached cover art.
        # Executable paths are resolved explicitly; arguments are passed without a shell.
        try:
            source_probe = run_hidden(
                [
                    ffprobe_path,
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=index,codec_type,codec_name,sample_rate,channels:stream_disposition=attached_pic",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "json",
                    str(source),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            source_metadata: dict[str, Any] = json.loads(source_probe.stdout)
            source_streams = source_metadata.get("streams", [])
            audio_streams = [
                stream
                for stream in source_streams
                if stream.get("codec_type") == "audio"
            ]
            if not audio_streams:
                raise RuntimeError("No audio stream was found.")  # noqa: TRY301 - wrapped with track-specific context below.
            source_stream = audio_streams[0]
            source_duration = float(
                source_metadata.get("format", {}).get("duration", 0)
            )
            cover_streams = [
                stream
                for stream in source_streams
                if stream.get("codec_type") == "video"
                and int(stream.get("disposition", {}).get("attached_pic", 0)) == 1
            ]
        except Exception as error:
            for result in results:
                result.output.unlink(missing_ok=True)
            raise RuntimeError(
                f"Could not inspect FLAC track {source.name}: {error}"
            ) from error
        with tempfile.NamedTemporaryFile(
            prefix=f".{source.stem}.", suffix=".m4a", dir=source.parent, delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
        temporary_path.unlink(missing_ok=True)
        try:
            command = [
                ffmpeg_path,
                "-nostdin",
                "-v",
                "error",
                "-y",
                "-i",
                str(source),
                "-map",
                "0:a:0",
            ]
            if cover_streams:
                command.extend(["-map", f"0:{cover_streams[0]['index']}"])
            command.extend(["-map_metadata", "0"])
            if quality == "aac_400":
                command.extend(["-c:a", "aac", "-b:a", "400k"])
            else:
                command.extend(["-c:a", "alac"])
            if cover_streams:
                # FLAC cover art is already an image stream; copy it without re-encoding.
                command.extend(["-c:v", "copy", "-disposition:v:0", "attached_pic"])
            command.extend(["-movflags", "+faststart", str(temporary_path)])
            if cancel_event is None:
                run_hidden(
                    command,
                    check=True,
                    capture_output=True,
                    text=True,
                )
            else:
                run_hidden_cancellable(
                    command,
                    cancel_event=cancel_event,
                    check=True,
                    capture_output=True,
                    text=True,
                )
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError(  # noqa: TRY301 - propagate cancellation after cleanup.
                    "FLAC conversion was cancelled; original FLAC files were retained."
                )
            # FFmpeg's MP4 muxer drops these custom Vorbis comments, so preserve
            # and validate them explicitly before the FLAC source can be deleted.
            _preserve_original_release_tags(source, temporary_path)
            # FFprobe is resolved from the managed dependency folder or PATH.
            probe = run_hidden(
                [
                    ffprobe_path,
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=index,codec_type,codec_name,sample_rate,channels:stream_disposition=attached_pic",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "json",
                    str(temporary_path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            metadata: dict[str, Any] = json.loads(probe.stdout)
            streams = metadata.get("streams", [])
            output_audio = [
                stream for stream in streams if stream.get("codec_type") == "audio"
            ]
            if not output_audio or output_audio[0].get("codec_name") != expected_codec:
                _raise_conversion_error(
                    f"Converted file did not validate as {expected_codec.upper()}: {source.name}"
                )
            stream = output_audio[0]
            duration = float(metadata.get("format", {}).get("duration", 0))
            sample_rate = int(stream.get("sample_rate", 0))
            channels = int(stream.get("channels", 0))
            if duration <= 0 or sample_rate <= 0 or channels <= 0:
                _raise_conversion_error(
                    f"Converted file has incomplete audio properties: {source.name}"
                )
            if cover_streams and not any(
                item.get("codec_type") == "video"
                and int(item.get("disposition", {}).get("attached_pic", 0)) == 1
                for item in streams
            ):
                _raise_conversion_error(
                    f"Embedded cover art was not preserved: {source.name}"
                )
            if (
                int(source_stream.get("sample_rate", 0)) != sample_rate
                or int(source_stream.get("channels", 0)) != channels
                or abs(source_duration - duration) > 0.05
            ):
                _raise_conversion_error(
                    f"Audio properties changed during conversion: {source.name}"
                )
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError(  # noqa: TRY301 - propagate cancellation after cleanup.
                    "FLAC conversion was cancelled; original FLAC files were retained."
                )
            temporary_path.replace(destination)
            results.append(
                ConversionResult(source, destination, duration, sample_rate, channels)
            )
        except Exception as error:
            temporary_path.unlink(missing_ok=True)
            for result in results:
                result.output.unlink(missing_ok=True)
            if isinstance(error, InterruptedError):
                raise
            raise RuntimeError(
                f"FLAC track {source.name} failed conversion or validation: {error}"
            ) from error

    # Album-wide safety gate: do not remove any source until every output has
    # passed validation and has been moved into its final destination.
    if cancel_event is not None and cancel_event.is_set():
        for result in results:
            result.output.unlink(missing_ok=True)
        raise InterruptedError(
            "FLAC conversion was cancelled; original FLAC files were retained."
        )
    for source in sources:
        source.unlink()

    return results
