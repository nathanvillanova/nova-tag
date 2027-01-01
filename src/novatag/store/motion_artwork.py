"""Retrieve and validate Apple Music animated album artwork sidecars.

Apple's motion-artwork endpoint is undocumented and experimental. Failures are
therefore deliberately isolated from normal album finalization.
"""

from __future__ import annotations

import base64
import json
from itertools import pairwise
import logging
import math
import re
from collections.abc import Callable, Mapping
from pathlib import Path
import subprocess

from novatag.process import run_hidden
import tempfile
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from novatag.store.dependencies import resolve_executable
from novatag.store.apple_music_cache import load_cached_bytes, save_cached_bytes

_APPLE_ORIGIN = "https://music.apple.com"
_TOKEN_PAGE = f"{_APPLE_ORIGIN}/us/album/1693323844"
_CATALOG_URL = "https://amp-api.music.apple.com/v1/catalog"
_SCRIPT_PATTERN = re.compile(r"""src=["'](?P<path>/assets/index[^"']+\.js)["']""")
_TOKEN_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
_HLS_ATTRIBUTE_PATTERN = re.compile(r'([A-Z0-9-]+)=(?:"([^"]*)"|([^,]*))(?:,|$)')
_MAX_RESPONSE_BYTES = 8 * 1024 * 1024
_SUPPORTED_SIDECAR_SUFFIXES = {".gif", ".webp", ".apng"}


def _request_bytes(url: str, *, headers: dict[str, str] | None = None) -> bytes:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Apple motion-artwork requests must use HTTPS.")
    request = Request(  # noqa: S310 - URL scheme validated above.
        url,
        headers={
            "User-Agent": "novatag-Nova-Tagger/1.0 (Apple Music artwork lookup)",
            **(headers or {}),
        },
    )
    # URLs are obtained from Apple's own page/API and are restricted to HTTPS.
    for attempt in range(3):
        try:
            with urlopen(request, timeout=25) as response:  # noqa: S310
                payload = response.read(_MAX_RESPONSE_BYTES + 1)
            break
        except HTTPError as error:
            if attempt == 2 or (error.code != 429 and not 500 <= error.code < 600):
                raise
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
        time.sleep(0.5 * (2**attempt))
    if len(payload) > _MAX_RESPONSE_BYTES:
        raise ValueError(
            "Apple returned an unexpectedly large motion-artwork response."
        )
    return payload


def _apple_web_token() -> str:
    page = _request_bytes(_TOKEN_PAGE).decode("utf-8", errors="replace")
    match = _SCRIPT_PATTERN.search(page)
    if match is None:
        raise RuntimeError("Could not locate Apple's Music web-player script.")
    script_url = urljoin(_APPLE_ORIGIN, match.group("path"))
    script = _request_bytes(script_url).decode("utf-8", errors="replace")
    for token_match in _TOKEN_PATTERN.finditer(script):
        token = token_match.group(0)
        try:
            encoded_payload = token.split(".")[1]
            padding = "=" * (-len(encoded_payload) % 4)
            payload: Any = json.loads(
                base64.urlsafe_b64decode(encoded_payload + padding)
            )
        except (IndexError, ValueError, json.JSONDecodeError):
            continue
        if isinstance(payload, Mapping) and payload.get("iss") == "AMPWebPlay":
            return token
    raise RuntimeError("Could not extract Apple's temporary Music web-player token.")


def _motion_hls_url(album_id: int, storefront: str) -> str | None:
    token = _apple_web_token()
    endpoint = (
        f"{_CATALOG_URL}/{storefront.lower()}/albums/{album_id}?extend=editorialVideo"
    )
    response = _request_bytes(
        endpoint,
        headers={
            "Authorization": f"Bearer {token}",
            "Origin": _APPLE_ORIGIN,
            "Accept": "application/json",
        },
    )
    try:
        payload: Any = json.loads(response)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            "Apple returned invalid motion-artwork catalogue data."
        ) from error
    if not isinstance(payload, Mapping):
        raise TypeError("Apple returned an invalid motion-artwork response.")
    data = payload.get("data")
    if not isinstance(data, list):
        raise TypeError("Apple's response did not contain album data.")
    if not data:
        return None
    album = data[0]
    if not isinstance(album, Mapping) or str(album.get("id")) != str(album_id):
        raise RuntimeError(
            "Apple returned a different album than the selected edition."
        )
    attributes = album.get("attributes")
    if not isinstance(attributes, Mapping):
        raise TypeError("Apple's album response did not contain attributes.")
    editorial = attributes.get("editorialVideo")
    if editorial is None:
        return None
    if not isinstance(editorial, Mapping):
        raise TypeError("Apple returned invalid editorial-video metadata.")
    for key in ("motionDetailSquare", "motionSquareVideo1x1"):
        rendition = editorial.get(key)
        if isinstance(rendition, Mapping):
            url = rendition.get("video")
            if isinstance(url, str) and url:
                parsed = urlsplit(url)
                if parsed.scheme == "https" and parsed.hostname:
                    return url
    return None


