"""Eager reader for cli/src/disk.rt and backend/object/src/file.rt."""

import re
from pathlib import Path
from struct import iter_unpack

from ._listing import validate_listing
from ._records import read_block, read_declaration
from ._wire import Cursor
from .model import Header, Object


def _length_at(data: memoryview, end: int, section: str) -> int:
    footer = Cursor(data, end - 12, end, section)
    return footer.checked(12, section).u32()


def _front(data: memoryview, start: int, end: int, header: Header | None,
           listing: int | None) -> Object:
    length = _length_at(data, end, "index footer")
    index_start = end - 12 - length
    blocks = Cursor(data, start, index_start, "blocks")
    index = Cursor(data, index_start, end - 12, "index").checked(length, "index")
    imports = tuple(read_declaration(index) for _ in index.count(7))
    lengths = index.words()
    checksums = index.words()
    if len(lengths) != len(checksums):
        index.fail("block count disagrees with checksums")
    index.finish()
    found = []
    for i, (size,) in enumerate(iter_unpack("<Q", lengths)):
        expected = int.from_bytes(checksums[i * 8:i * 8 + 8], "little")
        found.append(read_block(blocks, size, expected, i))
    blocks.finish()
    return Object(header, tuple(found), imports, start, index_start, listing)


def parse_chunks(data: bytes) -> Object:
    """Read only Object::to_chunks, with no CLI header, limits or listing."""
    return _front(memoryview(data), 0, len(data), None, None)


def _header(c: Cursor, compiler: str | None, depth: int | None) -> Header:
    # bazel/hash_sources.sh and the Windows generator both use 16 hex digits.
    line = bytes(c.take(len(b"rattle 0123456789abcdef object\n")))
    match = re.fullmatch(rb"rattle ([0-9a-f]{16}) object\n", line)
    if not match:
        c.fail("invalid rattle object header", 0)
    stamp = match[1].decode("ascii")
    if compiler is not None and compiler != stamp:
        c.fail("wrong compiler stamp", 7)
    versions = c.checked(c.u64(), "versions")
    own = tuple((versions.name(), versions.u64()) for _ in versions.count(9))
    used = tuple((versions.name(), versions.u64()) for _ in versions.count(9))
    versions.finish()
    actual = c.checked(12, "limits").u32()
    if depth is not None and depth != actual:
        c.fail("wrong max_type_depth", c.pos - 12)
    return Header(stamp, own, used, actual)


def parse_object(data: bytes, *, compiler: str | None = None,
                 max_type_depth: int | None = None) -> Object:
    """Read a complete CLI .object. Optional expectations pin build compatibility."""
    view = memoryview(data)
    c = Cursor(view, 0, len(view), "header")
    header = _header(c, compiler, max_type_depth)
    head_length = _length_at(view, c.end - 12, "listing head footer")
    whole = _length_at(view, c.end, "listing footer")
    listing = c.end - 24 - whole
    if listing < c.pos + 12 or head_length > whole:
        c.fail("invalid listing lengths", c.end - 24)
    obj = _front(view, c.pos, listing, header, listing)
    return validate_listing(view, obj, c.end - 24 - head_length)


def read_object(path: str | Path, *, compiler: str | None = None,
                max_type_depth: int | None = None) -> Object:
    """Read a complete .object file from disk."""
    return parse_object(Path(path).read_bytes(), compiler=compiler,
                        max_type_depth=max_type_depth)
