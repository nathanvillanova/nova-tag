import subprocess

from novatag import process


def test_run_hidden_disables_console_window_on_windows(monkeypatch):
    captured = {}

    def fake_run(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(args[0], 0)

    monkeypatch.setattr(process.os, "name", "nt")
    monkeypatch.setattr(
        process.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False
    )
    monkeypatch.setattr(process.subprocess, "run", fake_run)

    result = process.run_hidden(["ffmpeg", "-version"], capture_output=True, text=True)

    assert result.returncode == 0
    assert captured["kwargs"]["creationflags"] == 0x08000000
    assert captured["kwargs"]["capture_output"] is True
    assert captured["kwargs"]["text"] is True


def test_run_hidden_preserves_explicit_creation_flags(monkeypatch):
    captured = {}

    def fake_run(*args, **kwargs):
        captured.update(kwargs)
        return subprocess.CompletedProcess(args[0], 0)

    monkeypatch.setattr(process.os, "name", "nt")
    monkeypatch.setattr(
        process.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False
    )
    monkeypatch.setattr(process.subprocess, "run", fake_run)

    process.run_hidden(["tool"], creationflags=0x00000010)

    assert captured["creationflags"] == 0x00000010


def test_run_hidden_cancellable_terminates_running_process():
    import sys
    import threading
    import time

    cancel_event = threading.Event()
    timer = threading.Timer(0.2, cancel_event.set)
    timer.start()
    started = time.monotonic()
    try:
        try:
            process.run_hidden_cancellable(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                cancel_event=cancel_event,
                capture_output=True,
                text=True,
            )
        except InterruptedError as error:
            assert "cancelled" in str(error).casefold()
        else:
            raise AssertionError("Expected the child process to be cancelled")
    finally:
        timer.cancel()

    assert time.monotonic() - started < 5
