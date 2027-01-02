"""Independent reader for serialized MP4 ItemList atoms.

The parser walks movie- and track-level metadata containers inside `moov`.
Large audio/video `mdat` payloads are skipped by seeking.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import struct
from typing import BinaryIO


class Mp4AtomError(ValueError):
    """Raised when an MP4 metadata atom is malformed or truncated."""


_TEXT_ITEM_NAMES = {
    b"\xa9nam",
    b"\xa9ART",
    b"\xa9alb",
    b"aART",
    b"\xa9day",
    b"\xa9gen",
    b"cprt",
    b"\xa9lyr",
}


def _atoms(
    data: bytes, start: int = 0, end: int | None = None
) -> Iterator[tuple[bytes, bytes]]:
    limit = len(data) if end is None else end
    offset = start
    while offset < limit:
        if limit - offset < 8:
            raise Mp4AtomError("Truncated MP4 atom header.")
        size = struct.unpack_from(">I", data, offset)[0]
        name = data[offset + 4 : offset + 8]
        header_size = 8
        if size == 1:
            if limit - offset < 16:
                raise Mp4AtomError("Truncated extended MP4 atom header.")
            size = struct.unpack_from(">Q", data, offset + 8)[0]
            header_size = 16
        elif size == 0:
            size = limit - offset
        if size < header_size or offset + size > limit:
            raise Mp4AtomError(f"Invalid size for MP4 atom {name!r}.")
        yield name, data[offset + header_size : offset + size]
        offset += size


def _read_atom_header(
    file: BinaryIO, offset: int, file_size: int
) -> tuple[bytes, int, int]:
    file.seek(offset)
    header = file.read(8)
    if len(header) != 8:
        raise Mp4AtomError("Truncated top-level MP4 atom header.")
    size = struct.unpack_from(">I", header)[0]
    name = header[4:8]
    header_size = 8
    if size == 1:
        extended = file.read(8)
        if len(extended) != 8:
            raise Mp4AtomError("Truncated extended MP4 atom header.")
        size = struct.unpack(">Q", extended)[0]
        header_size = 16
    elif size == 0:
        size = file_size - offset
    if size < header_size or offset + size > file_size:
        raise Mp4AtomError(f"Invalid size for top-level MP4 atom {name!r}.")
    return name, offset + header_size, size - header_size


_CONTAINER_ATOMS = {
    b"moov",
    b"trak",
    b"mdia",
    b"minf",
    b"stbl",
    b"udta",
    b"edts",
    b"dinf",
    b"mvex",
    b"moof",
    b"traf",
    b"mfra",
}


def _collect_item_list_details(
    payload: bytes, parent_path: tuple[bytes, ...] = ()
) -> list[tuple[tuple[bytes, ...], bytes | None, bytes]]:
    """Walk known MP4 containers and retain each ItemList's path and handler."""
    found: list[tuple[tuple[bytes, ...], bytes | None, bytes]] = []
    for name, child_payload in _atoms(payload):
        child_path = (*parent_path, name)
        if name == b"meta":
            if len(child_payload) < 4:
                raise Mp4AtomError("Truncated MP4 meta full-box header.")
            # The meta box has a four-byte FullBox version/flags prefix.
            meta_children = list(_atoms(child_payload, 4))
            handler = next(
                (
                    handler_payload[8:12]
                    for child_name, handler_payload in meta_children
                    if child_name == b"hdlr" and len(handler_payload) >= 12
                ),
                None,
            )
            for child_name, item_payload in meta_children:
                if child_name == b"ilst":
                    found.append(((*child_path, b"ilst"), handler, item_payload))
                elif child_name in _CONTAINER_ATOMS:
                    found.extend(
                        _collect_item_list_details(
                            item_payload, (*child_path, child_name)
                        )
                    )
        elif name in _CONTAINER_ATOMS:
            found.extend(_collect_item_list_details(child_payload, child_path))
    return found


def _read_item_list_details(
    path: Path,
) -> list[tuple[tuple[bytes, ...], bytes | None, bytes]]:
    """Return ItemLists with their metadata-container paths and handler types."""
    file_path = Path(path)
    file_size = file_path.stat().st_size
    item_lists: list[tuple[tuple[bytes, ...], bytes | None, bytes]] = []
    found_moov = False

    with file_path.open("rb") as file:
        offset = 0
        while offset < file_size:
            name, payload_offset, payload_size = _read_atom_header(
                file, offset, file_size
            )
            if name == b"moov":
                found_moov = True
                file.seek(payload_offset)
                moov_payload = file.read(payload_size)
                if len(moov_payload) != payload_size:
                    raise Mp4AtomError("Truncated MP4 moov atom.")
                item_lists.extend(_collect_item_list_details(moov_payload, (b"moov",)))
            offset = payload_offset + payload_size

    if not found_moov:
        raise Mp4AtomError("MP4 moov atom was not found.")
    if not item_lists:
        raise Mp4AtomError("MP4 ItemList metadata atom was not found.")
    return item_lists


