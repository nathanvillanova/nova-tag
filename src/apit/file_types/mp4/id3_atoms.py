"""Read and clean ID3v2 lyrics embedded in MP4 ID32 boxes."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from mutagen.id3 import ID3, ID3NoHeaderError
from mutagen.mp4 import Atoms

_ID32_PREFIX_SIZE = 6
_ID3_HEADER_SIZE = 10


def _read_id3_tag(payload: bytes) -> ID3 | None:
    if len(payload) < _ID32_PREFIX_SIZE + _ID3_HEADER_SIZE:
        return None
    try:
        return ID3(fileobj=BytesIO(payload[_ID32_PREFIX_SIZE:]))
    except ID3NoHeaderError:
        return None


def _unsynced_lyrics_keys(tag: ID3) -> set[str]:
    return {
        frame.HashKey
        for frame in tag.getall("TXXX")
        if frame.desc.casefold() in {"lyrics", "unsyncedlyrics"}
    }


def _has_unsynced_lyrics(tag: ID3) -> bool:
    return bool(tag.getall("USLT") or _unsynced_lyrics_keys(tag))


def has_id32_unsynced_lyrics(path: Path) -> bool:
    """Return whether any embedded ID32 tag still contains unsynchronised lyrics."""
    with path.open("rb") as file:
        atoms = Atoms(file)
        for root in atoms.atoms:
            for atom in root.findall(b"ID32", recursive=True):
                ok, payload = atom.read(file)
                if not ok:
                    raise ValueError("Truncated MP4 ID32 metadata atom.")
                tag = _read_id3_tag(payload)
                if tag is not None and _has_unsynced_lyrics(tag):
                    return True
    return False


def _synchsafe_size(size: int) -> bytes:
    if size < 0 or size > 0x0FFFFFFF:
        raise ValueError("ID3 tag size is outside the supported synchsafe range.")
    return bytes(
        (
            (size >> 21) & 0x7F,
            (size >> 14) & 0x7F,
            (size >> 7) & 0x7F,
            size & 0x7F,
        )
    )


def remove_id32_unsynced_lyrics(path: Path) -> int:
    """Remove plain lyrics frames while preserving other ID3 frames and atom sizes."""
    removed = 0
    with path.open("r+b") as file:
        atoms = Atoms(file)
        id32_atoms = [
            atom
            for root in atoms.atoms
            for atom in root.findall(b"ID32", recursive=True)
        ]
        for atom in id32_atoms:
            ok, payload = atom.read(file)
            if not ok:
                raise ValueError("Truncated MP4 ID32 metadata atom.")
            tag = _read_id3_tag(payload)
            if tag is None or not _has_unsynced_lyrics(tag):
                continue

            tag.delall("USLT")
            for key in _unsynced_lyrics_keys(tag):
                tag.delall(key)
            output = BytesIO()
            version = 3 if tag.version[0] == 3 else 4
            tag.save(
                output,
                v1=0,
                v2_version=version,
                padding=lambda info: 0,
            )
            cleaned = bytearray(output.getvalue())
            original_tag_size = len(payload) - _ID32_PREFIX_SIZE
            if len(cleaned) > original_tag_size:
                raise ValueError(
                    "Cannot safely remove ID32 lyrics without resizing the MP4 atom."
                )
            cleaned.extend(bytes(original_tag_size - len(cleaned)))
            cleaned[6:10] = _synchsafe_size(original_tag_size - _ID3_HEADER_SIZE)

            payload_offset = atom.offset + atom.length - atom.datalength
            file.seek(payload_offset + _ID32_PREFIX_SIZE)
            file.write(cleaned)
            removed += 1

        if removed:
            file.flush()
    return removed
