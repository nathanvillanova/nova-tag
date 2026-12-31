"""Build the one-folder Windows portable Nova Tag application."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def _run(command: list[str]) -> None:
    subprocess.run(  # noqa: S603 - fixed build commands and managed executables.
        command,
        cwd=ROOT,
        check=True,
        timeout=600,
    )


def main() -> None:
    if os.name != "nt":
        raise SystemExit("The portable Nova Tag build currently requires Windows.")

    from apit.store.dependencies import dependency_directory, install_ffmpeg_windows

    output_directory = ROOT / "dist" / "NovaTag"
    if output_directory.exists():
        raise FileExistsError(
            f"Build output already exists; preserve it or choose another output path: "
            f"{output_directory}"
        )

    install_ffmpeg_windows(confirm=lambda _message: True)

    with tempfile.TemporaryDirectory(prefix="nova-tag-pyinstaller-") as work_dir:
        _run(
            [
                sys.executable,
                "-m",
                "PyInstaller",
                "--clean",
                "--noconfirm",
                "--distpath",
                str(ROOT / "dist"),
                "--workpath",
                work_dir,
                str(ROOT / "NovaTag.spec"),
            ]
        )

    executable = output_directory / "NovaTag.exe"
    if not executable.is_file():
        raise RuntimeError("PyInstaller did not produce dist/NovaTag/NovaTag.exe.")

    installed_ffmpeg = dependency_directory() / "ffmpeg"
    if (
        not (installed_ffmpeg / "bin" / "ffmpeg.exe").is_file()
        or not (installed_ffmpeg / "bin" / "ffprobe.exe").is_file()
    ):
        raise RuntimeError("The managed FFmpeg installation is incomplete.")

    bundled_ffmpeg = output_directory / "Dependencies" / "ffmpeg"
    bundled_ffmpeg.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(installed_ffmpeg, bundled_ffmpeg)

    for name in ("ffmpeg.exe", "ffprobe.exe"):
        bundled_executable = bundled_ffmpeg / "bin" / name
        if not bundled_executable.is_file():
            raise RuntimeError(f"The portable bundle is missing {name}.")
        _run([str(bundled_executable), "-version"])

    startup_error = output_directory / "RuntimeData" / "startup-error.log"
    if startup_error.exists():
        startup_error.unlink()
    process = subprocess.Popen(  # noqa: S603 - executable is built from this pinned project.
        [str(executable)], cwd=output_directory
    )
    try:
        try:
            return_code = process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            return_code = None
        if return_code is not None:
            raise RuntimeError(
                f"NovaTag.exe exited during GUI startup with code {return_code}."
            )
        if startup_error.is_file():
            raise RuntimeError(
                "NovaTag.exe reported a startup error: "
                + startup_error.read_text(encoding="utf-8", errors="replace")
            )
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
    (output_directory / "PORTABLE-README.txt").write_text(
        "Nova Tag | Enhanced Apple Music Tagging\n\n"
        "Start the application by opening NovaTag.exe.\n"
        "Python and FFmpeg do not need to be installed separately.\n"
        "FFmpeg and FFprobe are included under Dependencies\\ffmpeg\\bin.\n"
        "Application data is stored in RuntimeData beside NovaTag.exe.\n",
        encoding="utf-8",
    )
    lidarr_launcher = (
        "@echo off\r\n"
        "setlocal\r\n"
        'set "APIT_DATA_DIR=%~dp0RuntimeData"\r\n'
        'set "PYTHONDONTWRITEBYTECODE=1"\r\n'
        '"%~dp0NovaTag.exe" --lidarr-event\r\n'
        "exit /b %errorlevel%\r\n"
    )
    (output_directory / "Lidarr Custom Script.bat").write_text(
        lidarr_launcher, encoding="utf-8"
    )
    print(f"Portable application built successfully: {output_directory}")


if __name__ == "__main__":
    main()
