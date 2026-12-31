"""Dependency discovery and user-approved portable dependency installation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
import hashlib
import importlib.metadata
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess

from apit.process import run_hidden
import sys
import tempfile
from urllib.request import urlopen
from urllib.parse import urlsplit
from zipfile import ZipFile


class DependencyKind(StrEnum):
    EXECUTABLE = "executable"
    PYTHON_RUNTIME = "python_runtime"
    PYTHON_PACKAGE = "python_package"
    NETWORK_SERVICE = "network_service"


class DependencyStatus(StrEnum):
    AVAILABLE = "available"
    MISSING = "missing"
    UNSUPPORTED = "unsupported"
    ERROR = "error"


@dataclass(frozen=True)
class DependencySpec:
    key: str
    name: str
    kind: DependencyKind
    required_for: str
    executable: str | None = None
    package: str | None = None
    minimum_version: tuple[int, ...] | None = None
    installable: bool = False


@dataclass(frozen=True)
class DependencyCheck:
    spec: DependencySpec
    status: DependencyStatus
    version: str | None = None
    location: str | None = None
    message: str = ""


REGISTRY: tuple[DependencySpec, ...] = (
    DependencySpec(
        "python",
        "Python",
        DependencyKind.PYTHON_RUNTIME,
        "Running Nova Tagger",
        minimum_version=(3, 12),
    ),
    DependencySpec(
        "ffmpeg",
        "FFmpeg",
        DependencyKind.EXECUTABLE,
        "FLAC-to-ALAC audio conversion",
        executable="ffmpeg",
        minimum_version=(4, 0),
        installable=True,
    ),
    DependencySpec(
        "ffprobe",
        "FFprobe",
        DependencyKind.EXECUTABLE,
        "Audio inspection and conversion validation",
        executable="ffprobe",
        minimum_version=(4, 0),
        installable=True,
    ),
    DependencySpec(
        "mutagen",
        "Mutagen",
        DependencyKind.PYTHON_PACKAGE,
        "Reading and writing audio metadata",
        package="mutagen",
    ),
    DependencySpec(
        "rich",
        "Rich",
        DependencyKind.PYTHON_PACKAGE,
        "Command-line interface output",
        package="rich",
    ),
)


def app_data_directory() -> Path:
    """Return Nova Tagger's shared or per-user writable application-data directory."""
    configured = os.environ.get("APIT_DATA_DIR")
    if configured:
        return Path(configured).expanduser()
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        return root / "Apit-Nova-Tagger"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Apit-Nova-Tagger"
    root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    return root / "apit"


def dependency_directory() -> Path:
    """Return the directory used for Nova Tagger-managed runtime dependencies."""
    return app_data_directory() / "Dependencies"


def bundled_dependency_directories() -> tuple[Path, ...]:
    """Return dependency roots embedded beside or inside a frozen application."""
    roots: list[Path] = []
    extraction_root = getattr(sys, "_MEIPASS", None)
    if extraction_root:
        roots.append(Path(extraction_root) / "Dependencies")
    if getattr(sys, "frozen", False):
        roots.append(Path(sys.executable).resolve().parent / "Dependencies")
    else:
        project_root = Path(__file__).resolve().parents[3]
        roots.append(project_root / "Dependencies")
    return tuple(dict.fromkeys(roots))


def _managed_executable(name: str) -> Path | None:
    exe = f"{name}.exe" if os.name == "nt" else name
    dependency_roots = (*bundled_dependency_directories(), dependency_directory())
    for root in dependency_roots:
        candidate = root / "ffmpeg" / "bin" / exe
        if candidate.is_file():
            return candidate
    return None


def resolve_executable(name: str) -> str | None:
    managed = _managed_executable(name)
    if managed:
        return str(managed)
    return shutil.which(name)


def _version_from_output(output: str) -> tuple[str | None, tuple[int, ...] | None]:
    first = output.splitlines()[0] if output.splitlines() else ""
    match = re.search(r"version\s+([0-9]+(?:\.[0-9]+)+)", first, re.IGNORECASE)
    if not match:
        return (first.strip() or None, None)
    value = match.group(1)
    return value, tuple(int(part) for part in value.split("."))


