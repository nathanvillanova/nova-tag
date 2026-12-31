from pathlib import Path
import zipfile

import pytest

from tools.portable_bootstrap import _extract_payload, _safe_relative_path


@pytest.mark.parametrize(
    "name",
    ["../outside.txt", "/absolute.txt", "C:/outside.txt", "folder/../../outside.txt"],
)
def test_safe_relative_path_rejects_traversal(name):
    with pytest.raises(ValueError):
        _safe_relative_path(name)


def test_extract_payload_creates_portable_files_and_runtime_directory(tmp_path):
    payload = tmp_path / "payload.zip"
    destination = tmp_path / "install"
    with zipfile.ZipFile(payload, "w") as archive:
        archive.writestr("NovaTag.exe", b"portable executable")
        archive.writestr("_internal/runtime.dat", b"runtime")
        archive.writestr("Dependencies/ffmpeg/bin/ffmpeg.exe", b"ffmpeg")
        archive.writestr("PORTABLE-README.txt", "Portable".encode())

    executable = _extract_payload(payload, destination)

    assert executable.read_bytes() == b"portable executable"
    assert (destination / "_internal/runtime.dat").read_bytes() == b"runtime"
    assert (destination / "Dependencies/ffmpeg/bin/ffmpeg.exe").is_file()
    assert (destination / "RuntimeData").is_dir()
    assert (destination / "PORTABLE-README.txt").read_text() == "Portable"


def test_extract_payload_does_not_overwrite_existing_files(tmp_path):
    payload = tmp_path / "payload.zip"
    destination = tmp_path / "install"
    destination.mkdir()
    existing = destination / "NovaTag.exe"
    existing.write_bytes(b"user file")
    with zipfile.ZipFile(payload, "w") as archive:
        archive.writestr("NovaTag.exe", b"new executable")

    with pytest.raises(FileExistsError):
        _extract_payload(payload, destination)

    assert existing.read_bytes() == b"user file"
