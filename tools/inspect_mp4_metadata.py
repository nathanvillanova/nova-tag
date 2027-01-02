"""Read-only diagnostic for MP4 metadata container locations and values."""

from __future__ import annotations

import argparse
from pathlib import Path

from mutagen.mp4 import MP4

from novatag.file_types.mp4.atom_inspection import read_item_list_container_info
from novatag.file_types.mp4.atom_inspection import read_item_list_text_values
from novatag.file_types.mp4.id3_atoms import has_id32_unsynced_lyrics


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect MP4 metadata containers without modifying the file."
    )
    parser.add_argument("file", type=Path, help="Path to one M4A file")
    args = parser.parse_args()
    path = args.file

    if not path.is_file() or path.suffix.casefold() != ".m4a":
        parser.error("Provide the path to an existing .m4a file.")

    print(f"File: {path.name}")
    file_stat = path.stat()
    print(
        "File identity: "
        f"device={file_stat.st_dev}; file_id={file_stat.st_ino}; "
        f"size={file_stat.st_size}; modified_ns={file_stat.st_mtime_ns}"
    )
    print("\nMP4 ItemList containers (read directly from the file):")
    try:
        containers = read_item_list_container_info(path)
        for index, container in enumerate(containers, start=1):
            print(f"  Container {index}:")
            print(f"    Path: {container['path']}")
            print(f"    Handler: {container['handler'] or '(none)'}")
            print(f"    Items: {container['items']!r}")
            print(f"    Text values: {container['text_values']!r}")
    except Exception as error:
        print(f"  Could not inspect ItemList containers: {error}")
        return 1

    print("\nSerialized text values found across all ItemList containers:")
    raw_values = read_item_list_text_values(path)
    interesting = {
        "\xa9nam",
        "\xa9ART",
        "\xa9alb",
        "aART",
        "\xa9day",
        "\xa9gen",
        "----:com.apple.iTunes:ARTISTS",
        "----:com.apple.iTunes:ALBUMARTISTS",
        "----:com.apple.iTunes:ORIGINALDATE",
        "----:com.apple.iTunes:ORIGINALYEAR",
        "----:com.apple.iTunes:UNSYNCEDLYRICS",
    }
    for key, values in raw_values.items():
        if key in interesting or key.casefold().endswith(":unsyncedlyrics"):
            print(f"  {key}: {values!r}")

    print("\nMutagen's selected metadata view:")
    tags = MP4(path).tags or {}
    for key in (
        "\xa9nam",
        "\xa9ART",
        "\xa9alb",
        "aART",
        "\xa9day",
        "\xa9gen",
        "----:com.apple.iTunes:ARTISTS",
        "----:com.apple.iTunes:ALBUMARTISTS",
        "----:com.apple.iTunes:ORIGINALDATE",
        "----:com.apple.iTunes:ORIGINALYEAR",
    ):
        if key in tags:
            print(f"  {key}: {tags[key]!r}")

    print(f"\nID32 unsynchronised lyrics present: {has_id32_unsynced_lyrics(path)}")
    print("\nRead-only inspection complete. No file was changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
