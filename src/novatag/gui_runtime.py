"""Runtime setup helpers for the standalone graphical interface."""

from __future__ import annotations

import os
from pathlib import Path
import sys
from collections.abc import MutableMapping


def configure_portable_data_directory(
    *,
    executable: str | Path | None = None,
    environ: MutableMapping[str, str] | None = None,
    frozen: bool | None = None,
) -> Path | None:
    """Store application data beside a frozen portable executable."""
    environment = os.environ if environ is None else environ
    is_frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if not is_frozen:
        return None
    data_directory = (
        Path(executable if executable is not None else sys.executable).resolve().parent
        / "RuntimeData"
    )
    environment.setdefault("novatag_DATA_DIR", str(data_directory))
    result = Path(environment["novatag_DATA_DIR"]).expanduser()
    result.mkdir(parents=True, exist_ok=True)
    return result


def ensure_portable_lidarr_script(
    *,
    data_directory: str | Path,
    resource_directory: str | Path,
) -> Path:
    """Copy the bundled Lidarr launcher into persistent, writable app data."""
    source = Path(resource_directory) / "Lidarr Custom Script.bat"
    if not source.is_file():
        raise FileNotFoundError(
            f"The bundled Lidarr integration script is missing: {source}"
        )
    destination_directory = Path(data_directory)
    destination_directory.mkdir(parents=True, exist_ok=True)
    destination = destination_directory / "Lidarr Custom Script.bat"
    source_bytes = source.read_bytes()
    if not destination.is_file() or destination.read_bytes() != source_bytes:
        temporary = destination.with_name(destination.name + ".tmp")
        try:
            temporary.write_bytes(source_bytes)
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
    return destination


def configure_tcl_tk_environment(
    *,
    base_prefix: str | Path | None = None,
    environ: MutableMapping[str, str] | None = None,
) -> None:
    """Locate the Tcl/Tk scripts shipped with Python before importing tkinter.

    Python installations on Windows do not all place these scripts in the
    same directory. Prefer valid explicit environment settings, then discover
    a matching Tcl/Tk pair beneath the active Python base prefix.
    """
    environment = os.environ if environ is None else environ
    configured_tcl = environment.get("TCL_LIBRARY")
    configured_tk = environment.get("TK_LIBRARY")
    if (
        configured_tcl
        and configured_tk
        and (Path(configured_tcl) / "init.tcl").is_file()
        and (Path(configured_tk) / "tk.tcl").is_file()
    ):
        return
    if base_prefix is not None:
        search_roots = [Path(base_prefix)]
    elif getattr(sys, "frozen", False):
        search_roots = []
        extraction_root = getattr(sys, "_MEIPASS", None)
        if extraction_root:
            search_roots.append(Path(extraction_root))
        search_roots.append(Path(sys.executable).resolve().parent)
        search_roots.append(Path(sys.base_prefix))
    else:
        search_roots = [Path(sys.base_prefix)]
    search_roots = list(dict.fromkeys(search_roots))

    for root in search_roots:
        tcl_roots = (root / "tcl", root / "_tcl_data")
        tk_roots = (root / "tcl", root / "_tk_data")
        for tcl_root in tcl_roots:
            tcl_candidates = sorted(
                path.parent for path in tcl_root.glob("tcl*/init.tcl") if path.is_file()
            )
            for tk_root in tk_roots:
                tk_candidates = {
                    path.parent.name.removeprefix("tk"): path.parent
                    for path in tk_root.glob("tk*/tk.tcl")
                    if path.is_file()
                }
                for tcl_path in tcl_candidates:
                    version = tcl_path.name.removeprefix("tcl")
                    tk_path = tk_candidates.get(version)
                    if tk_path is not None:
                        environment["TCL_LIBRARY"] = str(tcl_path)
                        environment["TK_LIBRARY"] = str(tk_path)
                        return
    raise RuntimeError(
        "Nova Tagger could not locate the Tcl/Tk files required by its Windows "
        "interface. Repair or reinstall Python 3.12+ with the Tcl/Tk and IDLE "
        "optional feature enabled, then launch Nova Tagger again. "
        "Python base directories checked: "
        + ", ".join(str(root) for root in search_roots)
    )
