"""Plan a Windows stage-zero image from RattleMini survey output.

The survey is deliberately the source of item hashes and serialized Item
terms.  This module handles placement only: it does not compile Rattle code or
write a PE/COFF object.  ``Layout.places_term`` is an AnTT expression that can
be used as a ``RattleMini.Item.Places`` value.  ``Layout.batches`` are in the
descending-offset order consumed by the Windows COFF writer.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Iterable, Mapping, Sequence
import re


PAGE_SIZE = 4096
MAIN_OFFSET = 32
MAX_IMAGE_SIZE = 1 << 31  # The COFF reader uses a signed 31-bit image offset.
# Directory.mix uses this modulus for non-runtime Items.  Runtime Items use a
# separate 32-bit-derived key and are smaller, but survey hashes can be near
# 10**18 (and function IDs can be much larger still).
MAX_HASH = 10**18 + 2
DEFAULT_BATCH_SIZE = 128

# Extra imports used by Layout.places_term when the standard bootstrap
# ``imports`` header is already present. That header supplies entry,
# no_entries, at, some, none and the serialized Item constructors. Add
# ``Places`` to the RattleMini.Item import if declaring a typed binding.
ANTT_IMPORTS = (
    "from RattleMini.Linker.Directory use hash, search_entries, same_item",
    "from std.Bool use true, false",
)

FIXED_ROUTINES: tuple[tuple[str, int], ...] = (
    ("Overflow", 0),
    ("Panic", 2),
    ("MapPages", 4),
    ("UnmapPages", 9),
    ("RemapPages", 14),
    ("Wait", 19),
    ("Wake", 24),
)

_RUNTIME_NUMBERS = {
    "Start": 0,
    "Overflow": 1,
    "MapPages": 2,
    "UnmapPages": 3,
    "Spawn": 4,
    "Wait": 5,
    "Wake": 6,
    "Copy": 7,
    "Settings": 8,
    "IgnoreAction": 9,
    "Panic": 10,
    "Fill": 11,
    "Compare": 12,
    "RemapPages": 13,
    "Remainder": 14,
}

_ROW_KINDS = {"code", "constant", "data", "zeros", "stub", "missing", "local"}
_SYSTEM_CALL_RE = re.compile(r"^routine_item \(R\.SystemCall ([0-9]+)\)$")
_RUNTIME_TABLE_RE = re.compile(r"^routine_item \(R\.Table ([0-9]+)\)$")
_ROUTINE_RE = re.compile(r"^routine_item R\.([A-Za-z][A-Za-z0-9_]*)$")
_STATIC_RE = re.compile(r"^static_item ([0-9]+)$")
_LOCAL_RE = re.compile(r"^local_item ([0-9]+)$")
_FUNCTION_RE = re.compile(r"^(function_item|descriptor_item) \(callee ([0-9]+) (.+)\)$")
_TABLE_RE = re.compile(r"^table_item (.+)$")
_SAFE_TERM_RE = re.compile(r"^[A-Za-z0-9_ .()]+$")


class LayoutError(ValueError):
    """Survey input cannot be represented by the Windows image planner."""


@dataclass(frozen=True)
class ItemTerm:
    """The outer constructor and identity extracted from a survey Item term."""

    text: str
    category: str
    value: int | str | None = None


@dataclass(frozen=True)
class SurveyItem:
    """One ``code|constant|data|zeros|local`` row from ``survey.py``."""

    kind: str
    item_hash: int
    size: int
    align: int
    pointer_count: int
    term: ItemTerm


@dataclass(frozen=True)
class LayoutItem:
    """A codegen piece with its image-relative offset and COFF block kind."""

    item: str
    item_hash: int
    offset: int
    size: int
    align: int
    kind: str
    pe_kind: int
    pointer_count: int = 0
    writable: bool = False
    synthetic: bool = False
    reserved_size: int = 0

    @property
    def end(self) -> int:
        """End of the bytes emitted for this piece (excluding page padding)."""

        return self.offset + self.size

    @property
    def reserved_end(self) -> int:
        """End of the range reserved for this piece, including isolated pages."""

        return self.offset + (self.reserved_size or self.size)


@dataclass(frozen=True)
class LayoutBatch:
    """One bounded group of pieces, ordered high-to-low by image offset."""

    index: int
    pieces: tuple[LayoutItem, ...]

    @property
    def start(self) -> int:
        return min((piece.offset for piece in self.pieces), default=0)

    @property
    def end(self) -> int:
        return max((piece.reserved_end for piece in self.pieces), default=0)


@dataclass(frozen=True)
class Layout:
    """Deterministic Windows image placement and AnTT lookup expression."""

    main_item: str
    items: tuple[LayoutItem, ...]
    batches: tuple[LayoutBatch, ...]
    places_term: str
    offsets: Mapping[str, int]
    fixed_offsets: Mapping[str, int]
    system_calls: tuple[int, ...]
    image_size: int
    directory_depth: int

    @property
    def pieces(self) -> tuple[LayoutItem, ...]:
        """Alias emphasizing that ``items`` are emitted codegen pieces."""

        return self.items

    def offset_of(self, item: str) -> int | None:
        """Return the planned offset for a serialized Item expression."""

        try:
            key = parse_item(item).text
        except LayoutError:
            key = _canonical_term(item)
        return self.offsets.get(key)


def _canonical_term(text: str) -> str:
    return " ".join(text.split())


def _validate_term(text: str) -> str:
    canonical = _canonical_term(text)
    if not canonical or not _SAFE_TERM_RE.fullmatch(canonical):
        raise LayoutError(f"invalid AnTT Item term: {text[:120]!r}")
    depth = 0
    for char in canonical:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                raise LayoutError(f"unbalanced AnTT Item term: {canonical[:120]!r}")
    if depth:
        raise LayoutError(f"unbalanced AnTT Item term: {canonical[:120]!r}")
    return canonical


def parse_item(text: str) -> ItemTerm:
    """Validate a serialized Item term emitted by RattleMini.Survey."""

    canonical = _validate_term(text)
    match = _SYSTEM_CALL_RE.fullmatch(canonical)
    if match:
        return ItemTerm(canonical, "system_call", int(match.group(1)))
    match = _RUNTIME_TABLE_RE.fullmatch(canonical)
    if match:
        return ItemTerm(canonical, "runtime_table", int(match.group(1)))
    match = _ROUTINE_RE.fullmatch(canonical)
    if match:
        return ItemTerm(canonical, "routine", match.group(1))
    match = _STATIC_RE.fullmatch(canonical)
    if match:
        return ItemTerm(canonical, "static", int(match.group(1)))
    match = _LOCAL_RE.fullmatch(canonical)
    if match:
        return ItemTerm(canonical, "local", int(match.group(1)))
    match = _FUNCTION_RE.fullmatch(canonical)
    if match:
        # The type arguments are preserved verbatim, but must be a balanced
        # constructor-only AnTT term (checked above).
        return ItemTerm(canonical, match.group(1), int(match.group(2)))
    match = _TABLE_RE.fullmatch(canonical)
    if match:
        return ItemTerm(canonical, "table")
    raise LayoutError(f"unsupported RattleMini Item term: {canonical[:160]!r}")


def _source_lines(source: Iterable[str] | str | Path) -> list[str]:
    if isinstance(source, Path):
        content = source.read_text(encoding="utf-8")
        return content.splitlines()
    if isinstance(source, str):
        if "\n" not in source and "\r" not in source and len(source) < 240:
            try:
                candidate = Path(source)
                if candidate.is_file():
                    return candidate.read_text(encoding="utf-8").splitlines()
            except OSError:
                pass
        return source.splitlines()
    return [str(line).rstrip("\r\n") for line in source]


def _parse_uint(text: str, field: str, *, maximum: int = MAX_IMAGE_SIZE) -> int:
    if not text.isascii() or not text.isdecimal():
        raise LayoutError(f"invalid {field}: {text!r}")
    number = int(text)
    if number > maximum:
        raise LayoutError(f"{field} is oversized: {number}")
    return number


def _valid_alignment(align: int, *, maximum: int = MAX_IMAGE_SIZE) -> bool:
    return align > 0 and align <= maximum and (align & (align - 1)) == 0


def _parse_row(line: str, line_number: int) -> SurveyItem:
    fields = line.split(maxsplit=5)
    if len(fields) != 6:
        raise LayoutError(f"items row {line_number} must have 6 fields: {line[:180]!r}")
    kind, hash_text, size_text, align_text, pointer_text, item_text = fields
    if kind not in _ROW_KINDS:
        raise LayoutError(f"items row {line_number} has unknown kind {kind!r}")
    item_hash = _parse_uint(hash_text, f"items row {line_number} hash", maximum=MAX_HASH)
    size = _parse_uint(size_text, f"items row {line_number} size")
    align = _parse_uint(align_text, f"items row {line_number} alignment")
    pointer_count = _parse_uint(pointer_text, f"items row {line_number} pointer count")
    term = parse_item(item_text)
    if not _valid_alignment(align):
        raise LayoutError(f"items row {line_number} has invalid alignment {align}")
    if kind in {"stub", "missing"}:
        raise LayoutError(f"reachable {kind} item at row {line_number}: {term.text}")
    if term.category == "local" and kind != "local":
        raise LayoutError(f"local_item row {line_number} must use kind 'local'")
    if term.category != "local" and kind == "local":
        raise LayoutError(f"kind 'local' row {line_number} is not a local_item")
    if term.category == "function_item" and kind != "code":
        raise LayoutError(f"function_item row {line_number} must use kind 'code'")
    if term.category in {"descriptor_item", "table", "static"} and kind == "code":
        raise LayoutError(f"data Item row {line_number} cannot use kind 'code'")
    return SurveyItem(kind, item_hash, size, align, pointer_count, term)


def parse_items(source: Iterable[str] | str | Path) -> tuple[SurveyItem, ...]:
    """Parse and validate ``out/compiler-whole/items`` rows."""

    parsed: list[SurveyItem] = []
    for line_number, raw in enumerate(_source_lines(source), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parsed.append(_parse_row(line, line_number))
    if not parsed:
        raise LayoutError("survey items input is empty")
    return tuple(parsed)


def main_item_from_survey(source: Iterable[str] | str | Path) -> str:
    """Get the entry wrapper Item from ``SurveyMain.lines``.

    The first ``needs function_item ...`` edge is the synthetic wrapper that
    the Windows startup code must call at offset 32. It is distinct from an
    application-level main ID and may have a very large function identifier.
    A code row is also accepted for fixtures that have already selected it.
    """

    for line_number, raw in enumerate(_source_lines(source), 1):
        line = raw.strip()
        if not line or line.startswith("runtime "):
            continue
        if line.startswith("needs "):
            # SurveyMain starts with the edge to the synthetic entry wrapper;
            # survey.py emits its full code row only in the later item pass.
            candidate = parse_item(line[6:])
            if candidate.category == "function_item":
                return candidate.text
            continue
        fields = line.split(maxsplit=5)
        if len(fields) != 6 or fields[0] not in _ROW_KINDS:
            continue
        row = _parse_row(line, line_number)
        if row.kind == "code" and row.term.category == "function_item":
            return row.term.text
    raise LayoutError("SurveyMain.lines contains no function code row")


def runtime_hash(term: ItemTerm | str) -> int:
    """Compute Directory.hash for a runtime Item from the pinned upstream ABI."""

    item = parse_item(term) if isinstance(term, str) else term
    if item.category == "static" and item.value == 2001:
        # Linker.Directory.hash deliberately places the input object at key 1.
        return 1
    if item.category == "system_call":
        runtime_number = 15 + 2 * int(item.value)
        return ((16 * runtime_number + 3) % (1 << 32)) * 2
    if item.category == "runtime_table":
        runtime_number = 16 + 2 * int(item.value)
        return ((16 * runtime_number + 3) % (1 << 32)) * 2
    if item.category != "routine":
        raise LayoutError(f"no runtime Directory hash for {item.text}")
    name = str(item.value)
    try:
        runtime_number = _RUNTIME_NUMBERS[name]
    except KeyError as exc:
        raise LayoutError(f"unsupported runtime routine: {name}") from exc
    return (16 * runtime_number + 3) * 2


def _align_up(value: int, alignment: int) -> int:
    return (value + alignment - 1) & -alignment


def _reserve(
    cursor: int,
    size: int,
    alignment: int,
    *,
    max_image_size: int,
    label: str,
) -> tuple[int, int]:
    start = _align_up(cursor, alignment)
    occupied = max(size, 1)
    end = start + occupied
    if start >= max_image_size or end > max_image_size:
        raise LayoutError(f"layout exceeds image limit while placing {label}")
    return start, end


def _hash_register(
    term: str,
    item_hash: int,
    by_hash: dict[int, str],
    by_term: dict[str, int],
) -> None:
    old_term = by_hash.get(item_hash)
    if old_term is not None and old_term != term:
        raise LayoutError(f"Item hash collision {item_hash}: {old_term} and {term}")
    old_hash = by_term.get(term)
    if old_hash is not None and old_hash != item_hash:
        raise LayoutError(f"Item has inconsistent hashes: {term} ({old_hash}, {item_hash})")
    by_hash[item_hash] = term
    by_term[term] = item_hash


def _balanced_entries(items: Sequence[tuple[int, str, int]], lo: int = 0, hi: int | None = None) -> tuple[str, int]:
    """Render Directory.Entries as a height-balanced BST by item hash."""

    if hi is None:
        hi = len(items)
    if lo >= hi:
        return "no_entries", 0
    mid = (lo + hi) // 2
    left, left_depth = _balanced_entries(items, lo, mid)
    right, right_depth = _balanced_entries(items, mid + 1, hi)
    item_hash, item, offset = items[mid]
    node = f"(entry {left} {item_hash} (at ({item}) {offset}) {right})"
    return node, max(left_depth, right_depth) + 1


def _places_term(entries: Sequence[tuple[int, str, int]]) -> tuple[str, int]:
    tree, depth = _balanced_entries(entries)
    term = (
        "λ wanted. elim (search_entries (λ key _. key) (hash wanted) "
        f"{tree}) [\n"
        "  | some found ↦ elim (same_item found.item wanted) [\n"
        "      | true ↦ some found.offset\n"
        "      | false ↦ none\n"
        "    ]\n"
        "  | none ↦ none\n"
        "]"
    )
    return term, depth


def _resolve_main_item(source: str | Iterable[str] | Path) -> str:
    if isinstance(source, Path):
        return main_item_from_survey(source)
    if isinstance(source, str):
        if "\n" in source or "\r" in source:
            return main_item_from_survey(source)
        # Also accept one full SurveyMain row, which is convenient when the
        # caller has already selected the entry line from SurveyMain.lines.
        first_word = source.split(maxsplit=1)[0] if source.strip() else ""
        if first_word in _ROW_KINDS or source.startswith("needs "):
            return main_item_from_survey([source])
        # Avoid probing arbitrary Item expressions as filesystem paths unless
        # they are plausible path strings.  Survey rows are the only callers
        # that need this single-line path form.
        try:
            candidate = Path(source)
            if candidate.is_file():
                return main_item_from_survey(candidate)
        except OSError:
            pass
        canonical = _validate_term(source)
        item = parse_item(canonical)
        if item.category != "function_item":
            raise LayoutError("main_item must be a function_item")
        return canonical
    return main_item_from_survey(source)


def plan(
    item_rows: Iterable[str] | str | Path,
    runtime_required: Iterable[str] | str | Path,
    *,
    main_item: str | Iterable[str] | Path,
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_image_size: int = MAX_IMAGE_SIZE,
) -> Layout:
    """Plan output of ``survey.py`` for WinPiece code generation.

    ``main_item`` may be an Item term or the ``SurveyMain.lines`` content/path.
    Runtime functions listed below have upstream fixed addresses. Reachable
    Windows system calls get five-byte jump pieces (kind 5), while Spawn gets
    its own five-byte runtime jump (kind 7). The input page is kind 4; writable
    statics are kind 3 and locals/TLS are kind 6.
    """

    if batch_size < 1:
        raise LayoutError("batch_size must be positive")
    if max_image_size < MAIN_OFFSET + 1 or max_image_size > MAX_IMAGE_SIZE:
        raise LayoutError(f"invalid max_image_size {max_image_size}")

    rows = parse_items(item_rows)
    entry_term = _resolve_main_item(main_item)
    required_lines = _source_lines(runtime_required)
    required: set[str] = set()
    for line_number, raw in enumerate(required_lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        item = parse_item(line)
        required.add(item.text)

    by_hash: dict[int, str] = {}
    by_term: dict[str, int] = {}
    row_by_item: dict[str, SurveyItem] = {}
    for row in rows:
        old = row_by_item.get(row.term.text)
        if old is not None and old != row:
            raise LayoutError(f"conflicting survey rows for {row.term.text}")
        row_by_item[row.term.text] = row
        _hash_register(row.term.text, row.item_hash, by_hash, by_term)
        if row.term.category == "runtime_table":
            raise LayoutError(f"runtime table is unsupported on Windows: {row.term.text}")
        if row.term.category == "routine" and row.term.value not in dict(FIXED_ROUTINES) and row.term.value != "Spawn":
            raise LayoutError(f"unsupported runtime routine in items: {row.term.text}")
    # Survey's item collector deduplicates by hash.  Be tolerant of an exact
    # duplicate fixture row, but never emit the same item twice.
    rows = tuple(row_by_item.values())

    if entry_term not in row_by_item:
        raise LayoutError(f"main_item is absent from survey items: {entry_term}")
    main_row = row_by_item[entry_term]
    if main_row.kind != "code" or main_row.term.category != "function_item" or main_row.size == 0:
        raise LayoutError(f"main_item must be a nonempty function code row: {entry_term}")
    if MAIN_OFFSET % main_row.align:
        raise LayoutError(f"main_item alignment {main_row.align} does not fit fixed offset {MAIN_OFFSET}")

    offsets: dict[str, int] = {}
    fixed_offsets: dict[str, int] = {}
    for name, offset in FIXED_ROUTINES:
        term = f"routine_item R.{name}"
        item_hash = runtime_hash(term)
        _hash_register(term, item_hash, by_hash, by_term)
        offsets[term] = offset
        fixed_offsets[term] = offset

    # Include the dedicated input page whether or not the compiler had to
    # discover a data edge to it.  Its upstream key is the special hash 1.
    input_term = "static_item 2001"
    _hash_register(input_term, 1, by_hash, by_term)
    input_row = row_by_item.get(input_term)
    if input_row is not None and input_row.item_hash != 1:
        raise LayoutError("static_item 2001 must have upstream Directory hash 1")

    dynamic_calls: set[int] = set()
    spawn_needed = False
    for row in rows:
        term = row.term
        if term.category == "system_call":
            dynamic_calls.add(int(term.value))
        elif term.category == "routine" and term.value == "Spawn":
            spawn_needed = True
    for term_text in required:
        item = parse_item(term_text)
        if item.category == "system_call":
            dynamic_calls.add(int(item.value))
        elif item.category == "routine" and item.value == "Spawn":
            spawn_needed = True
        elif item.category == "routine" and item.value in dict(FIXED_ROUTINES):
            continue
        elif item.category == "static" and item.value == 2001:
            continue
        else:
            raise LayoutError(f"runtime-required item has no Windows binding: {item.text}")

    # Runtime-only pieces have no survey row, so derive their upstream hashes.
    runtime_pieces: list[tuple[str, int, int, str, int]] = []
    for call_id in sorted(dynamic_calls):
        term = f"routine_item (R.SystemCall {call_id})"
        item_hash = runtime_hash(term)
        _hash_register(term, item_hash, by_hash, by_term)
        runtime_pieces.append((term, item_hash, 5, "system_call", 5))
    if spawn_needed:
        term = "routine_item R.Spawn"
        item_hash = runtime_hash(term)
        _hash_register(term, item_hash, by_hash, by_term)
        runtime_pieces.append((term, item_hash, 7, "runtime_jump", 7))

    pieces: list[LayoutItem] = []
    # Entry code has the one stable external symbol expected by startup.asm.
    main_end = MAIN_OFFSET + main_row.size
    if main_end > max_image_size:
        raise LayoutError("main_item exceeds image limit")
    pieces.append(LayoutItem(
        item=entry_term,
        item_hash=main_row.item_hash,
        offset=MAIN_OFFSET,
        size=main_row.size,
        align=max(16, main_row.align),
        kind="code",
        pe_kind=1,
        pointer_count=main_row.pointer_count,
        reserved_size=main_row.size,
    ))
    offsets[entry_term] = MAIN_OFFSET
    cursor = main_end

    # Calls are adjacent to the entry body and get deterministic slots. Spawn
    # is always after numbered system calls, independent of input row order.
    for term, item_hash, pe_kind, kind, size in runtime_pieces:
        if term == "routine_item R.Spawn":
            continue
        start, end = _reserve(cursor, size, 1, max_image_size=max_image_size, label=term)
        pieces.append(LayoutItem(term, item_hash, start, size, 1, kind, pe_kind,
                                 synthetic=True, reserved_size=size))
        offsets[term] = start
        cursor = end
    if spawn_needed:
        term = "routine_item R.Spawn"
        item_hash = by_term[term]
        start, end = _reserve(cursor, 5, 1, max_image_size=max_image_size, label=term)
        pieces.append(LayoutItem(term, item_hash, start, 5, 1, "runtime_jump", 7,
                                 synthetic=True, reserved_size=5))
        offsets[term] = start
        cursor = end

    # Read-only code and data follow the entry and runtime slots. Survey rows
    # are already deterministic, but sorting by hash keeps a stable layout if
    # a caller supplies the same rows in a different order.
    ordinary_rows = [
        row for row in rows
        if row.term.category not in {"static", "local", "routine", "system_call"}
        and row.term.text != entry_term
    ]
    ordinary_rows.sort(key=lambda row: (row.item_hash, row.term.text))
    for row in ordinary_rows:
        effective_align = max(row.align, 16) if row.term.category == "function_item" else row.align
        start, end = _reserve(cursor, row.size, effective_align,
                              max_image_size=max_image_size, label=row.term.text)
        pe_kind = 1 if row.term.category == "function_item" else 2
        pieces.append(LayoutItem(
            item=row.term.text,
            item_hash=row.item_hash,
            offset=start,
            size=row.size,
            align=effective_align,
            kind=row.kind,
            pe_kind=pe_kind,
            pointer_count=row.pointer_count,
            reserved_size=max(row.size, 1),
        ))
        offsets[row.term.text] = start
        cursor = end

    # Input, writable static objects, and TLS locals each get whole pages.
    # Writable statics are grouped together; locals form the final region.
    static_rows = [row for row in rows if row.term.category == "static" and row.term.text != input_term]
    static_rows.sort(key=lambda row: (row.item_hash, row.term.text))
    input_align = max(PAGE_SIZE, input_row.align if input_row is not None else PAGE_SIZE)
    start, end = _reserve(cursor, PAGE_SIZE, input_align,
                          max_image_size=max_image_size, label=input_term)
    pieces.append(LayoutItem(
        item=input_term,
        item_hash=1,
        offset=start,
        size=PAGE_SIZE,
        align=input_align,
        kind="input",
        pe_kind=4,
        synthetic=input_row is None,
        reserved_size=PAGE_SIZE,
    ))
    offsets[input_term] = start
    cursor = end
    for row in static_rows:
        effective_align = max(PAGE_SIZE, row.align)
        start, _ = _reserve(cursor, row.size, effective_align,
                            max_image_size=max_image_size, label=row.term.text)
        reserved = max(PAGE_SIZE, _align_up(max(row.size, 1), PAGE_SIZE))
        end = start + reserved
        if end > max_image_size:
            raise LayoutError(f"layout exceeds image limit while placing {row.term.text}")
        pieces.append(LayoutItem(
            item=row.term.text,
            item_hash=row.item_hash,
            offset=start,
            size=row.size,
            align=effective_align,
            kind=row.kind,
            pe_kind=3,
            pointer_count=row.pointer_count,
            writable=True,
            reserved_size=reserved,
        ))
        offsets[row.term.text] = start
        cursor = end

    # Thread-local initializers are emitted into a separate, contiguous tail.
    local_rows = [row for row in rows if row.term.category == "local"]
    local_rows.sort(key=lambda row: (row.item_hash, row.term.text))
    for row in local_rows:
        effective_align = max(PAGE_SIZE, row.align)
        start, _ = _reserve(cursor, row.size, effective_align,
                            max_image_size=max_image_size, label=row.term.text)
        reserved = max(PAGE_SIZE, _align_up(max(row.size, 1), PAGE_SIZE))
        end = start + reserved
        if end > max_image_size:
            raise LayoutError(f"layout exceeds image limit while placing {row.term.text}")
        pieces.append(LayoutItem(
            item=row.term.text,
            item_hash=row.item_hash,
            offset=start,
            size=row.size,
            align=effective_align,
            kind="local",
            pe_kind=6,
            pointer_count=row.pointer_count,
            writable=True,
            reserved_size=reserved,
        ))
        offsets[row.term.text] = start
        cursor = end

    placement_end = MAIN_OFFSET
    for piece in sorted(pieces, key=lambda item: item.offset):
        if piece.offset < placement_end:
            raise LayoutError(f"overlapping item placement at {piece.item}: {piece.offset}")
        if piece.offset >= max_image_size or piece.reserved_end > max_image_size:
            raise LayoutError(f"layout exceeds image limit while placing {piece.item}")
        placement_end = piece.reserved_end

    # Fixed routines and every emitted piece take part in the same balanced
    # Directory table, so every Places lookup follows the upstream hash path.
    entries = sorted((item_hash, item, offset) for item, offset in offsets.items()
                     for item_hash in (by_term[item],))
    places_term, directory_depth = _places_term(entries)

    # WinPiece batches are sent to the COFF reader from the highest image
    # address down; each batch also has that local descending order.
    descending = sorted(pieces, key=lambda piece: piece.offset, reverse=True)
    batches = tuple(
        LayoutBatch(index, tuple(descending[start:start + batch_size]))
        for index, start in enumerate(range(0, len(descending), batch_size))
    )
    image_size = max((piece.reserved_end for piece in pieces), default=MAIN_OFFSET)
    if image_size > max_image_size:
        raise LayoutError(f"planned image is oversized: {image_size}")

    return Layout(
        main_item=entry_term,
        items=tuple(sorted(pieces, key=lambda piece: piece.offset)),
        batches=batches,
        places_term=places_term,
        offsets=MappingProxyType(dict(offsets)),
        fixed_offsets=MappingProxyType(dict(fixed_offsets)),
        system_calls=tuple(sorted(dynamic_calls)),
        image_size=image_size,
        directory_depth=directory_depth,
    )


# More descriptive spelling for callers that prefer it.
plan_layout = plan


__all__ = [
    "ANTT_IMPORTS",
    "DEFAULT_BATCH_SIZE",
    "FIXED_ROUTINES",
    "Layout",
    "LayoutBatch",
    "LayoutError",
    "LayoutItem",
    "MAIN_OFFSET",
    "MAX_IMAGE_SIZE",
    "PAGE_SIZE",
    "SurveyItem",
    "ItemTerm",
    "main_item_from_survey",
    "parse_item",
    "parse_items",
    "plan",
    "plan_layout",
    "runtime_hash",
]
