"""Windows Task Scheduler bridge for Lidarr-triggered GUI wake-ups."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys


TASK_NAME = "NovaTagProcessLidarrImport"
TASK_PATH = f"\\{TASK_NAME}"


def default_lidarr_script_path() -> Path:
    """Use a stable, space-free ProgramData location independent of app install path."""
    program_data = Path(os.environ.get("PROGRAMDATA", r"C:\\ProgramData"))
    target = program_data / "NovaTagLidarr" / "LidarrCustomScript.bat"
    if " " in str(target):
        raise RuntimeError(
            "The Windows ProgramData path contains spaces; Lidarr's batch launcher "
            "must be staged in a path without spaces."
        )
    return target


def prepare_lidarr_custom_script(
    source_path: str | Path,
    target_path: str | Path,
    *,
    runner=subprocess.run,
    platform_name: str | None = None,
) -> Path:
    """Copy the wake script to a space-free path readable by Lidarr LocalService."""
    platform_name = os.name if platform_name is None else platform_name
    if platform_name != "nt":
        raise RuntimeError(
            "Lidarr Custom Script preparation is supported on Windows only."
        )

    source = Path(source_path).resolve()
    target = Path(target_path).resolve()
    if not source.is_file():
        raise RuntimeError(f"Nova Tag's bundled Lidarr launcher is missing: {source}")
    if " " in str(target):
        raise RuntimeError(
            "Lidarr's Windows batch launcher does not quote script paths. "
            "The managed launcher must be stored in a path without spaces."
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    import shutil

    shutil.copyfile(source, target)

    windows_directory = Path(os.environ.get("WINDIR", r"C:\Windows"))
    icacls = str(windows_directory / "System32" / "icacls.exe")
    result = runner(
        [
            icacls,
            str(target.parent),
            "/grant",
            "*S-1-5-19:(OI)(CI)(RX)",
            "/T",
            "/C",
        ],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        target.unlink(missing_ok=True)
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            "Nova Tag could not grant Lidarr LocalService read/execute access "
            "to its dedicated launcher folder."
            + (f" Windows reported: {detail}" if detail else "")
        )
    return target


def _task_action() -> tuple[str, str, str]:
    executable = str(Path(sys.executable).resolve())
    if getattr(sys, "frozen", False):
        arguments = "--lidarr-wake"
        working_directory = str(Path(executable).parent)
    else:
        project_root = str(Path(__file__).resolve().parents[2])
        arguments = "-m novatag.gui --lidarr-wake"
        working_directory = project_root
    return executable, arguments, working_directory


def build_task_registration_script(
    executable: str,
    arguments: str,
    working_directory: str,
) -> str:
    """Build a PowerShell script that creates a user-session task with a narrow ACL."""
    values = (executable, arguments, working_directory)
    if any("\x00" in value for value in values):
        raise ValueError("Task Scheduler values cannot contain NUL characters.")
    # Values are base64 encoded so paths and arguments never become PowerShell syntax.
    import base64

    encoded = [
        base64.b64encode(value.encode("utf-8")).decode("ascii") for value in values
    ]
    return f"""
$ErrorActionPreference = 'Stop'
$exe = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded[0]}'))
$taskArgs = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded[1]}'))
$cwd = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded[2]}'))
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$sid = $identity.User.Value
$action = New-ScheduledTaskAction -Execute $exe -Argument $taskArgs -WorkingDirectory $cwd
$principal = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable
Register-ScheduledTask -TaskName '{TASK_NAME}' -TaskPath '\\' -Action $action -Principal $principal -Settings $settings -Force | Out-Null
$service = New-Object -ComObject 'Schedule.Service'
$service.Connect()
$task = $service.GetFolder('\\').GetTask('{TASK_NAME}')
$sddl = 'D:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;GRGX;;;LS)(A;;FA;;;' + $sid + ')'
$task.SetSecurityDescriptor($sddl, 0)
""".strip()


def install_lidarr_wake_task(
    *,
    runner=subprocess.run,
    platform_name: str | None = None,
) -> str:
    """Register a visible, current-user task and allow LocalService to trigger only it."""
    platform_name = os.name if platform_name is None else platform_name
    if platform_name != "nt":
        raise RuntimeError(
            "Automatic Lidarr wake-up tasks are supported on Windows only."
        )
    executable, arguments, working_directory = _task_action()
    script = build_task_registration_script(executable, arguments, working_directory)
    import base64

    encoded_script = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    result = runner(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            encoded_script,
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            "Nova Tag could not register its Windows wake-up task."
            + (f" Windows reported: {detail}" if detail else "")
        )
    return (
        f"Windows task {TASK_PATH} is registered for the current user's logged-in "
        "session. Lidarr LocalService has permission to trigger this task only."
    )


def remove_lidarr_wake_task(
    *,
    runner=subprocess.run,
    platform_name: str | None = None,
) -> str:
    """Remove only Nova Tag's own scheduled wake task."""
    platform_name = os.name if platform_name is None else platform_name
    if platform_name != "nt":
        raise RuntimeError("Lidarr wake-up tasks are supported on Windows only.")
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "Unregister-ScheduledTask -TaskName '"
        + TASK_NAME
        + "' -TaskPath '\\' -Confirm:$false -ErrorAction SilentlyContinue"
    )
    import base64

    encoded_script = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    result = runner(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            encoded_script,
        ],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            "Nova Tag could not remove its Windows wake-up task."
            + (f" Windows reported: {detail}" if detail else "")
        )
    return f"Nova Tag's Windows wake-up task {TASK_PATH} was removed."


def trigger_lidarr_wake_task(
    *,
    runner=subprocess.run,
    platform_name: str | None = None,
) -> None:
    """Ask Task Scheduler to launch or wake Nova Tag in the interactive user session."""
    platform_name = os.name if platform_name is None else platform_name
    if platform_name != "nt":
        raise RuntimeError("Lidarr wake-up tasks are supported on Windows only.")
    result = runner(
        ["schtasks.exe", "/run", "/tn", TASK_PATH],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            "Lidarr could not trigger Nova Tag's scheduled task."
            + (f" Windows reported: {detail}" if detail else "")
        )
