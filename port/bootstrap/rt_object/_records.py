"""Group and declaration decoding from compiler/backend/object/src."""

from ._wire import MASK, Cursor
from .model import (
    Block, Contents, Declaration, Definition, Field, Marker,
    Pointer, Relocation, Run, Runtime, Symbol, SymbolKind,
)


def read_symbol(c: Cursor) -> Symbol:
    kind = c.tag(SymbolKind)
    if kind is SymbolKind.MARKER:
        return Symbol(kind, marker=c.tag(Marker))
    if kind is SymbolKind.RUNTIME:
        runtime = c.tag(Runtime)
        argument = None
        if runtime is Runtime.SYSTEM_CALL:
            argument = c.u64()
        elif runtime is Runtime.TABLE:
            argument = c.u8()
        return Symbol(kind, runtime=runtime, argument=argument)
    return Symbol(kind, item_id=c.u64())


def read_declaration(c: Cursor) -> Declaration:
    start = c.pos
    symbol = read_symbol(c)
    name = c.name()
    interface = bytes(c.take(c.u32()))
    return Declaration(symbol, name, interface, start, c.pos)


def _relocation(c: Cursor, size: int) -> Relocation:
    start = c.pos
    offset = c.u32()
    field = c.tag(Field)
    if offset + field.width > size:
        c.fail("relocation outside code", start)
    register = c.u8() if field is Field.ADDRESS else None
    gap = c.u32() if field in (Field.NEAR_OR_STUB, Field.ADDRESS_OR_STUB) else None
    return Relocation(offset, field, read_symbol(c), start, register, gap)


def _definition(c: Cursor) -> Definition:
    decl = read_declaration(c)
    kind = c.tag(Contents)
    if kind is Contents.CODE:
        size = c.u32()
        offset = c.pos
        code = bytes(c.take(size))
        relocs = tuple(_relocation(c, size) for _ in c.count(7))
        return Definition(decl, kind, size, 1, code, offset, relocs)

    runs = []
    pointers = []
    if kind in (Contents.CONSTANT, Contents.VARIABLE):
        size = 0
        for _ in c.count(16):
            length = c.u64()
            offset = c.pos
            run = Run(bytes(c.take(length)), c.u64(), offset)
            size += length + run.zeros
            if size > MASK:
                c.fail("rope size overflows u64", c.pos - 8)
            runs.append(run)
        for _ in c.count(18):
            start = c.pos
            pointer = Pointer(c.u64(), read_symbol(c), c.u64(), start)
            if pointer.offset + 8 > size:
                c.fail("pointer outside data", start)
            pointers.append(pointer)
    else:
        size = c.u64()
    align = c.u64()
    if not align or align & (align - 1):
        c.fail("invalid alignment", c.pos - 8)
    return Definition(decl, kind, size, align, runs=tuple(runs), pointers=tuple(pointers))


def read_block(c: Cursor, length: int, expected: int, number: int) -> Block:
    start = c.pos
    block = c.checked(length, f"block {number}")
    if int.from_bytes(c.data[c.pos - 8:c.pos], "little") != expected:
        block.fail("block checksum disagrees with index")
    # group.rt emits one nonempty group per block, with at most one of each kind.
    count = block.compact()
    if not 1 <= count <= len(SymbolKind):
        block.fail("invalid group size", start)
    definitions = tuple(_definition(block) for _ in range(count))
    block.finish()
    first = definitions[0].declaration
    kinds = set()
    for definition in definitions:
        d = definition.declaration
        if (d.symbol.kind in kinds or d.symbol.item_id != first.symbol.item_id
                or d.name != first.name or d.interface != first.interface):
            block.fail("inconsistent definition group", d.file_offset)
        kinds.add(d.symbol.kind)
    return Block(start, length, expected, definitions)