def _select_highest_quality_hls_variant(hls_url: str) -> str:
    """Choose Apple's highest-resolution H.264 rendition before downloading."""
    response = _request_bytes(hls_url).decode("utf-8", errors="replace")
    lines = [line.strip() for line in response.splitlines()]
    variants: list[tuple[int, int, str, str]] = []
    for index, line in enumerate(lines):
        if not line.startswith("#EXT-X-STREAM-INF:"):
            continue
        attributes = {
            match.group(1): match.group(2) or match.group(3)
            for match in _HLS_ATTRIBUTE_PATTERN.finditer(line.partition(":")[2])
        }
        playlist = next(
            (
                candidate
                for candidate in lines[index + 1 :]
                if candidate and not candidate.startswith("#")
            ),
            None,
        )
        if playlist is None:
            continue
        resolution = attributes.get("RESOLUTION", "")
        width_text = resolution.partition("x")[0]
        width = int(width_text) if width_text.isdigit() else 0
        bandwidth_text = attributes.get("AVERAGE-BANDWIDTH") or attributes.get(
            "BANDWIDTH", "0"
        )
        bandwidth = int(bandwidth_text) if bandwidth_text.isdigit() else 0
        codecs = attributes.get("CODECS", "").casefold()
        variants.append((width, bandwidth, codecs, urljoin(hls_url, playlist)))

    if not variants:
        return hls_url
    h264_variants = [variant for variant in variants if "avc1" in variant[2]]
    candidates = h264_variants or variants
    return max(candidates, key=lambda variant: (variant[0], variant[1]))[3]


def _run_ffmpeg(command: list[str]) -> None:
    run_hidden(
        command,
        check=True,
        capture_output=True,
        text=True,
        timeout=600,
    )


_MAX_WEBP_BYTES = 20_000_000
_MIN_WEBP_SHORT_EDGE = 640
_WEBP_TARGET_BYTES = 19_000_000
_WEBP_AGGRESSIVE_FALLBACK_BYTES = 25_000_000
_WEBP_INITIAL_MAX_EDGE = 1024
_WEBP_AGGRESSIVE_FALLBACK_EDGE = 720
_WEBP_FALLBACK_FPS = 24
_WEBP_RESOLUTION_STEPS = (1024, 900, 800, 720, 640)
_WEBP_QUALITY = 80
_WEBP_MIN_QUALITY = 75
_WEBP_COMPRESSION_EFFORT = 2
_WEBP_SCALE_FLAGS = "bilinear"
_WEBP_MAX_ATTEMPTS = 6


