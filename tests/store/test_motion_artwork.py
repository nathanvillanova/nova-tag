from pathlib import Path
import subprocess
import json
from email.message import Message
from urllib.error import HTTPError

import pytest

from novatag.store import motion_artwork


@pytest.fixture(autouse=True)
def isolate_apple_music_cache(monkeypatch, tmp_path):
    from novatag.store import apple_music_cache

    monkeypatch.setattr(apple_music_cache, "app_data_directory", lambda: tmp_path)
    monkeypatch.setattr(apple_music_cache, "_maintenance_done", False)


def test_create_animated_cover_uses_lossy_quality_80_and_validates_output(
    monkeypatch, tmp_path
):
    source = tmp_path / "01 - Track.m4a"
    source.write_bytes(b"audio")
    monkeypatch.setattr(
        motion_artwork,
        "_motion_hls_url",
        lambda *args: "https://cdn.apple.com/motion.m3u8",
    )
    monkeypatch.setattr(
        motion_artwork, "_select_highest_quality_hls_variant", lambda url: url
    )
    monkeypatch.setattr(motion_artwork, "_validate_source_video", lambda *args: None)
    monkeypatch.setattr(
        motion_artwork,
        "_probe_video",
        lambda *args: {
            "width": 1080,
            "height": 1080,
            "frames": [
                {"best_effort_timestamp_time": "0.0"},
                {"best_effort_timestamp_time": "1.0"},
            ],
            "duration_seconds": 2.0,
        },
    )
    commands = []

    def fake_run(command):
        commands.append(command)
        Path(command[-1]).write_bytes(b"generated animated image" * 100)

    monkeypatch.setattr(motion_artwork, "_run_ffmpeg", fake_run)
    validations = []
    monkeypatch.setattr(
        motion_artwork,
        "_validate_animation",
        lambda *args, **kwargs: validations.append((args, kwargs)),
    )
    result = motion_artwork.create_animated_cover(
        123, "us", tmp_path, ffmpeg="ffmpeg", ffprobe="ffprobe"
    )
    assert result == tmp_path / "cover-animated.webp"
    assert result is not None
    assert result.is_file() and source.read_bytes() == b"audio"
    assert len(commands) == 2
    command = commands[1]
    assert command[command.index("-c:v") + 1] == "libwebp_anim"
    assert command[command.index("-quality") + 1] == "80"
    assert command[command.index("-compression_level") + 1] == "2"
    assert "flags=bilinear" in command[command.index("-vf") + 1]
    assert command[command.index("-lossless") + 1] == "0"
    assert command[command.index("-fps_mode") + 1] == "passthrough"
    assert command[command.index("-loop") + 1] == "0"
    assert "-t" not in command and "-fs" not in command
    assert validations[0][1]["expected_frames"] == 2
    assert validations[0][1]["expected_duration"] == 2.0
    assert validations[0][1]["expected_dimensions"] == (1024, 1024)
    assert (tmp_path / "cover-animated-original.mp4").is_file()


