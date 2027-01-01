from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD_PACKAGE = ROOT / "src" / "apit"
NEW_PACKAGE = ROOT / "src" / "novatag"


def run(*args: str) -> None:
    subprocess.run(args, cwd=ROOT, check=True)


def main() -> None:
    if not OLD_PACKAGE.is_dir() or NEW_PACKAGE.exists():
        raise SystemExit("Expected the original package directory and no renamed package.")

    OLD_PACKAGE.rename(NEW_PACKAGE)
    tracked = subprocess.check_output(
        ["git", "ls-files", "-z"], cwd=ROOT
    ).decode("utf-8").split(chr(0))

    for relative in filter(None, tracked):
        path = ROOT / relative
        if not path.is_file():
            continue
        try:
            original = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        updated = re.sub("apit", "novatag", original, flags=re.IGNORECASE)
        updated = updated.replace(
            "https://github.com/wschott/novatag",
            "https://github.com/nathanvillanova/nova-tag",
        )
        if updated != original:
            path.write_text(updated, encoding="utf-8", newline="")

    # The package directory has already moved, so Git's index still lists its
    # former paths. Rewrite every file at its new location explicitly.
    for path in NEW_PACKAGE.rglob("*"):
        if not path.is_file():
            continue
        try:
            original = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        updated = re.sub("apit", "novatag", original, flags=re.IGNORECASE)
        if updated != original:
            path.write_text(updated, encoding="utf-8", newline="")

    run("uv", "lock")
    run("uv", "sync", "--locked", "--group", "dev")

    # Remove this one-use migration mechanism so the finished project contains
    # only the Nova Tag identity and no migration scaffolding.
    (ROOT / "tools" / "rename_identity_once.py").unlink()
    (ROOT / ".github" / "workflows" / "rename-identity-once.yml").unlink()

    run("git", "config", "user.name", "github-actions[bot]")
    run("git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    run("git", "add", "-A")
    run("git", "commit", "-m", "Rename application package and identity to NovaTag")
    run("git", "push", "origin", "HEAD:main")


if __name__ == "__main__":
    main()