def _probe_video(ffprobe: str, path: Path) -> dict[str, Any]:
    result = run_hidden(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_frames",
            "-show_entries",
            "stream=codec_name,width,height,duration,pix_fmt:format=duration:"
            "frame=media_type,best_effort_timestamp_time,pkt_duration_time",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    payload: Any = json.loads(result.stdout)
    streams = payload.get("streams", []) if isinstance(payload, Mapping) else []
    frames = payload.get("frames", []) if isinstance(payload, Mapping) else []
    if not streams or not isinstance(streams[0], Mapping):
        raise TypeError("FFprobe could not find a video stream.")
    stream = dict(streams[0])
    if not isinstance(frames, list):
        raise TypeError("FFprobe returned invalid video frame metadata.")
    stream["frames"] = frames
    format_data = payload.get("format", {})
    duration_value = stream.get("duration")
    if duration_value in (None, "N/A") and isinstance(format_data, Mapping):
        duration_value = format_data.get("duration")
    if not isinstance(duration_value, (str, int, float)):
        raise TypeError("Could not determine animated-cover duration.")
    try:
        duration = float(str(duration_value))
    except ValueError as error:
        raise RuntimeError("Could not determine animated-cover duration.") from error
    if duration <= 0:
        raise RuntimeError("Animated-cover duration must be positive.")
    stream["duration_seconds"] = duration
    return stream


def _frame_timestamps(frames: list[Any]) -> list[float]:
    timestamps = []
    for frame in frames:
        if not isinstance(frame, Mapping):
            raise TypeError("FFprobe returned invalid animation frame metadata.")
        try:
            timestamps.append(float(str(frame["best_effort_timestamp_time"])))
        except (KeyError, ValueError) as error:
            raise RuntimeError("Could not validate animation frame timing.") from error
    return timestamps


def _median_frame_rate(timestamps: list[float]) -> float | None:
    intervals = sorted(
        later - earlier for earlier, later in pairwise(timestamps) if later > earlier
    )
    if not intervals:
        return None
    middle = len(intervals) // 2
    median_interval = (
        intervals[middle]
        if len(intervals) % 2
        else (intervals[middle - 1] + intervals[middle]) / 2
    )
    return 1 / median_interval if median_interval > 0 else None


def _has_alpha(pixel_format: Any) -> bool:
    value = str(pixel_format or "").casefold()
    return value.startswith(
        ("yuva", "gbrap", "rgba", "bgra", "argb", "abgr", "ya", "ayuv")
    )


def _webp_animation_info(path: Path) -> dict[str, Any]:
    """Inspect WebP canvas, alpha, loop count, and every animation frame."""
    data = path.read_bytes()
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise RuntimeError("Animated WebP has an invalid RIFF/WEBP container.")
    if int.from_bytes(data[4:8], "little") + 8 != len(data):
        raise RuntimeError("Animated WebP RIFF size does not match the file size.")
    offset = 12
    canvas: tuple[int, int] | None = None
    has_alpha = False
    animation_flag = False
    loop_count: int | None = None
    frame_durations: list[float] = []
    while offset + 8 <= len(data):
        chunk_type = data[offset : offset + 4]
        chunk_size = int.from_bytes(data[offset + 4 : offset + 8], "little")
        chunk_start = offset + 8
        chunk_end = chunk_start + chunk_size
        if chunk_end > len(data):
            raise RuntimeError("Animated WebP contains a truncated RIFF chunk.")
        if chunk_type == b"VP8X":
            if chunk_size < 10:
                raise RuntimeError("Animated WebP has an invalid VP8X header.")
            flags = data[chunk_start]
            animation_flag = bool(flags & 0x02)
            has_alpha = bool(flags & 0x10)
            width = 1 + int.from_bytes(
                data[chunk_start + 4 : chunk_start + 7], "little"
            )
            height = 1 + int.from_bytes(
                data[chunk_start + 7 : chunk_start + 10], "little"
            )
            canvas = (width, height)
        elif chunk_type == b"ANIM":
            if chunk_size < 6:
                raise RuntimeError("Animated WebP has an invalid ANIM chunk.")
            loop_count = int.from_bytes(
                data[chunk_start + 4 : chunk_start + 6], "little"
            )
        elif chunk_type == b"ANMF":
            if chunk_size < 24:
                raise RuntimeError("Animated WebP has an invalid ANMF frame chunk.")
            frame_x = 2 * int.from_bytes(data[chunk_start : chunk_start + 3], "little")
            frame_y = 2 * int.from_bytes(
                data[chunk_start + 3 : chunk_start + 6], "little"
            )
            frame_width = 1 + int.from_bytes(
                data[chunk_start + 6 : chunk_start + 9], "little"
            )
            frame_height = 1 + int.from_bytes(
                data[chunk_start + 9 : chunk_start + 12], "little"
            )
            if canvas is not None and (
                frame_x + frame_width > canvas[0] or frame_y + frame_height > canvas[1]
            ):
                raise RuntimeError("Animated WebP frame exceeds its canvas dimensions.")
            duration_ms = int.from_bytes(
                data[chunk_start + 12 : chunk_start + 15], "little"
            )
            inner_offset = chunk_start + 16
            has_image_data = False
            while inner_offset + 8 <= chunk_end:
                inner_type = data[inner_offset : inner_offset + 4]
                inner_size = int.from_bytes(
                    data[inner_offset + 4 : inner_offset + 8], "little"
                )
                inner_start = inner_offset + 8
                inner_end = inner_start + inner_size
                if inner_end > chunk_end:
                    raise RuntimeError(
                        "Animated WebP frame contains a truncated image chunk."
                    )
                if inner_type in (b"VP8 ", b"VP8L") and inner_size > 0:
                    has_image_data = True
                inner_offset = inner_end + (inner_size % 2)
            if inner_offset != chunk_end:
                raise RuntimeError("Animated WebP frame has malformed image chunks.")
            if not has_image_data:
                raise RuntimeError(
                    "Animated WebP frame is missing its encoded image data."
                )
            frame_durations.append(duration_ms / 1000)
        offset = chunk_end + (chunk_size % 2)
    if offset != len(data):
        raise RuntimeError("Animated WebP contains trailing or incomplete RIFF data.")
    if canvas is None or canvas[0] < 1 or canvas[1] < 1:
        raise RuntimeError("Animated WebP is missing its canvas dimensions.")
    if not animation_flag:
        raise RuntimeError("WebP canvas is not marked as animated.")
    if loop_count is None:
        raise RuntimeError("Animated WebP is missing its animation loop metadata.")
    if loop_count != 0:
        raise RuntimeError("Animated WebP must loop indefinitely.")
    if len(frame_durations) < 2:
        raise RuntimeError("Animated cover must contain at least two frames.")
    return {
        "width": canvas[0],
        "height": canvas[1],
        "has_alpha": has_alpha,
        "loop_count": loop_count,
        "frame_durations": frame_durations,
    }


def _validate_webp_infinite_loop(path: Path) -> None:
    """Validate the WebP animation loop and frame chunks."""
    _webp_animation_info(path)


def _validate_animation(
    path: Path,
    *,
    expected_frames: int | None = None,
    expected_duration: float | None = None,
    expected_dimensions: tuple[int, int] | None = None,
    expected_frame_durations: list[float] | None = None,
    expected_fps: float | None = None,
    expected_alpha: bool | None = None,
    max_bytes: int = _MAX_WEBP_BYTES,
) -> dict[str, Any]:
    if not path.is_file():
        raise RuntimeError("The animated-cover encoder produced no output file.")
    size = path.stat().st_size
    if size < 128:
        raise RuntimeError("The animated cover is unexpectedly small or empty.")
    if size >= max_bytes:
        raise RuntimeError(
            f"Animated WebP is {size / 1_000_000:.2f} MB; "
            f"the maximum is {max_bytes / 1_000_000:.0f} MB."
        )
    info = _webp_animation_info(path)
    frame_durations = info["frame_durations"]
    frames = len(frame_durations)
    if expected_frames is not None and frames != expected_frames:
        raise RuntimeError(
            f"Animation frame count changed from {expected_frames} to {frames}."
        )
    if (
        expected_dimensions is not None
        and (info["width"], info["height"]) != expected_dimensions
    ):
        raise RuntimeError(
            f"Animated cover dimensions changed: expected {expected_dimensions[0]}x"
            f"{expected_dimensions[1]}, got {info['width']}x{info['height']}."
        )
    if (
        expected_duration is not None
        and abs(sum(frame_durations) - expected_duration) > 0.10
    ):
        raise RuntimeError(
            "Animation duration changed during conversion "
            f"({expected_duration:.3f}s to {sum(frame_durations):.3f}s)."
        )
    if expected_frame_durations is not None and (
        len(frame_durations) != len(expected_frame_durations)
        or any(
            abs(actual - expected) > 0.02
            for actual, expected in zip(
                frame_durations, expected_frame_durations, strict=True
            )
        )
    ):
        raise RuntimeError("Animation frame timing changed during conversion.")
    if expected_fps is not None:
        expected_fps_frames = (
            round(expected_duration * expected_fps) if expected_duration else None
        )
        if expected_fps_frames is not None and abs(frames - expected_fps_frames) > 1:
            raise RuntimeError(
                f"Animation frame count at {expected_fps:g} FPS is unexpected "
                f"({frames}; expected approximately {expected_fps_frames})."
            )
        expected_interval = 1 / expected_fps
        if any(
            abs(duration - expected_interval) > 0.005
            for duration in frame_durations[:-1]
        ):
            raise RuntimeError(
                f"Animation frame timing does not match the requested {expected_fps:g} FPS."
            )
        if frame_durations[-1] <= 0 or frame_durations[-1] > expected_interval + 0.05:
            raise RuntimeError("The final reduced-frame-rate interval is invalid.")
    if expected_alpha and not info["has_alpha"]:
        raise RuntimeError("Animated WebP lost source transparency.")
    return info


def _webp_dimensions(
    source_width: int, source_height: int, max_long_edge: int
) -> tuple[int, int]:
    short_edge = min(source_width, source_height)
    long_edge = max(source_width, source_height)
    minimum_short_edge = min(_MIN_WEBP_SHORT_EDGE, short_edge)
    minimum_long_edge = math.ceil(minimum_short_edge * long_edge / short_edge)
    target_long_edge = max(minimum_long_edge, min(long_edge, max_long_edge))
    scale = target_long_edge / long_edge
    # Match FFmpeg's scale-filter nearest-integer rounding. Flooring and then
    # forcing even dimensions can make the expected canvas differ from FFmpeg's
    # actual output, causing otherwise valid portrait/landscape encodes to fail.
    width = max(1, math.floor(source_width * scale + 0.5))
    height = max(1, math.floor(source_height * scale + 0.5))
    return width, height


def _conversion_attempts(
    source_width: int, source_height: int
) -> list[tuple[int, int, int, int]]:
    """Return the bounded fallback ladder used by planning and diagnostics."""
    attempts: list[tuple[int, int, int, int]] = []
    for max_edge in _WEBP_RESOLUTION_STEPS:
        width, height = _webp_dimensions(source_width, source_height, max_edge)
        attempt = (_WEBP_QUALITY, _WEBP_COMPRESSION_EFFORT, width, height)
        if attempt not in attempts:
            attempts.append(attempt)
    width, height = _webp_dimensions(source_width, source_height, 640)
    minimum_quality_attempt = (
        _WEBP_MIN_QUALITY,
        _WEBP_COMPRESSION_EFFORT,
        width,
        height,
    )
    if minimum_quality_attempt not in attempts:
        attempts.append(minimum_quality_attempt)
    return attempts


def _convert_to_webp(
    ffmpeg: str,
    ffprobe: str,
    source: Path,
    target: Path,
    *,
    progress_fn: Callable[[str], None] | None = None,
) -> None:
    """Create a validated animated WebP below the hard size limit.

    Resolution is adjusted before quality. A size-based estimate skips
    unnecessary intermediate encodes, then a bounded upward adjustment can
    recover resolution when a smaller encode lands well below the target.
    """
    probe_started = time.perf_counter()
    source_probe = _probe_video(ffprobe, source)
    probe_elapsed = time.perf_counter() - probe_started
    logging.getLogger(__name__).info(
        "Probed animated artwork source in %.1f seconds.", probe_elapsed
    )
    source_width, source_height = source_probe.get("width"), source_probe.get("height")
    if (
        not isinstance(source_width, int)
        or not isinstance(source_height, int)
        or source_width <= 0
        or source_height <= 0
    ):
        raise TypeError("The original motion video has invalid dimensions.")
    source_frames = len(source_probe["frames"])
    if source_frames < 2:
        raise RuntimeError("Original motion video must contain at least two frames.")
    source_duration = source_probe["duration_seconds"]
    source_timestamps = _frame_timestamps(source_probe["frames"])
    source_offsets = [
        timestamp - source_timestamps[0] for timestamp in source_timestamps
    ]
    source_frame_durations = [
        source_offsets[index + 1] - timestamp
        for index, timestamp in enumerate(source_offsets[:-1])
    ]
    source_frame_durations.append(source_duration - source_offsets[-1])
    source_fps = _median_frame_rate(source_timestamps)
    source_has_alpha = _has_alpha(source_probe.get("pix_fmt"))
    logging.getLogger(__name__).info(
        "Animated artwork source: %s frames, %.2f seconds, approximately %s FPS.",
        source_frames,
        source_duration,
        f"{source_fps:.2f}" if source_fps is not None else "unknown",
    )

    source_long_edge = max(source_width, source_height)
    maximum_edge = min(source_long_edge, _WEBP_INITIAL_MAX_EDGE)
    current_edge = maximum_edge
    current_fps: int | None = None
    quality = _WEBP_QUALITY
    previous_edge: int | None = None
    upper_oversized_edge: int | None = None
    best_candidate: Path | None = None
    best_size: int | None = None
    last_error: Exception | None = None

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".webp-attempt-", dir=target.parent
    ) as temp_dir:
        temp_root = Path(temp_dir)
        for index in range(1, _WEBP_MAX_ATTEMPTS + 1):
            width, height = _webp_dimensions(source_width, source_height, current_edge)
            at_min_resolution = min(width, height) <= min(
                _MIN_WEBP_SHORT_EDGE, source_width, source_height
            )
            # Once the actual short edge reaches 640 px (which can happen
            # immediately for landscape sources), only quality 75 remains.
            if at_min_resolution and previous_edge == current_edge:
                quality = _WEBP_MIN_QUALITY

            candidate = temp_root / f"candidate-{index}.webp"
            attempt_started = time.perf_counter()
            attempt_message = (
                f"Optimising animated cover (attempt {index}/{_WEBP_MAX_ATTEMPTS}; "
                f"quality {quality}; effort {_WEBP_COMPRESSION_EFFORT}; "
                f"{width}x{height}; "
                f"{current_fps or (round(source_fps) if source_fps else 'source')} FPS)…"
            )
            if progress_fn is not None:
                progress_fn(attempt_message)
            logging.getLogger(__name__).info(attempt_message)

            command = [
                ffmpeg,
                "-nostdin",
                "-v",
                "error",
                "-y",
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-an",
                "-vf",
                ",".join(
                    ([f"fps={current_fps}"] if current_fps is not None else [])
                    + [
                        f"scale={width}:{height}:"
                        f"force_original_aspect_ratio=decrease:"
                        f"flags={_WEBP_SCALE_FLAGS}"
                    ]
                ),
                "-fps_mode",
                "passthrough",
                "-loop",
                "0",
                "-c:v",
                "libwebp_anim",
                "-lossless",
                "0",
                "-quality",
                str(quality),
                "-compression_level",
                str(_WEBP_COMPRESSION_EFFORT),
                str(candidate),
            ]
            try:
                _run_ffmpeg(command)
                output_size = candidate.stat().st_size
                # Validate animation integrity even for an oversized encode so
                # size estimation is based only on a structurally valid result.
                _validate_animation(
                    candidate,
                    expected_frames=(source_frames if current_fps is None else None),
                    expected_duration=source_duration,
                    expected_dimensions=(width, height),
                    expected_frame_durations=(
                        source_frame_durations if current_fps is None else None
                    ),
                    expected_fps=current_fps,
                    expected_alpha=source_has_alpha,
                    max_bytes=(
                        _MAX_WEBP_BYTES
                        if output_size < _MAX_WEBP_BYTES
                        else output_size + 1
                    ),
                )
            except (
                RuntimeError,
                TypeError,
                ValueError,
                subprocess.CalledProcessError,
                subprocess.TimeoutExpired,
                OSError,
            ) as error:
                last_error = error
                output_size = candidate.stat().st_size if candidate.is_file() else 0
                candidate.unlink(missing_ok=True)
                result_message = (
                    f"Animated cover attempt {index} failed at {width}x{height} "
                    f"(quality {quality}; FPS {current_fps or 'source'}; "
                    f"output {output_size / 1_000_000:.2f} MB; "
                    f"elapsed {time.perf_counter() - attempt_started:.1f}s): "
                    f"{error}"
                )
                logging.getLogger(__name__).warning(result_message)
                if progress_fn is not None:
                    progress_fn(result_message)
                if not at_min_resolution:
                    previous_edge = current_edge
                    lower_steps = [
                        edge for edge in _WEBP_RESOLUTION_STEPS if edge < current_edge
                    ]
                    current_edge = max(lower_steps, default=_MIN_WEBP_SHORT_EDGE)
                    continue
                if quality > _WEBP_MIN_QUALITY:
                    previous_edge = current_edge
                    quality = _WEBP_MIN_QUALITY
                    continue
                break

            result_message = (
                f"Animated cover attempt {index} produced "
                f"{output_size / 1_000_000:.2f} MB at {width}x{height} "
                f"(quality {quality}; FPS {current_fps or 'source'}; "
                f"effort {_WEBP_COMPRESSION_EFFORT}; "
                f"elapsed {time.perf_counter() - attempt_started:.1f}s)."
            )
            logging.getLogger(__name__).info(result_message)
            if progress_fn is not None:
                progress_fn(result_message)

            if output_size < _MAX_WEBP_BYTES:
                best_candidate = candidate
                best_size = output_size
                if output_size >= _WEBP_TARGET_BYTES * 0.97:
                    break
                if quality == _WEBP_MIN_QUALITY:
                    break

                estimated_edge = int(
                    round(
                        current_edge
                        * math.sqrt(_WEBP_TARGET_BYTES / max(output_size, 1))
                        / 10
                    )
                    * 10
                )
                upper_bound = (
                    upper_oversized_edge - 10
                    if upper_oversized_edge is not None
                    else maximum_edge
                )
                next_edge = min(estimated_edge, upper_bound, maximum_edge)
                if next_edge <= current_edge + 10:
                    break
                reason = (
                    f"output is below the {_WEBP_TARGET_BYTES / 1_000_000:.0f} MB "
                    "target; testing a larger resolution to use more of the size budget"
                )
                current_edge = next_edge
                previous_edge = None
            else:
                upper_oversized_edge = min(
                    current_edge,
                    upper_oversized_edge or current_edge,
                )
                if index == 1 and output_size > _WEBP_AGGRESSIVE_FALLBACK_BYTES:
                    fallback_edge = min(maximum_edge, _WEBP_AGGRESSIVE_FALLBACK_EDGE)
                    fallback_dimensions = _webp_dimensions(
                        source_width, source_height, fallback_edge
                    )
                    current_edge = fallback_edge
                    if source_fps is not None and source_fps > 24.5:
                        current_fps = _WEBP_FALLBACK_FPS
                        previous_edge = maximum_edge
                    elif fallback_dimensions == (width, height):
                        # Some wide/tall sources already sit at the 640 px
                        # short-edge floor; don't repeat an identical encode.
                        quality = _WEBP_MIN_QUALITY
                        previous_edge = current_edge
                    else:
                        previous_edge = maximum_edge
                    if fallback_dimensions == (width, height):
                        reason = (
                            f"first encode is over "
                            f"{_WEBP_AGGRESSIVE_FALLBACK_BYTES / 1_000_000:.0f} MB; "
                            "source is already at the 640 px short-edge floor"
                            + (
                                f"; reducing frame rate to {_WEBP_FALLBACK_FPS} FPS"
                                if current_fps is not None
                                else "; trying quality 75"
                            )
                        )
                    else:
                        reason = (
                            f"first encode is over "
                            f"{_WEBP_AGGRESSIVE_FALLBACK_BYTES / 1_000_000:.0f} MB; "
                            f"jumping directly to a {current_edge}px long edge"
                            + (
                                f" and {_WEBP_FALLBACK_FPS} FPS"
                                if current_fps is not None
                                else ""
                            )
                        )
                elif at_min_resolution:
                    if quality > _WEBP_MIN_QUALITY:
                        previous_edge = current_edge
                        quality = _WEBP_MIN_QUALITY
                        reason = "640 px still exceeds the limit; trying the minimum quality of 75"
                    else:
                        break
                else:
                    estimated_edge = (
                        current_edge
                        * math.sqrt(_WEBP_TARGET_BYTES / output_size)
                        * 0.98
                    )
                    lower_steps = [
                        edge
                        for edge in _WEBP_RESOLUTION_STEPS
                        if edge < current_edge and edge <= estimated_edge
                    ]
                    next_edge = max(lower_steps, default=_MIN_WEBP_SHORT_EDGE)
                    reason = (
                        f"output exceeds the strict 20 MB limit; jumping down to "
                        f"{next_edge}px rather than spending time on small quality changes"
                    )
                    previous_edge = current_edge
                    current_edge = next_edge

            decision_message = f"Next conversion: {reason}."
            logging.getLogger(__name__).info(decision_message)
            if progress_fn is not None:
                progress_fn(decision_message)

        if best_candidate is not None:
            best_candidate.replace(target)
            logging.getLogger(__name__).info(
                "Saved animated WebP at %.2f MB (strict maximum: below 20 MB).",
                (best_size or 0) / 1_000_000,
            )
            return

    raise RuntimeError(
        "Could not create a valid animated WebP below the strict 20 MB limit "
        "without reducing the short edge below 640 px or quality below 75. "
        f"Last attempt: {last_error}"
    ) from last_error