def check_dependency(spec: DependencySpec) -> DependencyCheck:
    if spec.kind is DependencyKind.EXECUTABLE:
        executable = spec.executable or spec.key
        location = resolve_executable(executable)
        if not location:
            return DependencyCheck(
                spec,
                DependencyStatus.MISSING,
                message="Executable not found on PATH or in Nova Tagger's managed dependency folder.",
            )
        try:
            # The executable comes from the managed folder or PATH; no shell is used.
            result = run_hidden(  # noqa: S603 - trusted executable and fixed arguments.
                [location, "-version"],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
            version, parsed = _version_from_output(result.stdout or result.stderr)
            if result.returncode != 0:
                return DependencyCheck(
                    spec,
                    DependencyStatus.ERROR,
                    version,
                    location,
                    "Executable was found but its version check failed.",
                )
            if spec.minimum_version and parsed and parsed < spec.minimum_version:
                return DependencyCheck(
                    spec,
                    DependencyStatus.MISSING,
                    version,
                    location,
                    f"Version {version} is older than the required version.",
                )
            return DependencyCheck(
                spec,
                DependencyStatus.AVAILABLE,
                version,
                location,
                "Detected and responding.",
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return DependencyCheck(
                spec, DependencyStatus.ERROR, location=location, message=str(exc)
            )
    if spec.kind is DependencyKind.PYTHON_RUNTIME:
        version = platform.python_version()
        current = tuple(sys.version_info[:3])
        status = (
            DependencyStatus.AVAILABLE
            if not spec.minimum_version or current >= spec.minimum_version
            else DependencyStatus.MISSING
        )
        return DependencyCheck(
            spec,
            status,
            version,
            sys.executable,
            "Active Python runtime meets the minimum version."
            if status is DependencyStatus.AVAILABLE
            else "Python 3.12 or newer is required.",
        )
    if spec.kind is DependencyKind.PYTHON_PACKAGE:
        package = spec.package or spec.key
        try:
            version = importlib.metadata.version(package)
            return DependencyCheck(
                spec,
                DependencyStatus.AVAILABLE,
                version,
                message="Installed in the active Python environment.",
            )
        except importlib.metadata.PackageNotFoundError:
            return DependencyCheck(
                spec,
                DependencyStatus.MISSING,
                message="Python package is missing from the active environment.",
            )
    return DependencyCheck(
        spec,
        DependencyStatus.UNSUPPORTED,
        message="Network-service checks are not yet implemented.",
    )


def check_all() -> list[DependencyCheck]:
    return [check_dependency(spec) for spec in REGISTRY]


def install_ffmpeg_windows(
    *,
    confirm: Callable[[str], bool] | None = None,
    download_url: str = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
) -> Path:
    """Install the Windows essentials build privately; never changes PATH or system files."""
    if os.name != "nt":
        raise RuntimeError(
            "The managed FFmpeg installer currently supports Windows only. "
            "Linux and Docker installation adapters are planned."
        )
    parsed_url = urlsplit(download_url)
    if (
        parsed_url.scheme != "https"
        or not parsed_url.hostname
        or parsed_url.username
        or parsed_url.password
    ):
        raise ValueError(
            "FFmpeg download URLs must use HTTPS and cannot contain credentials."
        )
    prompt = confirm or (
        lambda message: input(f"{message} [y/N] ").strip().casefold() in {"y", "yes"}
    )
    target = dependency_directory() / "ffmpeg"
    if (target / "bin" / "ffmpeg.exe").is_file() and (
        target / "bin" / "ffprobe.exe"
    ).is_file():
        return target
    message = (
        "Install the FFmpeg Essentials Windows build from gyan.dev into "
        f"{target}? This is a per-user install; Windows PATH and system settings will not change."
    )
    if not prompt(message):
        raise RuntimeError("Installation cancelled; no changes were made.")

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nova-ffmpeg-") as temp_dir:
        archive_path = Path(temp_dir) / "ffmpeg.zip"
        with urlopen(f"{download_url}.sha256", timeout=30) as response:  # noqa: S310 - HTTPS validated above.
            expected_hash = (
                response.read(4096).decode("ascii").strip().split()[0].casefold()
            )
        if not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
            raise RuntimeError(
                "The FFmpeg provider returned an invalid SHA-256 checksum."
            )
        digest = hashlib.sha256()
        with (
            urlopen(download_url, timeout=60) as response,  # noqa: S310 - HTTPS validated above.
            archive_path.open("wb") as output,
        ):
            total = 0
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > 500 * 1024 * 1024:
                    raise RuntimeError(
                        "FFmpeg download exceeded the 500 MB safety limit."
                    )
                digest.update(chunk)
                output.write(chunk)
        if digest.hexdigest() != expected_hash:
            raise RuntimeError(
                "FFmpeg download checksum verification failed; installation was stopped."
            )
        staging = Path(temp_dir) / "extracted"
        staging.mkdir()
        with ZipFile(archive_path) as archive:
            for info in archive.infolist():
                member = Path(info.filename)
                if member.is_absolute() or ".." in member.parts:
                    raise RuntimeError(
                        "The downloaded archive contains an unsafe path."
                    )
            archive.extractall(staging)
        candidates = list(staging.glob("*/bin/ffmpeg.exe"))
        if len(candidates) != 1:
            raise RuntimeError(
                "The downloaded archive did not contain the expected FFmpeg layout."
            )
        bin_dir = candidates[0].parent
        if not (bin_dir / "ffprobe.exe").is_file():
            raise RuntimeError("The downloaded archive is missing ffprobe.exe.")
        replacement = target.with_name("ffmpeg-installing")
        if replacement.exists():
            shutil.rmtree(replacement)
        shutil.copytree(bin_dir.parent, replacement)
        if target.exists():
            shutil.rmtree(target)
        replacement.replace(target)
    checks = [
        check_dependency(spec) for spec in REGISTRY if spec.key in {"ffmpeg", "ffprobe"}
    ]
    if any(item.status is not DependencyStatus.AVAILABLE for item in checks):
        raise RuntimeError("FFmpeg installation completed but verification failed.")
    return target
