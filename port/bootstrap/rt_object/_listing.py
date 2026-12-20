"""Cross-check Object::to_file's redundant directory against the eager read.

See backend/object/src/stored/{listing,waiting}.rt, cli/src/stored.rt,
and encoding/src/{keys,paged}.rt. All positions in Cursor are absolute.
"""

from collections.abc import Iterable
from dataclasses import replace
from struct import iter_unpack

from ._records import read_symbol
from ._wire import Cursor, checksum
from .model import Block, Contents, Object, SymbolKind, child_id


def _targets(block: Block) -> tuple[int, ...]:
    # directory.rt keeps first occurrences, excluding runtime and marker symbols.
    return tuple(dict.fromkeys(
        ref.target.item_id
        for d in block.definitions
        for ref in d.relocations or d.pointers
        if ref.target.item_id is not None
    ))


def _crossings(obj: Object) -> set[int]:
    # foreign/src/crossing.rt: Crossing::is_in examines only the first run.
    ids = set()
    for d in obj.statics:
        if d.contents is Contents.CONSTANT and d.runs and len(d.runs[0].data) >= 8:
            function = int.from_bytes(d.runs[0].data[:8], "little")
            if child_id(function, b"extern-crossing") == d.symbol.item_id:
                ids.add(d.symbol.item_id)
    return ids


def _buckets(rows: list[tuple[int, int, int]]) -> Iterable[int]:
    words = len(rows) // 8 + 1
    count = words * 2 - 1
    pos = 0
    for bucket in range(count + 1):
        while pos < len(rows) and ((rows[pos][0] >> 32) * count >> 32) < bucket:
            pos += 1
        if bucket % 2:
            yield low | (pos << 32)
        else:
            low = pos


def _column(head: Cursor, name: str, expected: Iterable[int], count: int) -> None:
    raw = head.words()
    start = head.pos - len(raw)
    if len(raw) != 8 * count:
        head.fail(f"wrong {name} length", start - 4)
    for i, ((value,), want) in enumerate(zip(iter_unpack("<Q", raw), expected, strict=True)):
        if value != want:
            head.fail(f"wrong {name} entry", start + i * 8)


def _place(obj: Object, block: Block) -> tuple[int, int, int]:
    return block.file_offset - obj.blocks_offset, block.length, block.checksum


def _directory(obj: Object, pages: Cursor, head: Cursor) -> tuple[Block, ...]:
    rows, loose, marked, ends = [], [], [], []
    crossings = _crossings(obj)
    statics = [d.symbol.item_id for d in obj.statics]
    gathered = {item: [] for item in statics}
    start = page = pages.pos
    for block in obj.blocks:
        targets = _targets(block)
        place = len(ends) // 2 * 128 + (pages.pos - page) // 8
        for word in (3 + len(targets), *_place(obj, block), *targets):
            if pages.u64() != word:
                pages.fail("record disagrees with block", pages.pos - 8)
        # Records never split. A long last record may push a page past 128 words.
        if pages.pos - page >= 1024 or pages.pos == pages.end:
            ends.extend(((pages.pos - start) // 8, checksum(pages.data[page:pages.pos])))
            page = pages.pos

        first = block.definitions[0].declaration
        item = first.symbol.item_id
        if item is None:
            loose.append(place)
            continue
        bits = sum(1 << d.symbol.kind for d in block.definitions)
        rows.append((item, (bits << 32) | place, first.sum))
        if item in gathered:
            gathered[item].extend(targets)
        if item in crossings and bits & (1 << SymbolKind.STATIC):
            marked.append(block)
    pages.finish()

    rows.sort(key=lambda row: row[0])  # Stable for repeated keys.
    _column(head, "keys", (row[0] for row in rows), len(rows))
    _column(head, "buckets", _buckets(rows), len(rows) // 8 + 1)
    _column(head, "rows", (row[1] for row in rows), len(rows))
    _column(head, "extras", (row[2] for row in rows), len(rows))
    _column(head, "pages", ends, len(ends))
    if head.compact() != len(loose) or any(head.u32() != p for p in loose):
        head.fail("wrong loose records")
    if head.compact() != len(marked):
        head.fail("wrong marked count")
    for block in marked:
        if (head.u64(), head.u64(), head.u64()) != _place(obj, block):
            head.fail("wrong marked block", head.pos - 24)

    waiting = {}
    for item, targets in gathered.items():
        needs, has_copy = [], False
        for target in targets:
            if child_id(target, b"declares it") == item:
                has_copy = True
            elif target != item:
                needs.append(target)
        if has_copy:
            waiting[item] = needs
    if head.compact() != sum(item in waiting for item in statics):
        head.fail("wrong waiting count")
    for item in statics:
        if item in waiting:
            needs = waiting[item]
            if (head.u64() != item or head.compact() != len(needs)
                    or any(head.u64() != target for target in needs)):
                head.fail("wrong waiting record")
    return tuple(marked)


def validate_listing(data: memoryview, obj: Object, head_start: int) -> Object:
    start = obj.listing_offset
    assert start is not None
    end = len(data) - 24
    head = Cursor(data, head_start, end, "listing").checked(end - head_start, "listing head")
    pages = Cursor(data, start, head_start, "listing records")
    # declare_all copies just the declaration payloads, without a list count.
    for d in obj.imports:
        raw = data[d.file_offset:d.end_offset]
        if pages.take(len(raw)) != raw:
            pages.fail("listing import differs from index", pages.pos - len(raw))
    declared = pages.pos - start
    marked = _directory(obj, pages, head)
    if head.compact() != len(obj.imports):
        head.fail("wrong import count")
    offset = 0
    for d in obj.imports:
        stop = offset + d.end_offset - d.file_offset
        if (read_symbol(head) != d.symbol or head.u64() != d.sum
                or head.u32() != offset or head.u32() != stop):
            head.fail("inconsistent stored import")
        offset = stop
    if head.u64() != start - obj.blocks_offset or head.u32() != declared:
        head.fail("inconsistent listing offsets")
    head.finish()
    return replace(obj, marked=marked)
