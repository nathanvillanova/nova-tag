import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from novatag.store import audio_conversion
from novatag.store.audio_conversion import convert_flac_to_alac
from novatag.store.dependencies import resolve_executable


def test_flac_conversion_preserves_cover_art_and_deletes_source_after_validation(
    tmp_path, monkeypatch
):
    source = tmp_path / "01 - Track.flac"
    source.write_bytes(b"flac placeholder")
    monkeypatch.setattr(
        audio_conversion, "_preserve_original_release_tags", lambda *args: None
    )
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"m4a placeholder")
            return SimpleNamespace(stdout="")
        if str(source) in args:
            data = {
                "streams": [
                    {
                        "index": 0,
                        "codec_type": "audio",
                        "sample_rate": "44100",
                        "channels": 2,
                        "disposition": {"attached_pic": 0},
                    },
                    {
                        "index": 1,
                        "codec_type": "video",
                        "codec_name": "mjpeg",
                        "disposition": {"attached_pic": 1},
                    },
                ],
                "format": {"duration": "180.0"},
            }
        else:
            data = {
                "streams": [
                    {
                        "index": 0,
                        "codec_type": "audio",
                        "codec_name": "alac",
                        "sample_rate": "44100",
                        "channels": 2,
                        "disposition": {"attached_pic": 0},
                    },
                    {
                        "index": 1,
                        "codec_type": "video",
                        "codec_name": "mjpeg",
                        "disposition": {"attached_pic": 1},
                    },
                ],
                "format": {"duration": "180.01"},
            }
        return SimpleNamespace(stdout=json.dumps(data))

    monkeypatch.setattr("novatag.store.audio_conversion.run_hidden", fake_run)
    results = convert_flac_to_alac([source], ffmpeg="ffmpeg", ffprobe="ffprobe")
    assert len(results) == 1
    assert results[0].output == tmp_path / "01 - Track.m4a"
    assert results[0].output.exists()
    assert not source.exists()
    assert len(calls) == 3
    ffmpeg_args = calls[1]
    assert "-vn" not in ffmpeg_args
    assert any(
        ffmpeg_args[index : index + 2] == ["-map", "0:1"]
        for index in range(len(ffmpeg_args) - 1)
    )
    assert "attached_pic" in ffmpeg_args


def test_flac_conversion_without_cover_art_deletes_source_after_validation(
    tmp_path, monkeypatch
):
    source = tmp_path / "track.flac"
    source.write_bytes(b"flac placeholder")
    monkeypatch.setattr(
        audio_conversion, "_preserve_original_release_tags", lambda *args: None
    )
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"m4a placeholder")
            return SimpleNamespace(stdout="")
        data = {
            "streams": [
                {
                    "index": 0,
                    "codec_type": "audio",
                    "codec_name": "alac",
                    "sample_rate": "44100",
                    "channels": 2,
                    "disposition": {"attached_pic": 0},
                }
            ],
            "format": {"duration": "180.0"},
        }
        return SimpleNamespace(stdout=json.dumps(data))

    monkeypatch.setattr("novatag.store.audio_conversion.run_hidden", fake_run)
    results = convert_flac_to_alac([source], ffmpeg="ffmpeg", ffprobe="ffprobe")
    assert len(results) == 1
    assert not source.exists()
    assert "-vn" not in calls[1]
    assert "attached_pic" not in calls[1]


def test_conversion_fails_before_changes_if_tools_missing(tmp_path):
    source = tmp_path / "track.flac"
    source.write_bytes(b"source")
    with pytest.raises(RuntimeError, match="requires FFmpeg and FFprobe"):
        convert_flac_to_alac([source], ffmpeg="", ffprobe="")
    assert source.exists()
    assert not source.with_suffix(".m4a").exists()


def test_conversion_fails_before_changes_if_destination_exists(tmp_path):
    source = tmp_path / "track.flac"
    destination = tmp_path / "track.m4a"
    source.write_bytes(b"source")
    destination.write_bytes(b"existing")
    with pytest.raises(FileExistsError, match="already exists"):
        convert_flac_to_alac([source], ffmpeg="ffmpeg", ffprobe="ffprobe")
    assert source.read_bytes() == b"source"
    assert destination.read_bytes() == b"existing"


def test_all_originals_are_retained_if_any_track_fails_validation(
    tmp_path, monkeypatch
):
    first = tmp_path / "01 - Good.flac"
    second = tmp_path / "02 - Bad.flac"
    first.write_bytes(b"first source")
    second.write_bytes(b"second source")
    monkeypatch.setattr(
        audio_conversion, "_preserve_original_release_tags", lambda *args: None
    )

    def fake_run(args, **kwargs):
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"m4a placeholder")
            return SimpleNamespace(stdout="")

        is_source = str(first) in args or str(second) in args
        if is_source:
            data = {
                "streams": [
                    {
                        "index": 0,
                        "codec_type": "audio",
                        "sample_rate": "44100",
                        "channels": 2,
                        "disposition": {"attached_pic": 0},
                    }
                ],
                "format": {"duration": "180.0"},
            }
        else:
            is_bad_output = "02 - Bad" in str(args[-1])
            data = {
                "streams": [
                    {
                        "index": 0,
                        "codec_type": "audio",
                        "codec_name": "aac" if is_bad_output else "alac",
                        "sample_rate": "44100",
                        "channels": 2,
                        "disposition": {"attached_pic": 0},
                    }
                ],
                "format": {"duration": "180.0"},
            }
        return SimpleNamespace(stdout=json.dumps(data))

    monkeypatch.setattr("novatag.store.audio_conversion.run_hidden", fake_run)
    with pytest.raises(
        RuntimeError,
        match=(
            r"FLAC track 02 - Bad\.flac failed conversion or validation.*"
            r"did not validate as ALAC"
        ),
    ):
        convert_flac_to_alac([first, second], ffmpeg="ffmpeg", ffprobe="ffprobe")

    assert first.exists()
    assert second.exists()
    assert not first.with_suffix(".m4a").exists()
    assert not second.with_suffix(".m4a").exists()