def test_webp_conversion_retries_with_more_compression(monkeypatch, tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    target = tmp_path / "cover-animated.webp"
    monkeypatch.setattr(
        motion_artwork,
        "_probe_video",
        lambda *args: {
            "width": 1600,
            "height": 1600,
            "frames": [
                {"best_effort_timestamp_time": "0.0"},
                {"best_effort_timestamp_time": "1.0"},
            ],
            "duration_seconds": 2.0,
        },
    )
    commands = []

    def fake_run(command):
        commands.append(command)
        output_size = (
            motion_artwork._MAX_WEBP_BYTES if len(commands) == 1 else 19_000_000
        )
        Path(command[-1]).write_bytes(b"x" * output_size)

    monkeypatch.setattr(motion_artwork, "_run_ffmpeg", fake_run)
    monkeypatch.setattr(
        motion_artwork, "_validate_animation", lambda *args, **kwargs: None
    )
    motion_artwork._convert_to_webp("ffmpeg", "ffprobe", source, target)
    assert len(commands) == 2
    first_scale = commands[0][commands[0].index("-vf") + 1]
    second_scale = commands[1][commands[1].index("-vf") + 1]
    assert "scale=1024:1024" in first_scale
    assert "scale=" in second_scale and second_scale != first_scale
    assert all(command[command.index("-quality") + 1] == "80" for command in commands)
    assert all(
        command[command.index("-compression_level") + 1] == "2" for command in commands
    )
    assert target.is_file() and target.stat().st_size == 19_000_000
    assert target.stat().st_size < motion_artwork._MAX_WEBP_BYTES


def test_webp_conversion_retries_after_encoder_timeout(monkeypatch, tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    target = tmp_path / "cover-animated.webp"
    monkeypatch.setattr(
        motion_artwork,
        "_probe_video",
        lambda *args: {
            "width": 1024,
            "height": 1024,
            "frames": [
                {"best_effort_timestamp_time": "0.0"},
                {"best_effort_timestamp_time": "1.0"},
            ],
            "duration_seconds": 2.0,
        },
    )
    commands = []

    def fake_run(command):
        commands.append(command)
        if len(commands) == 1:
            raise subprocess.TimeoutExpired(command, timeout=1)
        Path(command[-1]).write_bytes(b"x" * 19_000_000)

    monkeypatch.setattr(motion_artwork, "_run_ffmpeg", fake_run)
    monkeypatch.setattr(
        motion_artwork, "_validate_animation", lambda *args, **kwargs: None
    )

    motion_artwork._convert_to_webp("ffmpeg", "ffprobe", source, target)

    assert len(commands) == 2
    assert target.stat().st_size == 19_000_000


def test_webp_conversion_preserves_640_short_edge_and_does_not_upscale():
    attempts = motion_artwork._conversion_attempts(2000, 1000)
    assert attempts
    for _quality, _effort, width, height in attempts:
        assert min(width, height) >= 640
        assert width / height == pytest.approx(2.0, abs=0.01)
    small = motion_artwork._conversion_attempts(480, 320)
    assert all(width <= 480 and height <= 320 for _, _, width, height in small)


def test_way_oversized_first_encode_jumps_to_720_and_24fps(monkeypatch, tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    target = tmp_path / "cover-animated.webp"
    frames = [{"best_effort_timestamp_time": str(index / 30)} for index in range(60)]
    monkeypatch.setattr(
        motion_artwork,
        "_probe_video",
        lambda *args: {
            "width": 1600,
            "height": 1600,
            "frames": frames,
            "duration_seconds": 2.0,
        },
    )
    commands = []
    validations = []

    def fake_run(command):
        commands.append(command)
        size = 26_000_000 if len(commands) == 1 else 19_000_000
        Path(command[-1]).write_bytes(b"x" * size)

    monkeypatch.setattr(motion_artwork, "_run_ffmpeg", fake_run)
    monkeypatch.setattr(
        motion_artwork,
        "_validate_animation",
        lambda path, **kwargs: validations.append(kwargs),
    )
    motion_artwork._convert_to_webp("ffmpeg", "ffprobe", source, target)

    first_filter = commands[0][commands[0].index("-vf") + 1]
    second_filter = commands[1][commands[1].index("-vf") + 1]
    assert first_filter.startswith("scale=1024:1024")
    assert second_filter.startswith("fps=24,scale=720:720")
    assert validations[0]["expected_fps"] is None
    assert validations[1]["expected_fps"] == 24
    assert validations[1]["expected_frames"] is None
    assert target.stat().st_size == 19_000_000


def test_slightly_oversized_first_encode_does_not_reduce_fps(monkeypatch, tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    target = tmp_path / "cover-animated.webp"
    frames = [{"best_effort_timestamp_time": str(index / 30)} for index in range(61)]
    monkeypatch.setattr(
        motion_artwork,
        "_probe_video",
        lambda *args: {
            "width": 1600,
            "height": 1600,
            "frames": frames,
            "duration_seconds": 2.0,
        },
    )
    commands = []

    def fake_run(command):
        commands.append(command)
        size = 22_000_000 if len(commands) == 1 else 19_000_000
        Path(command[-1]).write_bytes(b"x" * size)

    monkeypatch.setattr(motion_artwork, "_run_ffmpeg", fake_run)
    monkeypatch.setattr(
        motion_artwork, "_validate_animation", lambda *args, **kwargs: None
    )
    motion_artwork._convert_to_webp("ffmpeg", "ffprobe", source, target)

    assert len(commands) == 2
    assert all(
        not command[command.index("-vf") + 1].startswith("fps=") for command in commands
    )
    assert target.stat().st_size == 19_000_000


def test_animation_validator_accepts_24fps_timing(tmp_path):
    path = tmp_path / "animation.webp"
    path.write_bytes(_valid_webp_loop_fixture(frame_durations=(42, 42, 42)))
    try:
        info = motion_artwork._validate_animation(
            path,
            expected_duration=0.126,
            expected_fps=24,
        )
        assert len(info["frame_durations"]) == 3
    finally:
        path.unlink(missing_ok=True)


def test_animation_validator_rejects_wrong_reduced_fps_timing(tmp_path):
    path = tmp_path / "animation.webp"
    path.write_bytes(_valid_webp_loop_fixture(frame_durations=(33, 33, 33)))
    try:
        with pytest.raises(RuntimeError, match="24 FPS"):
            motion_artwork._validate_animation(
                path,
                expected_duration=0.125,
                expected_fps=24,
            )
    finally:
        path.unlink(missing_ok=True)


def test_webp_conversion_balances_up_after_a_far_below_target_result(
    monkeypatch, tmp_path
):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    target = tmp_path / "cover-animated.webp"
    monkeypatch.setattr(
        motion_artwork,
        "_probe_video",
        lambda *args: {
            "width": 1600,
            "height": 1600,
            "frames": [
                {"best_effort_timestamp_time": "0.0"},
                {"best_effort_timestamp_time": "1.0"},
            ],
            "duration_seconds": 2.0,
        },
    )
    commands = []

    def fake_run(command):
        commands.append(command)
        size = (21_000_000, 10_000_000, 18_800_000)[len(commands) - 1]
        Path(command[-1]).write_bytes(b"x" * size)

    monkeypatch.setattr(motion_artwork, "_run_ffmpeg", fake_run)
    monkeypatch.setattr(
        motion_artwork, "_validate_animation", lambda *args, **kwargs: None
    )
    motion_artwork._convert_to_webp("ffmpeg", "ffprobe", source, target)

    edges = [
        int(command[command.index("-vf") + 1].split("scale=")[1].split(":")[0])
        for command in commands
    ]
    assert len(commands) == 3
    assert edges[0] > edges[2] > edges[1]
    assert target.stat().st_size == 18_800_000
    assert target.stat().st_size < motion_artwork._MAX_WEBP_BYTES


def test_landscape_source_uses_quality_75_after_reaching_640_short_edge(
    monkeypatch, tmp_path
):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    target = tmp_path / "cover-animated.webp"
    monkeypatch.setattr(
        motion_artwork,
        "_probe_video",
        lambda *args: {
            "width": 1600,
            "height": 900,
            "frames": [
                {"best_effort_timestamp_time": "0.0"},
                {"best_effort_timestamp_time": "1.0"},
            ],
            "duration_seconds": 2.0,
        },
    )
    commands = []

    def fake_run(command):
        commands.append(command)
        quality = int(command[command.index("-quality") + 1])
        size = 21_000_000 if quality == 80 else 19_000_000
        Path(command[-1]).write_bytes(b"x" * size)

    monkeypatch.setattr(motion_artwork, "_run_ffmpeg", fake_run)
    monkeypatch.setattr(
        motion_artwork, "_validate_animation", lambda *args, **kwargs: None
    )
    motion_artwork._convert_to_webp("ffmpeg", "ffprobe", source, target)

    assert len(commands) == 2
    assert [int(c[c.index("-quality") + 1]) for c in commands] == [80, 75]
    assert all("scale=1138:640" in c[c.index("-vf") + 1] for c in commands)
    assert target.stat().st_size == 19_000_000


def test_webp_conversion_never_uses_quality_below_75_or_short_edge_below_640(
    monkeypatch, tmp_path
):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    target = tmp_path / "cover-animated.webp"
    monkeypatch.setattr(
        motion_artwork,
        "_probe_video",
        lambda *args: {
            "width": 1024,
            "height": 1024,
            "frames": [
                {"best_effort_timestamp_time": "0.0"},
                {"best_effort_timestamp_time": "1.0"},
            ],
            "duration_seconds": 2.0,
        },
    )
    commands = []

    def fake_run(command):
        commands.append(command)
        quality = int(command[command.index("-quality") + 1])
        edge = int(command[command.index("-vf") + 1].split("scale=")[1].split(":")[0])
        size = 21_000_000 if quality == 80 or edge > 640 else 19_000_000
        Path(command[-1]).write_bytes(b"x" * size)

    monkeypatch.setattr(motion_artwork, "_run_ffmpeg", fake_run)
    monkeypatch.setattr(
        motion_artwork, "_validate_animation", lambda *args, **kwargs: None
    )
    motion_artwork._convert_to_webp("ffmpeg", "ffprobe", source, target)

    qualities = [int(c[c.index("-quality") + 1]) for c in commands]
    edges = [
        int(c[c.index("-vf") + 1].split("scale=")[1].split(":")[0]) for c in commands
    ]
    assert min(qualities) == 75
    assert max(qualities) == 80
    assert min(edges) >= 640
    assert target.stat().st_size == 19_000_000


@pytest.mark.parametrize(
    ("source_width", "source_height", "max_long_edge", "expected"),
    [
        (1600, 901, 1024, (1137, 640)),
        (2000, 1001, 1024, (1279, 640)),
        (1024, 683, 1024, (1024, 683)),
        (2000, 1000, 1281, (1281, 641)),
    ],
)
def test_webp_dimensions_match_ffmpeg_aspect_ratio_rounding(
    source_width, source_height, max_long_edge, expected
):
    assert (
        motion_artwork._webp_dimensions(source_width, source_height, max_long_edge)
        == expected
    )


def test_webp_conversion_failure_preserves_previous_output(monkeypatch, tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    target = tmp_path / "cover-animated.webp"
    target.write_bytes(b"previous valid artwork")
    monkeypatch.setattr(
        motion_artwork,
        "_probe_video",
        lambda *args: {
            "width": 1024,
            "height": 1024,
            "frames": [
                {"best_effort_timestamp_time": "0.0"},
                {"best_effort_timestamp_time": "1.0"},
            ],
            "duration_seconds": 2.0,
        },
    )

    def fail_attempt(command):
        Path(command[-1]).write_bytes(b"bad")
        raise RuntimeError("encoder failed")

    monkeypatch.setattr(motion_artwork, "_run_ffmpeg", fail_attempt)
    with pytest.raises(RuntimeError, match="20 MB"):
        motion_artwork._convert_to_webp("ffmpeg", "ffprobe", source, target)
    assert target.read_bytes() == b"previous valid artwork"
    assert list(tmp_path.glob(".webp-attempt-*")) == []


def test_oversized_retries_never_replace_previous_artwork(monkeypatch, tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    target = tmp_path / "cover-animated.webp"
    target.write_bytes(b"previous valid artwork")
    monkeypatch.setattr(
        motion_artwork,
        "_probe_video",
        lambda *args: {
            "width": 1024,
            "height": 1024,
            "frames": [
                {"best_effort_timestamp_time": "0.0"},
                {"best_effort_timestamp_time": "1.0"},
            ],
            "duration_seconds": 2.0,
        },
    )
    commands = []

    def fake_run(command):
        commands.append(command)
        Path(command[-1]).write_bytes(b"oversized candidate")

    def reject_candidate(path, **kwargs):
        if path.stat().st_size > 8:
            raise RuntimeError("oversized")

    monkeypatch.setattr(motion_artwork, "_run_ffmpeg", fake_run)
    monkeypatch.setattr(motion_artwork, "_validate_animation", reject_candidate)

    with pytest.raises(RuntimeError, match="20 MB"):
        motion_artwork._convert_to_webp("ffmpeg", "ffprobe", source, target)

    assert len(commands) == motion_artwork._WEBP_MAX_ATTEMPTS
    assert target.read_bytes() == b"previous valid artwork"
    assert list(tmp_path.glob(".webp-attempt-*")) == []


def _valid_webp_loop_fixture(loop_count=0, frame_durations=(500, 500), *, alpha=False):
    flags = 0x02 | (0x10 if alpha else 0)
    vp8x = (
        bytes((flags, 0, 0, 0))
        + (639).to_bytes(3, "little")
        + (639).to_bytes(3, "little")
    )
    extended_header = b"VP8X" + len(vp8x).to_bytes(4, "little") + vp8x
    animation = (
        b"ANIM"
        + (6).to_bytes(4, "little")
        + b"\x00\x00\x00\x00"
        + loop_count.to_bytes(2, "little")
    )
    frames = b"".join(
        (
            b"ANMF"
            + (26).to_bytes(4, "little")
            + b"\x00" * 12
            + duration_ms.to_bytes(3, "little")
            + b"\x00"
            + b"VP8 "
            + (1).to_bytes(4, "little")
            + b"x"
            + b"\x00"
        )
        for duration_ms in frame_durations
    )
    padding = b"JUNK" + (100).to_bytes(4, "little") + b"x" * 100
    payload = b"WEBP" + extended_header + animation + frames + padding
    return b"RIFF" + len(payload).to_bytes(4, "little") + payload


def test_real_ffmpeg_encoder_produces_valid_bounded_animated_webp(tmp_path):
    ffmpeg = motion_artwork.resolve_executable("ffmpeg")
    ffprobe = motion_artwork.resolve_executable("ffprobe")
    assert ffmpeg is not None and ffprobe is not None, (
        "Install FFmpeg and FFprobe with `novatag dependencies install ffmpeg` before running tests."
    )

    source = tmp_path / "source.mp4"
    subprocess.run(  # noqa: S603 - FFmpeg is resolved from the system PATH.
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=640x640:rate=2:duration=2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    target = tmp_path / "cover-animated.webp"
    motion_artwork._convert_to_webp(ffmpeg, ffprobe, source, target)
    assert target.is_file()
    assert target.stat().st_size < motion_artwork._MAX_WEBP_BYTES
    info = motion_artwork._validate_animation(
        target,
        expected_frames=4,
        expected_duration=2.0,
        expected_dimensions=(640, 640),
        expected_frame_durations=[0.5, 0.5, 0.5, 0.5],
    )
    assert info["width"] == 640
    assert info["height"] == 640


def test_real_ffmpeg_encoder_can_reduce_to_24fps(tmp_path):
    ffmpeg = motion_artwork.resolve_executable("ffmpeg")
    ffprobe = motion_artwork.resolve_executable("ffprobe")
    assert ffmpeg is not None and ffprobe is not None, (
        "Install FFmpeg and FFprobe with `novatag dependencies install ffmpeg` before running tests."
    )

    source = tmp_path / "source-30fps.mp4"
    subprocess.run(  # noqa: S603 - FFmpeg is resolved from the system PATH.
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=640x640:rate=30:duration=2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    target = tmp_path / "cover-animated-24fps.webp"
    subprocess.run(  # noqa: S603 - FFmpeg is resolved from the system PATH.
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(source),
            "-vf",
            "fps=24,scale=640:640:flags=bilinear",
            "-fps_mode",
            "passthrough",
            "-loop",
            "0",
            "-c:v",
            "libwebp_anim",
            "-lossless",
            "0",
            "-quality",
            "80",
            "-compression_level",
            "2",
            str(target),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    info = motion_artwork._validate_animation(
        target,
        expected_duration=2.0,
        expected_dimensions=(640, 640),
        expected_fps=24,
    )
    assert len(info["frame_durations"]) in (47, 48, 49)


def test_real_ffmpeg_encoder_preserves_non_square_webp_dimensions(tmp_path):
    ffmpeg = motion_artwork.resolve_executable("ffmpeg")
    ffprobe = motion_artwork.resolve_executable("ffprobe")
    assert ffmpeg is not None and ffprobe is not None, (
        "Install FFmpeg and FFprobe with `novatag dependencies install ffmpeg` before running tests."
    )

    source = tmp_path / "source-portrait-ratio.mp4"
    subprocess.run(  # noqa: S603 - FFmpeg is resolved from the system PATH.
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=1600x901:rate=2:duration=2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv444p",
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    target = tmp_path / "cover-animated.webp"
    motion_artwork._convert_to_webp(ffmpeg, ffprobe, source, target)
    info = motion_artwork._validate_animation(
        target,
        expected_frames=4,
        expected_duration=2.0,
        expected_dimensions=(1137, 640),
        expected_frame_durations=[0.5, 0.5, 0.5, 0.5],
    )
    assert info["width"] == 1137
    assert info["height"] == 640


def test_webp_container_requires_infinite_loop(tmp_path):
    path = tmp_path / "loop.webp"
    path.write_bytes(_valid_webp_loop_fixture())
    motion_artwork._validate_webp_infinite_loop(path)
    path.write_bytes(_valid_webp_loop_fixture(loop_count=2))
    with pytest.raises(RuntimeError, match="loop indefinitely"):
        motion_artwork._validate_webp_infinite_loop(path)


def test_animation_validation_checks_frame_timing_and_transparency(tmp_path):
    path = tmp_path / "animated.webp"
    path.write_bytes(_valid_webp_loop_fixture(alpha=True))
    result = motion_artwork._validate_animation(
        path,
        expected_frames=2,
        expected_duration=1.0,
        expected_dimensions=(640, 640),
        expected_frame_durations=[0.5, 0.5],
        expected_alpha=True,
    )
    assert result["has_alpha"] is True
    with pytest.raises(RuntimeError, match="frame timing changed"):
        motion_artwork._validate_animation(path, expected_frame_durations=[0.5, 0.7])


def test_webp_conversion_failure_keeps_original_master_without_gif_fallback(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        motion_artwork,
        "_motion_hls_url",
        lambda *args: "https://cdn.apple.com/motion.m3u8",
    )
    monkeypatch.setattr(
        motion_artwork, "_select_highest_quality_hls_variant", lambda url: url
    )
    monkeypatch.setattr(motion_artwork, "_validate_source_video", lambda *args: None)
    monkeypatch.setattr(
        motion_artwork,
        "_probe_video",
        lambda *args: {
            "width": 1080,
            "height": 1080,
            "frames": [
                {"best_effort_timestamp_time": "0.0"},
                {"best_effort_timestamp_time": "1.0"},
            ],
            "duration_seconds": 2.0,
        },
    )

    def fake_run(command):
        if command[-1].endswith(".mp4"):
            Path(command[-1]).write_bytes(b"original video master" * 100)
            return
        raise RuntimeError("WebP encoder unavailable")

    monkeypatch.setattr(motion_artwork, "_run_ffmpeg", fake_run)
    with pytest.raises(RuntimeError, match="WebP encoder unavailable"):
        motion_artwork.create_animated_cover(
            123, "us", tmp_path, ffmpeg="ffmpeg", ffprobe="ffprobe"
        )

    master = tmp_path / "cover-animated-original.mp4"
    assert master.is_file()
    assert master.read_bytes() == b"original video master" * 100
    assert not (tmp_path / "cover-animated.webp").exists()
    assert not (tmp_path / "cover-animated.gif").exists()


def test_existing_animated_sidecar_is_never_overwritten(monkeypatch, tmp_path):
    existing = tmp_path / "cover-animated.gif"
    existing.write_bytes(b"manually curated animation")
    monkeypatch.setattr(
        motion_artwork,
        "_motion_hls_url",
        lambda *args: (_ for _ in ()).throw(AssertionError("should not fetch")),
    )

    result = motion_artwork.create_animated_cover(123, "us", tmp_path)

    assert result == existing
    assert existing.read_bytes() == b"manually curated animation"


def test_no_motion_artwork_leaves_album_unchanged(monkeypatch, tmp_path):
    source = tmp_path / "01 - Track.m4a"
    source.write_bytes(b"audio")
    monkeypatch.setattr(motion_artwork, "_motion_hls_url", lambda *args: None)

    result = motion_artwork.create_animated_cover(123, "us", tmp_path)

    assert result is None
    assert source.read_bytes() == b"audio"
    assert list(tmp_path.iterdir()) == [source]


def test_motion_artwork_rejects_non_https_stream_url(monkeypatch):
    monkeypatch.setattr(motion_artwork, "_apple_web_token", lambda: "token")
    payload = {
        "data": [
            {
                "id": "123",
                "attributes": {
                    "editorialVideo": {
                        "motionSquareVideo1x1": {
                            "video": "http://insecure.example/video.m3u8"
                        }
                    }
                },
            }
        ]
    }
    monkeypatch.setattr(
        motion_artwork,
        "_request_bytes",
        lambda *args, **kwargs: json.dumps(payload).encode(),
    )

    assert motion_artwork._motion_hls_url(123, "us") is None


def test_animation_validation_rejects_single_frame(tmp_path):
    target = tmp_path / "cover-animated.webp"
    target.write_bytes(_valid_webp_loop_fixture(frame_durations=(1000,)))
    with pytest.raises(RuntimeError, match="at least two"):
        motion_artwork._validate_animation(target)


def test_request_bytes_retries_temporary_apple_server_errors(monkeypatch):
    calls = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self, size):
            return b"apple response"

    def fake_urlopen(request, timeout):
        calls.append((request.full_url, timeout))
        if len(calls) == 1:
            raise HTTPError(
                request.full_url, 503, "temporarily unavailable", Message(), None
            )
        return Response()

    monkeypatch.setattr(motion_artwork, "urlopen", fake_urlopen)
    monkeypatch.setattr(motion_artwork.time, "sleep", lambda delay: None)

    result = motion_artwork._request_bytes("https://music.apple.com/test")

    assert result == b"apple response"
    assert len(calls) == 2


def test_select_highest_quality_h264_hls_variant(monkeypatch):
    playlist = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x640,CODECS="avc1.4d401f,mp4a.40.2"
low/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=9000000,RESOLUTION=2160x2160,CODECS="hvc1.1.6.L153"
hevc/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=5000000,RESOLUTION=1440x1440,CODECS="avc1.640028"
high/index.m3u8
"""
    monkeypatch.setattr(
        motion_artwork, "_request_bytes", lambda url: playlist.encode("utf-8")
    )

    result = motion_artwork._select_highest_quality_hls_variant(
        "https://cdn.apple.com/motion/master.m3u8"
    )

    assert result == "https://cdn.apple.com/motion/high/index.m3u8"


def test_ffmpeg_animation_conversion_has_reasonable_processing_timeout(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))

    monkeypatch.setattr(motion_artwork.subprocess, "run", fake_run)

    motion_artwork._run_ffmpeg(["ffmpeg", "-version"])

    assert len(calls) == 1
    assert calls[0][1]["timeout"] == 600


def test_animated_cover_reports_progress_stages(monkeypatch, tmp_path):
    monkeypatch.setattr(
        motion_artwork,
        "_motion_hls_url",
        lambda *args: "https://cdn.apple.com/motion.m3u8",
    )
    monkeypatch.setattr(
        motion_artwork, "_select_highest_quality_hls_variant", lambda url: url
    )
    monkeypatch.setattr(motion_artwork, "_validate_source_video", lambda *args: None)
    monkeypatch.setattr(
        motion_artwork,
        "_probe_video",
        lambda *args: {
            "width": 1080,
            "height": 1080,
            "frames": [
                {"best_effort_timestamp_time": "0.0"},
                {"best_effort_timestamp_time": "1.0"},
            ],
            "duration_seconds": 2.0,
        },
    )

    def fake_run(command):
        Path(command[-1]).write_bytes(b"generated animated image" * 100)

    monkeypatch.setattr(motion_artwork, "_run_ffmpeg", fake_run)
    monkeypatch.setattr(
        motion_artwork, "_validate_animation", lambda *args, **kwargs: None
    )
    progress = []

    result = motion_artwork.create_animated_cover(
        123,
        "us",
        tmp_path,
        ffmpeg="ffmpeg",
        ffprobe="ffprobe",
        progress_fn=progress.append,
    )

    assert result == tmp_path / "cover-animated.webp"
    assert progress[:3] == [
        "Getting animated cover details from Apple Music…",
        "Getting animated cover video from Apple Music…",
        "Converting animated cover… this can take several minutes.",
    ]
    assert any(message.startswith("Optimising animated cover") for message in progress)
    assert progress[-1] == "Validating and saving animated cover…"


def test_existing_album_local_original_is_reused_and_validated(monkeypatch, tmp_path):
    source = tmp_path / "cover-animated-original.mp4"
    source.write_bytes(b"existing original video" * 100)
    monkeypatch.setattr(
        motion_artwork,
        "_motion_hls_url",
        lambda *args: "https://cdn.apple.com/motion.m3u8",
    )
    monkeypatch.setattr(
        motion_artwork, "_select_highest_quality_hls_variant", lambda url: url
    )
    validations = []
    monkeypatch.setattr(
        motion_artwork,
        "_validate_source_video",
        lambda *args: validations.append(args),
    )

    result = motion_artwork._retrieve_source_video(
        "ffmpeg", "ffprobe", "https://cdn.apple.com/motion.m3u8", tmp_path, 123, "us"
    )

    assert result == source
    assert len(validations) == 1
    assert source.read_bytes() == b"existing original video" * 100


def test_legacy_cached_original_is_moved_into_album(monkeypatch, tmp_path):
    from novatag.store import dependencies

    app_data = tmp_path / "app-data"
    legacy = app_data / "MotionArtworkCache" / "apple-motion-us-123.mp4"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"legacy original video" * 100)
    monkeypatch.setattr(dependencies, "app_data_directory", lambda: app_data)
    monkeypatch.setattr(motion_artwork, "_validate_source_video", lambda *args: None)
    monkeypatch.setattr(
        motion_artwork,
        "_probe_video",
        lambda *args: {
            "width": 1080,
            "height": 1080,
            "frames": [{}, {}],
            "duration_seconds": 2.0,
        },
    )

    result = motion_artwork._retrieve_source_video(
        "ffmpeg",
        "ffprobe",
        "https://cdn.apple.com/motion.m3u8",
        tmp_path / "album",
        123,
        "us",
    )

    assert result == tmp_path / "album" / "cover-animated-original.mp4"
    assert result.is_file()
    assert not legacy.exists()


def test_source_video_validation_probes_and_decodes_the_original(monkeypatch, tmp_path):
    source = tmp_path / "cover-animated-original.mp4"
    source.write_bytes(b"video" * 300)
    calls = []

    class Result:
        stdout = json.dumps(
            {
                "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
                "streams": [{"codec_type": "video", "width": 1080, "height": 1080}],
            }
        )

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return Result()

    monkeypatch.setattr(motion_artwork.subprocess, "run", fake_run)

    motion_artwork._validate_source_video("ffprobe", "ffmpeg", source)

    assert len(calls) == 2
    assert calls[0][0][0] == "ffprobe"
    assert calls[0][1]["timeout"] == 30
    assert calls[1][0][0] == "ffmpeg"
    assert calls[1][1]["timeout"] == 600
    assert calls[1][0][-3:] == ["-f", "null", "-"]


def test_existing_animated_sidecar_also_moves_legacy_original_into_album(
    monkeypatch, tmp_path
):
    from novatag.store import dependencies

    sidecar = tmp_path / "cover-animated.webp"
    sidecar.write_bytes(b"existing animation")
    app_data = tmp_path / "app-data"
    legacy = app_data / "MotionArtworkCache" / "apple-motion-us-123.mp4"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"legacy original video" * 100)
    monkeypatch.setattr(dependencies, "app_data_directory", lambda: app_data)
    monkeypatch.setattr(
        motion_artwork,
        "_motion_hls_url",
        lambda *args: (_ for _ in ()).throw(AssertionError("should not fetch")),
    )

    result = motion_artwork.create_animated_cover(123, "us", tmp_path)

    original = tmp_path / "cover-animated-original.mp4"
    assert result == sidecar
    assert original.is_file()
    assert original.read_bytes() == b"legacy original video" * 100
    assert not legacy.exists()


def test_existing_animated_webp_keeps_the_agreed_filename(monkeypatch, tmp_path):
    existing = tmp_path / "cover-animated.webp"
    existing.write_bytes(b"existing animated image")
    monkeypatch.setattr(
        motion_artwork,
        "_motion_hls_url",
        lambda *args: (_ for _ in ()).throw(AssertionError("should not fetch")),
    )

    result = motion_artwork.create_animated_cover(123, "us", tmp_path)

    assert result == existing
    assert existing.read_bytes() == b"existing animated image"
