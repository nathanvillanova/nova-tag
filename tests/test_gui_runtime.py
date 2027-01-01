import sys

from apit.gui_runtime import (
    configure_portable_data_directory,
    configure_tcl_tk_environment,
)


def test_frozen_app_uses_runtime_data_beside_executable(tmp_path):
    environment = {}
    executable = tmp_path / "NovaTag.exe"
    result = configure_portable_data_directory(
        executable=executable, environ=environment, frozen=True
    )
    expected = tmp_path / "RuntimeData"
    assert result == expected
    assert environment["APIT_DATA_DIR"] == str(expected)


def test_portable_data_directory_preserves_explicit_override(tmp_path):
    custom = tmp_path / "custom-data"
    environment = {"APIT_DATA_DIR": str(custom)}
    result = configure_portable_data_directory(
        executable=tmp_path / "NovaTag.exe", environ=environment, frozen=True
    )
    assert result == custom
    assert environment["APIT_DATA_DIR"] == str(custom)


def test_source_mode_does_not_change_data_directory():
    environment = {}
    assert configure_portable_data_directory(environ=environment, frozen=False) is None
    assert environment == {}


def test_discovers_matching_tcl_and_tk_directories(tmp_path):
    tcl = tmp_path / "tcl" / "tcl8.6"
    tk = tmp_path / "tcl" / "tk8.6"
    tcl.mkdir(parents=True)
    tk.mkdir(parents=True)
    (tcl / "init.tcl").write_text("# Tcl")
    (tk / "tk.tcl").write_text("# Tk")
    environment = {}

    configure_tcl_tk_environment(base_prefix=tmp_path, environ=environment)

    assert environment == {
        "TCL_LIBRARY": str(tcl),
        "TK_LIBRARY": str(tk),
    }


def test_discovers_tcl_tk_inside_frozen_application(monkeypatch, tmp_path):
    extraction_root = tmp_path / "_MEI12345"
    tcl = extraction_root / "tcl" / "tcl8.6"
    tk = extraction_root / "tcl" / "tk8.6"
    tcl.mkdir(parents=True)
    tk.mkdir(parents=True)
    (tcl / "init.tcl").write_text("# Tcl")
    (tk / "tk.tcl").write_text("# Tk")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(extraction_root), raising=False)
    environment = {}

    configure_tcl_tk_environment(environ=environment)

    assert environment == {
        "TCL_LIBRARY": str(tcl),
        "TK_LIBRARY": str(tk),
    }


def test_discovers_pyinstaller_separate_tcl_tk_data_roots(monkeypatch, tmp_path):
    extraction_root = tmp_path / "_MEI12345"
    tcl = extraction_root / "_tcl_data" / "tcl8.6"
    tk = extraction_root / "_tk_data" / "tk8.6"
    tcl.mkdir(parents=True)
    tk.mkdir(parents=True)
    (tcl / "init.tcl").write_text("# Tcl")
    (tk / "tk.tcl").write_text("# Tk")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(extraction_root), raising=False)
    environment = {}

    configure_tcl_tk_environment(environ=environment)

    assert environment == {
        "TCL_LIBRARY": str(tcl),
        "TK_LIBRARY": str(tk),
    }


def test_keeps_valid_explicit_tcl_tk_paths(tmp_path):
    tcl = tmp_path / "custom-tcl"
    tk = tmp_path / "custom-tk"
    tcl.mkdir()
    tk.mkdir()
    (tcl / "init.tcl").write_text("# Tcl")
    (tk / "tk.tcl").write_text("# Tk")
    environment = {"TCL_LIBRARY": str(tcl), "TK_LIBRARY": str(tk)}

    configure_tcl_tk_environment(base_prefix=tmp_path / "unused", environ=environment)

    assert environment["TCL_LIBRARY"] == str(tcl)
    assert environment["TK_LIBRARY"] == str(tk)


def test_reports_actionable_error_when_tcl_tk_are_missing(tmp_path):
    try:
        configure_tcl_tk_environment(base_prefix=tmp_path, environ={})
    except RuntimeError as error:
        assert "Tcl/Tk" in str(error)
        assert "Repair or reinstall Python" in str(error)
    else:
        raise AssertionError("Expected missing Tcl/Tk to be reported")


def test_frozen_app_creates_portable_data_directory(tmp_path):
    environment = {}
    result = configure_portable_data_directory(
        executable=tmp_path / "NovaTag.exe", environ=environment, frozen=True
    )
    assert result == tmp_path / "RuntimeData"
    assert result.is_dir()


def test_portable_lidarr_script_is_persisted_and_updated(tmp_path):
    from apit.gui_runtime import ensure_portable_lidarr_script

    resources = tmp_path / "resources"
    data = tmp_path / "RuntimeData"
    resources.mkdir()
    source = resources / "Lidarr Custom Script.bat"
    source.write_bytes(b"@echo off\\r\\necho first\\r\\n")

    result = ensure_portable_lidarr_script(
        data_directory=data, resource_directory=resources
    )
    assert result == data / "Lidarr Custom Script.bat"
    assert result.read_bytes() == source.read_bytes()

    source.write_bytes(b"@echo off\\r\\necho updated\\r\\n")
    ensure_portable_lidarr_script(
        data_directory=data, resource_directory=resources
    )
    assert result.read_bytes() == source.read_bytes()


def test_frozen_app_creates_portable_data_directory(tmp_path):
    environment = {}
    result = configure_portable_data_directory(
        executable=tmp_path / "NovaTag.exe", environ=environment, frozen=True
    )
    assert result == tmp_path / "RuntimeData"
    assert result.is_dir()


def test_portable_lidarr_script_is_persisted_and_updated(tmp_path):
    from apit.gui_runtime import ensure_portable_lidarr_script

    resources = tmp_path / "resources"
    data = tmp_path / "RuntimeData"
    resources.mkdir()
    source = resources / "Lidarr Custom Script.bat"
    source.write_bytes(b"@echo off\\r\\necho first\\r\\n")

    result = ensure_portable_lidarr_script(
        data_directory=data, resource_directory=resources
    )
    assert result == data / "Lidarr Custom Script.bat"
    assert result.read_bytes() == source.read_bytes()

    source.write_bytes(b"@echo off\\r\\necho updated\\r\\n")
    ensure_portable_lidarr_script(
        data_directory=data, resource_directory=resources
    )
    assert result.read_bytes() == source.read_bytes()
