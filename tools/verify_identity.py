"""Verify the current checkout uses only the NovaTag project identity."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LEGACY_TOKEN = "ap" + "it"


def main() -> None:
    tracked = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    ).stdout.split(b"\0")
    paths = [ROOT / item.decode("utf-8") for item in tracked if item]
    leftovers: list[str] = []
    for path in paths:
        relative = path.relative_to(ROOT).as_posix()
        if LEGACY_TOKEN in relative.casefold():
            leftovers.append(f"path: {relative}")
            continue
        if not path.is_file():
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if LEGACY_TOKEN in content.casefold():
            lines = [
                str(number)
                for number, line in enumerate(content.splitlines(), start=1)
                if LEGACY_TOKEN in line.casefold()
            ]
            leftovers.append(f"content: {relative}:{','.join(lines)}")
    if leftovers:
        print("Legacy project identity remains:")
        print("\n".join(leftovers))
        raise SystemExit(1)
    if not (ROOT / "src" / "novatag").is_dir():
        raise SystemExit("Expected src/novatag package directory is missing.")
    if (ROOT / "src" / LEGACY_TOKEN).exists():
        raise SystemExit("Legacy source package directory still exists.")
    print(f"Identity check passed across {len(paths)} tracked files.")


if __name__ == "__main__":
    main()
