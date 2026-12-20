"""Immutable records. Enum values are wire tags, including Runtime."""

from dataclasses import dataclass, field
from enum import IntEnum

from ._wire import MASK, checksum


class SymbolKind(IntEnum):
    FUNCTION = 0
    STATIC = 1
    THREAD_LOCAL = 2
    RUNTIME = 3
    MARKER = 4
    RECIPE = 5
    THUNK = 6
    DESCRIPTORS = 7
    SHORTCUT = 8


class Runtime(IntEnum):
    START = 0
    OVERFLOW = 1
    MAP_PAGES = 2
    UNMAP_PAGES = 3
    SPAWN = 4
    WAIT = 5
    WAKE = 6
    COPY = 7
    SETTINGS = 8
    SYSTEM_CALL = 9
    TABLE = 10
    IGNORE_ACTION = 11
    PANIC = 12
    FILL = 13
    COMPARE = 14
    REMAP_PAGES = 15
    REMAINDER = 16


class Marker(IntEnum):
    LOAD_ADDRESS = 0
    POINTERS_START = 1
    POINTERS_END = 2
    LOCALS_START = 3
    LOCALS_END = 4
    FIRST_LOCAL = 5
    LOCALS_ALIGN = 6


class Contents(IntEnum):
    CODE = 0
    CONSTANT = 1
    VARIABLE = 2
    ZEROED = 3
    THREAD_LOCAL = 4
    CACHE = 5


class Field(IntEnum):
    NEAR = 0
    FAR_LOW = 1
    FAR_HIGH = 2
    WORD_LOW = 3
    WORD_HIGH = 4
    ADDRESS = 5
    NEAR_OR_STUB = 6
    ADDRESS_OR_STUB = 7

    @property
    def width(self) -> int:
        return 7 if self in (Field.ADDRESS, Field.ADDRESS_OR_STUB) else 4


def child_id(parent: int, name: bytes) -> int:
    """base/src/item.rt hashes the terminating 0xff too."""
    for byte in name + b"\xff":
        parent = ((parent ^ byte) * 0x100000001B3) & MASK
    return parent


@dataclass(frozen=True, slots=True)
class Symbol:
    kind: SymbolKind
    item_id: int | None = None
    runtime: Runtime | None = None
    marker: Marker | None = None
    argument: int | None = None  # SystemCall id or Table index

    @property
    def key(self) -> int:
        """Symbol::key uses Runtime::number, which differs from the wire tag."""
        if self.runtime is Runtime.SYSTEM_CALL:
            number = 15 + 2 * self.argument
        elif self.runtime is Runtime.TABLE:
            number = 16 + 2 * self.argument
        elif self.runtime is not None:
            number = self.runtime if self.runtime < 9 else self.runtime - 2
        elif self.marker is not None:
            number = self.marker
        else:
            number = self.item_id
        return 16 * number + self.kind


@dataclass(frozen=True, slots=True)
class Declaration:
    symbol: Symbol
    name: str
    interface: bytes
    file_offset: int = field(compare=False)
    end_offset: int = field(compare=False)

    @property
    def is_foreign(self) -> bool:
        root = child_id(0xCBF29CE484222325, b"extern")
        return (not self.interface and self.symbol.kind is SymbolKind.FUNCTION
                and self.symbol.item_id == child_id(root, self.name.encode()))

    @property
    def sum(self) -> int:
        return (3 * checksum(self.name.encode()) + checksum(self.interface)) & MASK


@dataclass(frozen=True, slots=True)
class Relocation:
    offset: int  # Relative to the start of the code
    field: Field
    target: Symbol
    file_offset: int  # Serialized record
    register: int | None = None
    gap: int | None = None


@dataclass(frozen=True, slots=True)
class Pointer:
    offset: int  # Relative to the expanded data
    target: Symbol
    addend: int  # Raw u64
    file_offset: int


@dataclass(frozen=True, slots=True)
class Run:
    data: bytes
    zeros: int
    data_offset: int


@dataclass(frozen=True, slots=True)
class Definition:
    declaration: Declaration
    contents: Contents
    size: int
    align: int
    code: bytes | None = None
    code_offset: int | None = None
    relocations: tuple[Relocation, ...] = ()
    runs: tuple[Run, ...] = ()
    pointers: tuple[Pointer, ...] = ()

    @property
    def symbol(self) -> Symbol:
        return self.declaration.symbol


@dataclass(frozen=True, slots=True)
class Block:
    file_offset: int
    length: int
    checksum: int
    definitions: tuple[Definition, ...]


@dataclass(frozen=True, slots=True)
class Header:
    compiler: str
    own: tuple[tuple[str, int], ...]
    used: tuple[tuple[str, int], ...]
    max_type_depth: int


@dataclass(frozen=True, slots=True)
class Object:
    header: Header | None
    blocks: tuple[Block, ...]
    imports: tuple[Declaration, ...]
    blocks_offset: int
    index_offset: int
    listing_offset: int | None
    marked: tuple[Block, ...] = ()

    @property
    def definitions(self) -> tuple[Definition, ...]:
        return tuple(d for block in self.blocks for d in block.definitions)

    @property
    def functions(self) -> tuple[Definition, ...]:
        return tuple(d for d in self.definitions if d.symbol.kind is SymbolKind.FUNCTION)

    @property
    def statics(self) -> tuple[Definition, ...]:
        return tuple(d for d in self.definitions if d.symbol.kind is SymbolKind.STATIC)

    @property
    def symbols(self) -> tuple[Symbol, ...]:
        """Distinct definitions, imports and fixup targets in first-seen order."""
        symbols = dict.fromkeys(d.symbol for d in self.definitions)
        symbols.update(dict.fromkeys(d.symbol for d in self.imports))
        for d in self.definitions:
            for ref in d.relocations or d.pointers:
                symbols[ref.target] = None
        return tuple(symbols)

    @property
    def relocations(self) -> tuple[tuple[Definition, Relocation], ...]:
        """Keep the owning definition with each code-relative fixup."""
        return tuple((d, r) for d in self.definitions for r in d.relocations)

    @property
    def pointers(self) -> tuple[tuple[Definition, Pointer], ...]:
        return tuple((d, p) for d in self.definitions for p in d.pointers)