def test_duplicate_m4a_destinations_are_rejected_before_conversion(
    tmp_path, monkeypatch
):
    first = tmp_path / "Track.flac"
    second = tmp_path / "Track.FLAC"
    first.touch()
    second.touch()
    run = MagicMock()
    monkeypatch.setattr(audio_conversion, "run_hidden", run)

    with pytest.raises(FileExistsError, match="same M4A destination"):
        audio_conversion.convert_flac_to_alac(
            [first, second], ffmpeg="ffmpeg", ffprobe="ffprobe"
        )

    run.assert_not_called()
    assert first.exists()
    assert second.exists()


@pytest.mark.integration
def test_real_flac_conversion_preserves_original_release_date_and_year(tmp_path):
    ffmpeg = resolve_executable("ffmpeg")
    ffprobe = resolve_executable("ffprobe")
    assert ffmpeg is not None and ffprobe is not None, (
        "Install FFmpeg and FFprobe with `novatag dependencies install ffmpeg` before running tests."
    )

    from mutagen.mp4 import MP4

    from novatag.file_types.mp4.atom_inspection import read_item_list_text_values

    source = tmp_path / "original.flac"
    subprocess.run(  # noqa: S603 - Executable resolved with Nova Tag dependency discovery; arguments are fixed.
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:a",
            "flac",
            "-metadata",
            "ORIGINALDATE=2019-05-31",
            "-metadata",
            "ORIGINALYEAR=2019",
            "-y",
            str(source),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    results = convert_flac_to_alac([source], ffmpeg=ffmpeg, ffprobe=ffprobe)

    assert len(results) == 1
    assert not source.exists()
    tags = MP4(results[0].output).tags
    assert tags is not None
    assert [
        bytes(value).decode("utf-8")
        for value in tags["----:com.apple.iTunes:ORIGINALDATE"]
    ] == ["2019-05-31"]
    assert [
        bytes(value).decode("utf-8")
        for value in tags["----:com.apple.iTunes:ORIGINALYEAR"]
    ] == ["2019"]
    raw_tags = read_item_list_text_values(results[0].output)
    assert raw_tags["----:com.apple.iTunes:ORIGINALDATE"] == ["2019-05-31"]
    assert raw_tags["----:com.apple.iTunes:ORIGINALYEAR"] == ["2019"]


def test_flac_conversion_to_aac_400_validates_codec_and_bitrate(tmp_path, monkeypatch):
    source = tmp_path / "track.flac"
    source.write_bytes(b"flac placeholder")
    monkeypatch.setattr(
        audio_conversion, "_preserve_original_release_tags", lambda *args: None
    )
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"m4a placeholder")
            return SimpleNamespace(stdout="")
        is_source = str(source) in args
        codec = "flac" if is_source else "aac"
        data = {
            "streams": [
                {
                    "index": 0,
                    "codec_type": "audio",
                    "codec_name": codec,
                    "sample_rate": "44100",
                    "channels": 2,
                    "disposition": {"attached_pic": 0},
                }
            ],
            "format": {"duration": "180.0"},
        }
        return SimpleNamespace(stdout=json.dumps(data))

    monkeypatch.setattr("novatag.store.audio_conversion.run_hidden", fake_run)
    results = audio_conversion.convert_flac_to_alac(
        [source], ffmpeg="ffmpeg", ffprobe="ffprobe", conversion_quality="aac_400"
    )

    assert len(results) == 1
    assert results[0].output.exists()
    assert not source.exists()
    ffmpeg_args = calls[1]
    assert ffmpeg_args[ffmpeg_args.index("-c:a") + 1] == "aac"
    assert ffmpeg_args[ffmpeg_args.index("-b:a") + 1] == "400k"


def test_aac_conversion_codec_mismatch_retains_original_flac(tmp_path, monkeypatch):
    source = tmp_path / "track.flac"
    source.write_bytes(b"flac placeholder")
    monkeypatch.setattr(
        audio_conversion, "_preserve_original_release_tags", lambda *args: None
    )

    def fake_run(args, **kwargs):
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"m4a placeholder")
            return SimpleNamespace(stdout="")
        data = {
            "streams": [
                {
                    "index": 0,
                    "codec_type": "audio",
                    "codec_name": "flac" if str(source) in args else "alac",
                    "sample_rate": "44100",
                    "channels": 2,
                    "disposition": {"attached_pic": 0},
                }
            ],
            "format": {"duration": "180.0"},
        }
        return SimpleNamespace(stdout=json.dumps(data))

    monkeypatch.setattr("novatag.store.audio_conversion.run_hidden", fake_run)
    with pytest.raises(RuntimeError, match="did not validate as AAC"):
        audio_conversion.convert_flac_to_alac(
            [source], ffmpeg="ffmpeg", ffprobe="ffprobe", conversion_quality="aac_400"
        )
    assert source.exists()
    assert not source.with_suffix(".m4a").exists()