def _read_item_lists(path: Path) -> list[bytes]:
    return [item_list for _, _, item_list in _read_item_list_details(path)]


def _item_list_data_atoms(
    item_list: bytes,
) -> dict[str, list[list[tuple[int, bytes]]]]:
    """Read data atoms from one ItemList while preserving multi-value entries."""
    result: dict[str, list[list[tuple[int, bytes]]]] = {}
    for item_name, item_payload in _atoms(item_list):
        mean = ""
        name = ""
        data_values: list[tuple[int, bytes]] = []
        for child_name, child_payload in _atoms(item_payload):
            if child_name in {b"mean", b"name"}:
                if len(child_payload) < 4:
                    raise Mp4AtomError("Truncated MP4 freeform metadata field.")
                text = child_payload[4:].decode("utf-8").rstrip(chr(0))
                if child_name == b"mean":
                    mean = text
                else:
                    name = text
            elif child_name == b"data":
                if len(child_payload) < 8:
                    raise Mp4AtomError("Truncated MP4 data atom.")
                data_type = struct.unpack_from(">I", child_payload)[0] & 0x00FFFFFF
                data_values.append((data_type, child_payload[8:]))

        if item_name == b"----":
            if not mean or not name:
                continue
            key = f"----:{mean}:{name}"
        else:
            key = item_name.decode("latin-1")
        if data_values:
            result.setdefault(key, []).append(data_values)
    return result


def _item_list_text_values(item_list: bytes) -> dict[str, list[str]]:
    """Decode readable text values from one ItemList."""
    result: dict[str, list[str]] = {}
    for key, atoms in _item_list_data_atoms(item_list).items():
        if not (key.startswith("----:") or key.encode("latin-1") in _TEXT_ITEM_NAMES):
            continue
        for atom_values in atoms:
            for data_type, payload in atom_values:
                if data_type not in (0, 1, 2):
                    continue
                try:
                    value = _decode_text(payload, data_type)
                except UnicodeDecodeError:
                    continue
                result.setdefault(key, []).append(value)
    return result


def read_item_list_container_info(path: Path) -> list[dict[str, object]]:
    """Describe each ItemList's path, handler, item names, and text values."""
    result: list[dict[str, object]] = []
    for atom_path, handler, item_list in _read_item_list_details(path):
        result.append(
            {
                "path": "/".join(name.decode("latin-1") for name in atom_path),
                "handler": handler.decode("ascii", errors="replace")
                if handler is not None
                else None,
                "items": [name.decode("latin-1") for name, _ in _atoms(item_list)],
                "text_values": _item_list_text_values(item_list),
            }
        )
    return result


def read_item_list_data_atoms(
    path: Path,
) -> dict[str, list[list[tuple[int, bytes]]]]:
    """Return all ItemList atoms, including duplicate metadata containers."""
    result: dict[str, list[list[tuple[int, bytes]]]] = {}
    for item_list in _read_item_lists(path):
        for key, values in _item_list_data_atoms(item_list).items():
            result.setdefault(key, []).extend(values)
    return result


def read_item_list_data_values(path: Path) -> dict[str, list[tuple[int, bytes]]]:
    """Return flattened ItemList data entries while preserving their raw payloads."""
    atoms = read_item_list_data_atoms(path)
    return {
        key: [entry for atom_values in atom_values_list for entry in atom_values]
        for key, atom_values_list in atoms.items()
    }


def _decode_text(data: bytes, data_type: int) -> str:
    if data_type == 2:
        return data.decode("utf-16-be").rstrip(chr(0))
    if data_type in (0, 1):
        return data.decode("utf-8").rstrip(chr(0))
    raise Mp4AtomError(f"Unsupported MP4 text data type: {data_type}.")


def read_item_list_text_values(path: Path) -> dict[str, list[str]]:
    """Read each individual UTF-8/UTF-16 text data entry from the MP4 ItemList."""
    raw_values = read_item_list_data_values(path)
    result: dict[str, list[str]] = {}
    for key, entries in raw_values.items():
        is_text_atom = (
            key.startswith("----:") or key.encode("latin-1") in _TEXT_ITEM_NAMES
        )
        if not is_text_atom:
            continue
        for data_type, payload in entries:
            if data_type not in (0, 1, 2):
                continue
            try:
                value = _decode_text(payload, data_type)
            except UnicodeDecodeError:
                continue
            result.setdefault(key, []).append(value)
    return result
