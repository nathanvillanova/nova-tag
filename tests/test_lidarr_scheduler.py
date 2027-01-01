from types import SimpleNamespace

import pytest

from novatag import lidarr_scheduler


def test_lidarr_launcher_uses_stable_programdata_path(monkeypatch):
    monkeypatch.setenv("PROGRAMDATA", r"C:/ProgramData")

    target = lidarr_scheduler.default_lidarr_script_path()

    assert target.parts[-2:] == ("NovaTagLidarr", "LidarrCustomScript.bat")
    assert " " not in str(target)


def test_lidarr_launcher_rejects_programdata_path_with_spaces(monkeypatch):
    monkeypatch.setenv("PROGRAMDATA", r"C:/Program Data")

    with pytest.raises(RuntimeError, match="contains spaces"):
        lidarr_scheduler.default_lidarr_script_path()


def test_task_registration_script_grants_localservice_only_task_execution():
    script = lidarr_scheduler.build_task_registration_script(
        r"C:\Nova Tag\python.exe",
        "-m novatag.gui --lidarr-wake",
        r"C:\Nova Tag",
    )

    assert "New-ScheduledTaskPrincipal" in script
    assert "LogonType Interactive" in script
    assert "New-ScheduledTaskTrigger" not in script
    assert "GRGX;;;LS" in script
    assert "SetSecurityDescriptor" in script
    assert "C:\\Nova Tag" not in script


def test_task_registration_fails_outside_windows():
    with pytest.raises(RuntimeError, match="Windows only"):
        lidarr_scheduler.install_lidarr_wake_task(platform_name="posix")


def test_task_registration_reports_windows_failure():
    def runner(*_args, **_kwargs):
        return SimpleNamespace(returncode=1, stderr="access denied", stdout="")

    with pytest.raises(RuntimeError, match="access denied"):
        lidarr_scheduler.install_lidarr_wake_task(
            runner=runner,
            platform_name="nt",
        )


def test_trigger_uses_exact_task_name():
    captured = {}

    def runner(args, **kwargs):
        captured["args"] = args
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    lidarr_scheduler.trigger_lidarr_wake_task(
        runner=runner,
        platform_name="nt",
    )

    assert captured["args"] == [
        "schtasks.exe",
        "/run",
        "/tn",
        r"\NovaTagProcessLidarrImport",
    ]


def test_remove_task_uses_only_nova_tag_task_name():
    captured = {}

    def runner(args, **kwargs):
        captured["args"] = args
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    message = lidarr_scheduler.remove_lidarr_wake_task(
        runner=runner,
        platform_name="nt",
    )

    import base64

    script = base64.b64decode(captured["args"][-1]).decode("utf-16le")
    assert "Nova Tag" in message
    assert "Unregister-ScheduledTask" in script
    assert "NovaTagProcessLidarrImport" in script


def test_prepare_lidarr_custom_script_copies_to_space_free_path_and_grants_read_only_access(
    tmp_path,
):
    source_dir = tmp_path / "Nova Tag"
    source_dir.mkdir()
    source = source_dir / "Lidarr Custom Script.bat"
    source.write_text("@echo off\r\nexit /b 0\r\n", encoding="ascii")
    target = tmp_path / "NovaTagLidarr" / "LidarrCustomScript.bat"
    captured = {}

    def runner(args, **kwargs):
        captured["args"] = args
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    result = lidarr_scheduler.prepare_lidarr_custom_script(
        source,
        target,
        runner=runner,
        platform_name="nt",
    )

    assert result == target.resolve()
    assert result.read_text(encoding="ascii") == source.read_text(encoding="ascii")
    assert captured["args"][1] == str(target.parent.resolve())
    assert "*S-1-5-19:(OI)(CI)(RX)" in captured["args"]
    assert "/T" in captured["args"]


def test_prepare_lidarr_custom_script_rejects_spaces_in_service_path(tmp_path):
    source = tmp_path / "launcher.bat"
    source.write_text("@echo off\r\nexit /b 0\r\n", encoding="ascii")
    target = tmp_path / "Folder With Spaces" / "NovaTag" / "launcher.bat"

    with pytest.raises(RuntimeError, match="does not quote script paths"):
        lidarr_scheduler.prepare_lidarr_custom_script(
            source,
            target,
            runner=lambda *_args, **_kwargs: None,
            platform_name="nt",
        )