def _source_video_path(album_folder: Path) -> Path:
    """Return the visible original motion-video file stored with the album."""
    return album_folder / "cover-animated-original.mp4"


def _legacy_source_video_cache_path(album_id: int, storefront: str) -> Path:
    """Locate a master retained by an older release so it can be moved into the album."""
    from novatag.store.dependencies import app_data_directory

    return (
        app_data_directory()
        / "MotionArtworkCache"
        / f"apple-motion-{storefront.lower()}-{album_id}.mp4"
    )


def _validate_source_video(ffprobe: str, ffmpeg: str, path: Path) -> None:
    """Probe and fully decode the retained MP4 before treating it as the original."""
    result = run_hidden(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=format_name:stream=codec_type,width,height",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    payload: Any = json.loads(result.stdout)
    streams = payload.get("streams", []) if isinstance(payload, Mapping) else []
    formats = payload.get("format", {}) if isinstance(payload, Mapping) else {}
    video_streams = [
        stream
        for stream in streams
        if isinstance(stream, Mapping) and stream.get("codec_type") == "video"
    ]
    if (
        not isinstance(formats, Mapping)
        or "mp4" not in str(formats.get("format_name", "")).split(",")
        or not video_streams
    ):
        raise RuntimeError(
            "The downloaded animated-cover master is not a valid MP4 video."
        )
    stream = video_streams[0]
    if (
        not isinstance(stream.get("width"), int)
        or not isinstance(stream.get("height"), int)
        or stream["width"] <= 0
        or stream["height"] <= 0
    ):
        raise RuntimeError(
            "The downloaded animated-cover master has invalid dimensions."
        )
    run_hidden(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-f",
            "null",
            "-",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=600,
    )


def _retrieve_source_video(
    ffmpeg: str,
    ffprobe: str,
    hls_url: str,
    album_folder: Path,
    album_id: int,
    storefront: str,
) -> Path:
    """Save Apple's HLS video beside the album without re-encoding it."""
    album_folder.mkdir(parents=True, exist_ok=True)
    source_path = _source_video_path(album_folder)
    if source_path.exists():
        if not source_path.is_file() or source_path.stat().st_size < 1024:
            raise RuntimeError(
                f"The album's animated-cover original is invalid: {source_path.name}"
            )
        _validate_source_video(ffprobe, ffmpeg, source_path)
        return source_path

    # Migrate an existing master from older releases out of the private cache.
    legacy_path = _legacy_source_video_cache_path(album_id, storefront)
    if legacy_path.is_file():
        _validate_source_video(ffprobe, ffmpeg, legacy_path)
        legacy_path.replace(source_path)
        return source_path

    with tempfile.TemporaryDirectory(
        prefix=".motion-download-", dir=album_folder
    ) as temp_dir:
        temporary_path = Path(temp_dir) / "motion.mp4"
        _run_ffmpeg(
            [
                ffmpeg,
                "-nostdin",
                "-v",
                "error",
                "-y",
                "-i",
                hls_url,
                "-map",
                "0:v:0",
                "-an",
                "-c:v",
                "copy",
                "-movflags",
                "+faststart",
                str(temporary_path),
            ]
        )
        if not temporary_path.is_file() or temporary_path.stat().st_size < 1024:
            raise RuntimeError(
                "Apple's motion-artwork stream produced no usable video."
            )
        _validate_source_video(ffprobe, ffmpeg, temporary_path)
        if source_path.exists():
            raise FileExistsError(
                f"Animated-cover original already exists: {source_path.name}"
            )
        temporary_path.replace(source_path)
    return source_path


def create_animated_cover(
    album_id: int,
    storefront: str,
    album_folder: Path,
    *,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    progress_fn: Callable[[str], None] | None = None,
) -> Path | None:
    """Create a high-quality lossy cover-animated.webp without replacing existing art.

    Returns the sidecar path, or None when Apple has no motion artwork. Raises
    for retrieval/conversion errors so callers can log a non-fatal warning.
    """
    folder = Path(album_folder)
    if not folder.is_dir():
        raise NotADirectoryError(f"Album folder does not exist: {folder}")
    if isinstance(album_id, bool) or album_id <= 0:
        raise ValueError("Apple Music collection ID must be a positive integer.")
    if (
        not isinstance(storefront, str)
        or len(storefront.strip()) != 2
        or not storefront.isalpha()
    ):
        raise ValueError("Apple Music storefront must be a two-letter country code.")

    existing = sorted(
        (
            path
            for path in folder.glob("cover-animated.*")
            if path.is_file() and path.suffix.casefold() in _SUPPORTED_SIDECAR_SUFFIXES
        ),
        key=lambda path: (path.name != "cover-animated.webp", path.name.casefold()),
    )
    if existing:
        original_video = _source_video_path(folder)
        legacy_video = _legacy_source_video_cache_path(album_id, storefront)
        if (
            not original_video.exists()
            and legacy_video.is_file()
            and legacy_video.stat().st_size >= 1024
        ):
            legacy_video.replace(original_video)
        return existing[0]

    ffmpeg_path = ffmpeg or resolve_executable("ffmpeg")
    ffprobe_path = ffprobe or resolve_executable("ffprobe")
    if not ffmpeg_path or not ffprobe_path:
        raise RuntimeError(
            "Animated artwork requires FFmpeg and FFprobe. Install the shared "
            "FFmpeg dependency before enabling motion covers."
        )

    cache_identity = f"{storefront.lower()}:{album_id}"
    source_path = _source_video_path(folder)
    cached_video = load_cached_bytes("motion-artwork", cache_identity)
    if cached_video is None:
        legacy_video = _legacy_source_video_cache_path(album_id, storefront)
        temporary_source = source_path.with_name(
            f".{source_path.name}.legacy-cache-tmp"
        )
        try:
            if (
                legacy_video.is_file()
                and legacy_video.stat().st_size >= 1024
                and time.time() - legacy_video.stat().st_mtime <= 30 * 24 * 60 * 60
            ):
                legacy_bytes = legacy_video.read_bytes()
                temporary_source.write_bytes(legacy_bytes)
                _validate_source_video(ffprobe_path, ffmpeg_path, temporary_source)
                if not source_path.exists():
                    temporary_source.replace(source_path)
                else:
                    temporary_source.unlink(missing_ok=True)
                save_cached_bytes("motion-artwork", cache_identity, legacy_bytes)
                cached_video = legacy_bytes
                logging.info(
                    "Migrated the existing cached Apple Music motion master "
                    "for album %s.",
                    album_id,
                )
        except Exception as error:
            temporary_source.unlink(missing_ok=True)
            logging.warning(
                "Ignoring invalid legacy motion-artwork cache for album %s: %s",
                album_id,
                error,
            )
    if cached_video is not None and not source_path.exists():
        temporary_source = source_path.with_name(f".{source_path.name}.cache-tmp")
        try:
            temporary_source.write_bytes(cached_video)
            _validate_source_video(ffprobe_path, ffmpeg_path, temporary_source)
            temporary_source.replace(source_path)
        except Exception as error:
            temporary_source.unlink(missing_ok=True)
            logging.warning(
                "Ignoring invalid cached Apple Music motion artwork for album %s: %s",
                album_id,
                error,
            )
            cached_video = None
    if cached_video is not None and source_path.is_file():
        logging.info(
            "Restored cached Apple Music animated artwork master for album %s.",
            album_id,
        )
    else:
        if progress_fn is not None:
            progress_fn("Getting animated cover details from Apple Music…")
        hls_url = _motion_hls_url(album_id, storefront)
        if hls_url is None:
            return None
        best_hls_url = _select_highest_quality_hls_variant(hls_url)
        if progress_fn is not None:
            progress_fn("Getting animated cover video from Apple Music…")
        source_path = _retrieve_source_video(
            ffmpeg_path, ffprobe_path, best_hls_url, folder, album_id, storefront
        )
        try:
            save_cached_bytes(
                "motion-artwork", cache_identity, source_path.read_bytes()
            )
        except (OSError, ValueError) as error:
            logging.warning(
                "Could not save Apple Music motion-artwork cache: %s", error
            )

    with tempfile.TemporaryDirectory(prefix="nova-motion-") as temp_dir:
        if progress_fn is not None:
            progress_fn("Converting animated cover… this can take several minutes.")
        webp_path = Path(temp_dir) / "cover-animated.webp"
        _convert_to_webp(
            ffmpeg_path, ffprobe_path, source_path, webp_path, progress_fn=progress_fn
        )
        if progress_fn is not None:
            progress_fn("Validating and saving animated cover…")
        destination = folder / "cover-animated.webp"
        if destination.exists():
            raise FileExistsError(
                f"Animated cover destination already exists: {destination.name}"
            )
        final_temp = folder / f".{destination.name}.tmp"
        try:
            final_temp.write_bytes(webp_path.read_bytes())
            final_temp.replace(destination)
        finally:
            final_temp.unlink(missing_ok=True)
    return destination
