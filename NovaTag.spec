"""One-file Windows portable Nova Tag application."""
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, copy_metadata

ROOT = Path(SPECPATH)
ffmpeg_bin = Path(os.environ["NOVATAG_FFMPEG_BIN"])
if not ffmpeg_bin.is_dir():
    raise RuntimeError(f"Bundled FFmpeg directory is missing: {ffmpeg_bin}")

datas = [
    *copy_metadata("novatag"),
    *copy_metadata("mutagen"),
    *copy_metadata("rich"),
    (str(ROOT / "Lidarr Custom Script.bat"), "."),
]
datas.extend(
    (str(path), "Dependencies/ffmpeg/bin")
    for path in sorted(ffmpeg_bin.iterdir())
    if path.is_file()
)
hiddenimports = (
    collect_submodules("novatag")
    + collect_submodules("mutagen")
    + collect_submodules("rich")
)

a = Analysis(
    [str(ROOT / "src" / "novatag" / "gui.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "coverage"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="NovaTag",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)
