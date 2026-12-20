"""Validation and exact comparison for bootstrap stage artifacts."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import stat
import struct


_FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_PE_MACHINE_AMD64 = 0x8664
_PE32_PLUS_MAGIC = 0x20B
_PE_SIGNATURE = b"PE\0\0"
_CHUNK_SIZE = 1024 * 1024


def _is_reparse_point(info: os.stat_result) -> bool:
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & _FILE_ATTRIBUTE_REPARSE_POINT)


def _lstat(path: Path) -> os.stat_result:
    try:
        return path.lstat()
    except OSError as error:
        detail = error.strerror or str(error)
        raise ValueError(f"{path}: cannot access path ({detail})") from error


def _kind(path: Path) -> str:
    info = _lstat(path)
    if stat.S_ISLNK(info.st_mode) or _is_reparse_point(info):
        raise ValueError(f"{path}: symbolic links and reparse points are not supported")
    if stat.S_ISDIR(info.st_mode):
        return "directory"
    if stat.S_ISREG(info.st_mode):
        return "file"
    raise ValueError(f"{path}: expected a regular file or directory")


def plain(path: Path) -> None:
    """Require *path* to name a regular file, not a link or reparse point."""
    path = Path(path)
    info = _lstat(path)
    if stat.S_ISLNK(info.st_mode) or _is_reparse_point(info):
        raise ValueError(f"{path}: symbolic links and reparse points are not allowed")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"{path}: expected a regular file")


def _read_at(file, offset: int, count: int, path: Path, what: str) -> bytes:
    file.seek(offset)
    data = file.read(count)
    if len(data) != count:
        raise ValueError(f"{path}: malformed Windows PE: truncated {what}")
    return data


def executable(path: Path) -> None:
    """Require a structurally valid x64 Windows PE executable.

    Managed executables use the same PE headers, so an x64 managed compiler
    such as a csc fixture is accepted without special-casing its contents.
    """
    path = Path(path)
    plain(path)

    try:
        with path.open("rb") as file:
            file.seek(0, os.SEEK_END)
            size = file.tell()
            file.seek(0)
            magic = file.read(4)
            if magic == b"\x7fELF":
                raise ValueError(f"{path}: ELF executable is not a Windows PE")
            if magic[:2] != b"MZ":
                raise ValueError(f"{path}: not a Windows PE executable (missing MZ header)")

            if size < 64:
                raise ValueError(f"{path}: malformed Windows PE: truncated DOS header")
            dos_header = _read_at(file, 0, 64, path, "DOS header")
            pe_offset = struct.unpack_from("<I", dos_header, 0x3C)[0]
            if pe_offset < 64 or pe_offset > size - 24:
                raise ValueError(f"{path}: malformed Windows PE: invalid PE header offset {pe_offset}")

            signature = _read_at(file, pe_offset, 4, path, "PE signature")
            if signature != _PE_SIGNATURE:
                raise ValueError(f"{path}: malformed Windows PE: missing PE signature")
            coff = _read_at(file, pe_offset + 4, 20, path, "COFF header")
            machine, section_count, _, _, _, optional_size, characteristics = struct.unpack(
                "<HHIIIHH", coff
            )
            if machine != _PE_MACHINE_AMD64:
                raise ValueError(
                    f"{path}: Windows PE machine 0x{machine:04x} is not x64 "
                    f"(expected 0x{_PE_MACHINE_AMD64:04x})"
                )
            if characteristics & 0x2000:
                raise ValueError(f"{path}: Windows PE is marked as a DLL, not an executable")
            if not characteristics & 0x0002:
                raise ValueError(f"{path}: malformed Windows PE: COFF header is not an executable image")
            if section_count == 0 or section_count > 96:
                raise ValueError(f"{path}: malformed Windows PE: invalid section count {section_count}")
            if optional_size < 112:
                raise ValueError(
                    f"{path}: malformed Windows PE: optional header is too short ({optional_size} bytes)"
                )

            optional_offset = pe_offset + 24
            if optional_offset > size - optional_size:
                raise ValueError(f"{path}: malformed Windows PE: truncated optional header")
            optional = _read_at(file, optional_offset, optional_size, path, "optional header")
            optional_magic = struct.unpack_from("<H", optional, 0)[0]
            if optional_magic != _PE32_PLUS_MAGIC:
                raise ValueError(
                    f"{path}: Windows PE optional-header magic 0x{optional_magic:04x} is not x64 PE32+"
                )

            # PE32+ has a 112-byte fixed optional header followed by 8-byte
            # data-directory entries. Reject directory counts that point past
            # the declared optional-header size.
            directory_count = struct.unpack_from("<I", optional, 108)[0]
            available_directories = (optional_size - 112) // 8
            if directory_count > available_directories:
                raise ValueError(
                    f"{path}: malformed Windows PE: {directory_count} data directories exceed "
                    f"the {available_directories} entries in the optional header"
                )

            section_table = optional_offset + optional_size
            section_table_end = section_table + section_count * 40
            if section_table_end > size:
                raise ValueError(f"{path}: malformed Windows PE: truncated section table")
            size_of_headers = struct.unpack_from("<I", optional, 60)[0]
            if size_of_headers < section_table_end or size_of_headers > size:
                raise ValueError(
                    f"{path}: malformed Windows PE: invalid SizeOfHeaders {size_of_headers}"
                )

            for index in range(section_count):
                section = _read_at(file, section_table + index * 40, 40, path, "section header")
                raw_size, raw_offset = struct.unpack_from("<II", section, 16)
                if raw_size and (raw_offset < size_of_headers or raw_offset > size - raw_size):
                    raise ValueError(
                        f"{path}: malformed Windows PE: section {index} raw range "
                        f"({raw_offset}, {raw_size}) is outside the file"
                    )
    except OSError as error:
        detail = error.strerror or str(error)
        raise ValueError(f"{path}: cannot read executable ({detail})") from error


def digest(path: Path) -> str:
    """Return the lowercase SHA-256 digest of a regular file."""
    path = Path(path)
    plain(path)
    result = hashlib.sha256()
    try:
        with path.open("rb") as file:
            while chunk := file.read(_CHUNK_SIZE):
                result.update(chunk)
    except OSError as error:
        detail = error.strerror or str(error)
        raise ValueError(f"{path}: cannot read file for SHA-256 ({detail})") from error
    return result.hexdigest()


def _children(path: Path) -> dict[str, Path]:
    try:
        return {child.name: child for child in path.iterdir()}
    except OSError as error:
        detail = error.strerror or str(error)
        raise ValueError(f"{path}: cannot list directory ({detail})") from error


def _compare_files(left: Path, right: Path) -> None:
    offset = 0
    try:
        with left.open("rb") as left_file, right.open("rb") as right_file:
            while True:
                left_chunk = left_file.read(_CHUNK_SIZE)
                right_chunk = right_file.read(_CHUNK_SIZE)
                if left_chunk != right_chunk:
                    common = min(len(left_chunk), len(right_chunk))
                    for index in range(common):
                        if left_chunk[index] != right_chunk[index]:
                            raise ValueError(
                                f"file contents differ: {left} and {right}; "
                                f"first differing byte at offset {offset + index}"
                            )
                    raise ValueError(
                        f"file contents differ: {left} and {right}; "
                        f"one file ends at byte offset {offset + common}"
                    )
                if not left_chunk:
                    return
                offset += len(left_chunk)
    except OSError as error:
        detail = error.strerror or str(error)
        raise ValueError(f"cannot compare files {left} and {right} ({detail})") from error


def _compare_nodes(left: Path, right: Path) -> None:
    left_kind = _kind(left)
    right_kind = _kind(right)
    if left_kind != right_kind:
        raise ValueError(
            f"tree entries differ: {left} is a {left_kind}, while {right} is a {right_kind}"
        )

    if left_kind == "file":
        _compare_files(left, right)
        return

    left_children = _children(left)
    right_children = _children(right)
    left_names = set(left_children)
    right_names = set(right_children)
    for name in sorted(left_names - right_names):
        raise ValueError(f"tree entries differ: only in {left}: {name}")
    for name in sorted(right_names - left_names):
        raise ValueError(f"tree entries differ: only in {right}: {name}")
    for name in sorted(left_names):
        _compare_nodes(left_children[name], right_children[name])


def compare(left: Path, right: Path) -> None:
    """Require two files or directory trees to have identical names and bytes.

    Comparison is recursive and binary. It does not change either input.
    Symbolic links and reparse points are rejected so traversal cannot escape
    the supplied tree.
    """
    _compare_nodes(Path(left), Path(right))
