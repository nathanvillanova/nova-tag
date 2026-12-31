"""Helpers for launching child processes without flashing console windows."""

from __future__ import annotations

import os
import subprocess
from typing import Any


def run_hidden(*popenargs: Any, **kwargs: Any) -> subprocess.CompletedProcess:
    """Run a child process without opening a console window on Windows.

    Captured stdout/stderr remain available to the caller, so GUI operations can
    report diagnostics in the application log instead of spawning console windows.
    Explicit creation flags supplied by a caller are preserved.
    """
    if os.name == "nt":
        kwargs.setdefault("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return subprocess.run(*popenargs, **kwargs)  # noqa: S603 - argument arrays are passed without a shell.


def run_hidden_cancellable(
    *popenargs: Any,
    cancel_event,
    poll_interval: float = 0.2,
    **kwargs: Any,
) -> subprocess.CompletedProcess:
    """Run a child process while allowing a GUI cancellation event to stop it."""

    if poll_interval <= 0:
        raise ValueError("Process cancellation poll interval must be positive.")
    if cancel_event.is_set():
        raise InterruptedError("Process was cancelled before it started.")

    check = bool(kwargs.pop("check", False))
    capture_output = bool(kwargs.pop("capture_output", False))
    if capture_output:
        kwargs.setdefault("stdout", subprocess.PIPE)
        kwargs.setdefault("stderr", subprocess.PIPE)
    if os.name == "nt":
        kwargs.setdefault("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0))

    if not popenargs:
        raise ValueError("A command is required to start a process.")
    process = subprocess.Popen(*popenargs, **kwargs)  # noqa: S603 - argument arrays are passed without a shell.
    while True:
        try:
            stdout, stderr = process.communicate(timeout=poll_interval)
            break
        except subprocess.TimeoutExpired:
            if not cancel_event.is_set():
                continue
            process.terminate()
            try:
                stdout, stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                stdout, stderr = process.communicate()
            raise InterruptedError("Process was cancelled by the user.")

    completed = subprocess.CompletedProcess(
        popenargs[0],
        process.returncode,
        stdout,
        stderr,
    )
    if check and completed.returncode:
        raise subprocess.CalledProcessError(
            completed.returncode,
            completed.args,
            output=completed.stdout,
            stderr=completed.stderr,
        )
    return completed
