"""Self-extracting launcher for the Windows portable Nova Tag application."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import zipfile


APP_EXECUTABLE = "NovaTag.exe"
PAYLOAD_NAME = "NovaTag.payload.zip"


def _show_error(message: str) -> None:
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.MessageBoxW(  # type: ignore[attr-defined]
            None, message, "Nova Tag portable setup", 0x10
        )
    else:
        print(message, file=sys.stderr)


def _resource_directory() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def _safe_relative_path(member_name: str) -> Path:
    """Reject absolute paths, traversal and drive-qualified archive members."""
    pure = PurePosixPath(member_name.replace("\\", "/"))
    if pure.is_absolute() or not pure.parts or ".." in pure.parts:
        raise ValueError(f"Unsafe path in portable payload: {member_name}")
    if ":" in pure.parts[0]:
        raise ValueError(f"Drive-qualified path in portable payload: {member_name}")
    return Path(*pure.parts)


def _extract_payload(payload: Path, destination: Path) -> Path:
    """Extract into a temporary sibling directory, then move files into place."""
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(payload) as archive:
        members: list[tuple[zipfile.ZipInfo, Path]] = []
        for info in archive.infolist():
            relative = _safe_relative_path(info.filename)
            target = destination / relative
            if info.is_dir():
                continue
            if target.exists():
                raise FileExistsError(
                    f"Refusing to overwrite an existing file or folder: {target}"
                )
            members.append((info, relative))

        with tempfile.TemporaryDirectory(
            prefix=".novatag-extract-", dir=destination
        ) as temporary:
            staging = Path(temporary)
            for info, relative in members:
                staged_file = staging / relative
                staged_file.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, staged_file.open("wb") as target:
                    shutil.copyfileobj(source, target)

            for _info, relative in members:
                source = staging / relative
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    raise FileExistsError(
                        f"Refusing to overwrite an existing file or folder: {target}"
                    )
                shutil.move(str(source), str(target))

    (destination / "RuntimeData").mkdir(exist_ok=True)
    executable = destination / APP_EXECUTABLE
    if not executable.is_file():
        raise FileNotFoundError("The portable payload did not contain NovaTag.exe.")
    return executable


def main() -> int:
    if os.name != "nt":
        _show_error("The Nova Tag portable launcher is for Windows.")
        return 1

    destination = Path(sys.executable).resolve().parent
    executable = destination / APP_EXECUTABLE
    if not executable.is_file():
        payload = _resource_directory() / PAYLOAD_NAME
        if not payload.is_file():
            _show_error("The embedded Nova Tag application files could not be found.")
            return 1
        try:
            executable = _extract_payload(payload, destination)
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            _show_error(
                "Nova Tag could not unpack its portable files.\n\n"
                f"{error}\n\n"
                "Use a new, empty folder for the downloaded Nova Tag EXE."
            )
            return 1

    try:
        subprocess.Popen(  # noqa: S603 - fixed executable path from the extracted payload.
            [str(executable)],
            cwd=str(destination),
            close_fds=True,
        )
    except OSError as error:
        _show_error(f"Nova Tag could not start.\n\n{error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
