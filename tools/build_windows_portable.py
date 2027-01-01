"""Build and smoke-test the one-file Windows portable Nova Tag application."""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]


def _run(command: list[str]) -> None:
    subprocess.run(  # noqa: S603 - fixed build commands and managed executables.
        command, cwd=ROOT, check=True, timeout=600
    )


def _stop_process_tree(process: subprocess.Popen) -> None:
    """Stop a PyInstaller one-file parent and its spawned application process."""
    if process.poll() is not None:
        return
    taskkill = (
        Path(os.environ.get("WINDIR", r"C:\Windows"))
        / "System32"
        / "taskkill.exe"
    )
    subprocess.run(  # noqa: S603 - fixed Windows process-management command.
        [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def main() -> None:
    if os.name != "nt":
        raise SystemExit("The portable Nova Tag build currently requires Windows.")

    from apit.store.dependencies import install_ffmpeg_windows

    output_directory = ROOT / "dist"
    executable = output_directory / "NovaTag.exe"
    if executable.exists():
        raise FileExistsError(
            f"Build output already exists; preserve it or choose another output path: {executable}"
        )

    installed_ffmpeg = install_ffmpeg_windows(confirm=lambda _message: True)
    ffmpeg_bin = installed_ffmpeg / "bin"
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        candidate = ffmpeg_bin / name
        if not candidate.is_file():
            raise RuntimeError(f"The managed FFmpeg installation is missing {name}.")
        _run([str(candidate), "-version"])

    os.environ["NOVATAG_FFMPEG_BIN"] = str(ffmpeg_bin)
    with tempfile.TemporaryDirectory(prefix="nova-tag-pyinstaller-") as work_dir:
        _run(
            [
                sys.executable,
                "-m",
                "PyInstaller",
                "--clean",
                "--noconfirm",
                "--distpath",
                str(output_directory),
                "--workpath",
                work_dir,
                str(ROOT / "NovaTag.spec"),
            ]
        )

    if not executable.is_file():
        raise RuntimeError("PyInstaller did not produce dist/NovaTag.exe.")

    runtime_data = output_directory / "RuntimeData"
    startup_error = runtime_data / "startup-error.log"
    if startup_error.exists():
        startup_error.unlink()

    process = subprocess.Popen(  # noqa: S603 - executable is built from this pinned project.
        [str(executable)], cwd=output_directory
    )
    try:
        lidarr_script = runtime_data / "Lidarr Custom Script.bat"
        deadline = time.monotonic() + 60
        while process.poll() is None and not lidarr_script.is_file():
            if startup_error.is_file():
                raise RuntimeError(
                    "NovaTag.exe reported a startup error: "
                    + startup_error.read_text(encoding="utf-8", errors="replace")
                )
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    "NovaTag.exe did not finish first-run setup within 60 seconds."
                )
            time.sleep(0.5)
        return_code = process.poll()
        if return_code is not None:
            raise RuntimeError(
                f"NovaTag.exe exited during GUI startup with code {return_code}."
            )
        if not runtime_data.is_dir() or not lidarr_script.is_file():
            raise RuntimeError(
                "The first launch did not prepare RuntimeData and the Lidarr launcher."
            )
        executables = list(output_directory.rglob("*.exe"))
        if executables != [executable]:
            raise RuntimeError(
                "The portable distribution must contain exactly one executable: "
                + ", ".join(
                    str(path.relative_to(output_directory)) for path in executables
                )
            )
    finally:
        _stop_process_tree(process)

    persistence_marker = runtime_data / "portable-persistence-smoke-test.txt"
    persistence_marker.write_text(
        "Nova Tag portable state persisted.", encoding="utf-8"
    )
    lidarr_script_before_restart = lidarr_script.read_bytes()
    second_process = subprocess.Popen(  # noqa: S603 - executable is built from this pinned project.
        [str(executable)], cwd=output_directory
    )
    try:
        deadline = time.monotonic() + 15
        while second_process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.5)
        if second_process.poll() is not None:
            raise RuntimeError("NovaTag.exe did not remain open on its second launch.")
        if persistence_marker.read_text(encoding="utf-8") != (
            "Nova Tag portable state persisted."
        ):
            raise RuntimeError("Portable application data did not survive relaunch.")
        if lidarr_script.read_bytes() != lidarr_script_before_restart:
            raise RuntimeError(
                "The persistent Lidarr launcher changed unexpectedly on relaunch."
            )
    finally:
        _stop_process_tree(second_process)
        persistence_marker.unlink(missing_ok=True)

    lidarr_environment = os.environ.copy()
    lidarr_environment["LIDARR_EVENTTYPE"] = "Test"
    lidarr_test = subprocess.run(  # noqa: S603 - fixed packaged executable and test event arguments.
        [str(executable), "--lidarr-event"],
        cwd=output_directory,
        env=lidarr_environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if lidarr_test.returncode != 0:
        raise RuntimeError(
            "The packaged Lidarr test event failed with exit code "
            f"{lidarr_test.returncode}. Output: {lidarr_test.stdout} {lidarr_test.stderr}"
        )
    integration_log = runtime_data / "lidarr-integration.log"
    if (
        not integration_log.is_file()
        or "script test succeeded"
        not in integration_log.read_text(encoding="utf-8", errors="replace").casefold()
    ):
        raise RuntimeError(
            "The packaged executable did not complete its Lidarr test event."
        )

    api_key = "nova-tag-portable-smoke-test-key"

    class LidarrSmokeTestHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/api/v1/system/status":
                self.send_error(404)
                return
            if self.headers.get("X-Api-Key") != api_key:
                self.send_error(401)
                return
            payload = json.dumps(
                {"version": "0.0.0", "instanceName": "Nova Tag portable smoke test"}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, _format: str, *_args: object) -> None:
            return

    lidarr_server = ThreadingHTTPServer(("127.0.0.1", 0), LidarrSmokeTestHandler)
    lidarr_thread = threading.Thread(target=lidarr_server.serve_forever, daemon=True)
    lidarr_thread.start()
    try:
        with tempfile.TemporaryDirectory(prefix="nova-tag-lidarr-smoke-") as temp_dir:
            config_directory = Path(temp_dir) / "Lidarr"
            config_directory.mkdir()
            (config_directory / "config.xml").write_text(
                "<Config>"
                f"<Port>{lidarr_server.server_port}</Port>"
                f"<ApiKey>{api_key}</ApiKey>"
                "</Config>",
                encoding="utf-8",
            )
            lidarr_environment = os.environ.copy()
            lidarr_environment["PROGRAMDATA"] = temp_dir
            connection_test = subprocess.run(  # noqa: S603 - fixed packaged executable and self-test arguments.
                [str(executable), "--lidarr-self-test"],
                cwd=output_directory,
                env=lidarr_environment,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if connection_test.returncode != 0:
                raise RuntimeError(
                    "The packaged Lidarr API connection test failed: "
                    f"{connection_test.stdout} {connection_test.stderr}"
                )
    finally:
        lidarr_server.shutdown()
        lidarr_thread.join(timeout=5)
        lidarr_server.server_close()

    (output_directory / "PORTABLE-README.txt").write_text(
        "Nova Tag | Enhanced Apple Music Tagging\\n\\n"
        "NovaTag.exe is the Nova Tag application itself. Open it to start Nova Tag.\\n"
        "No separate Python, uv, or FFmpeg installation is required.\\n"
        "FFmpeg and FFprobe are bundled inside NovaTag.exe and unpacked only as runtime support files.\\n"
        "Settings, logs, processing state and the Lidarr integration launcher are stored in RuntimeData beside NovaTag.exe.\\n"
        "Keep the application folder in a location where your Windows user can write files.\\n",
        encoding="utf-8",
    )
    print(f"One-file portable application built successfully: {executable}")


if __name__ == "__main__":
    main()
