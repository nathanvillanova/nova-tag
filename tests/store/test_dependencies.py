import subprocess

from novatag.store import dependencies as deps


def test_registry_contains_ffmpeg_and_python_packages():
    keys = {item.key for item in deps.REGISTRY}
    assert {"python", "ffmpeg", "ffprobe", "mutagen", "rich"} <= keys


def test_python_runtime_check_reports_active_runtime():
    spec = next(item for item in deps.REGISTRY if item.key == "python")
    result = deps.check_dependency(spec)
    assert result.version == deps.platform.python_version()
    assert result.location == deps.sys.executable


def test_missing_executable(monkeypatch):
    monkeypatch.setattr(deps, "resolve_executable", lambda _name: None)
    spec = next(item for item in deps.REGISTRY if item.key == "ffmpeg")
    result = deps.check_dependency(spec)
    assert result.status is deps.DependencyStatus.MISSING


def test_available_executable(monkeypatch):
    monkeypatch.setattr(deps, "resolve_executable", lambda _name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(
        deps.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 0, "ffmpeg version 6.1.2", ""
        ),
    )
    spec = next(item for item in deps.REGISTRY if item.key == "ffmpeg")
    result = deps.check_dependency(spec)
    assert result.status is deps.DependencyStatus.AVAILABLE
    assert result.version == "6.1.2"


def test_old_version_is_not_available(monkeypatch):
    monkeypatch.setattr(deps, "resolve_executable", lambda _name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(
        deps.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 0, "ffmpeg version 2.8.0", ""
        ),
    )
    spec = next(item for item in deps.REGISTRY if item.key == "ffmpeg")
    result = deps.check_dependency(spec)
    assert result.status is deps.DependencyStatus.MISSING


def test_frozen_app_discovers_embedded_dependency_roots(monkeypatch, tmp_path):
    executable_dir = tmp_path / "portable"
    extraction_dir = tmp_path / "_MEI12345"
    executable_dir.mkdir()
    extraction_dir.mkdir()
    monkeypatch.setattr(deps.sys, "frozen", True, raising=False)
    monkeypatch.setattr(deps.sys, "executable", str(executable_dir / "NovaTag.exe"))
    monkeypatch.setattr(deps.sys, "_MEIPASS", str(extraction_dir), raising=False)
    assert deps.bundled_dependency_directories() == (
        extraction_dir / "Dependencies",
        executable_dir / "Dependencies",
    )


def test_bundled_executable_precedes_user_managed_and_path(monkeypatch, tmp_path):
    bundled = tmp_path / "bundle" / "Dependencies" / "ffmpeg" / "bin"
    managed = tmp_path / "user" / "Dependencies" / "ffmpeg" / "bin"
    bundled.mkdir(parents=True)
    managed.mkdir(parents=True)
    bundled_exe = bundled / ("ffmpeg.exe" if deps.os.name == "nt" else "ffmpeg")
    managed_exe = managed / bundled_exe.name
    bundled_exe.write_text("bundled")
    managed_exe.write_text("user managed")
    monkeypatch.setattr(
        deps, "bundled_dependency_directories", lambda: (bundled.parents[1],)
    )
    monkeypatch.setattr(deps, "dependency_directory", lambda: managed.parents[1])
    monkeypatch.setattr(deps.shutil, "which", lambda _name: "/usr/bin/ffmpeg")
    assert deps.resolve_executable("ffmpeg") == str(bundled_exe)


def test_managed_executable_precedes_path(monkeypatch, tmp_path):
    bin_dir = tmp_path / "ffmpeg" / "bin"
    bin_dir.mkdir(parents=True)
    exe = bin_dir / ("ffmpeg.exe" if deps.os.name == "nt" else "ffmpeg")
    exe.write_text("test")
    monkeypatch.setattr(deps, "dependency_directory", lambda: tmp_path)
    monkeypatch.setattr(deps.shutil, "which", lambda _name: "/usr/bin/ffmpeg")
    assert deps.resolve_executable("ffmpeg") == str(exe)


def test_installer_requires_windows(monkeypatch):
    monkeypatch.setattr(deps.os, "name", "posix")
    try:
        deps.install_ffmpeg_windows(confirm=lambda _message: True)
    except RuntimeError as exc:
        assert "Windows only" in str(exc)
    else:
        raise AssertionError("Expected unsupported-platform error")


def test_app_data_directory_uses_shared_override(monkeypatch, tmp_path):
    monkeypatch.setenv("novatag_DATA_DIR", str(tmp_path / "shared"))
    assert deps.app_data_directory() == tmp_path / "shared"
    assert deps.dependency_directory() == tmp_path / "shared" / "Dependencies"
