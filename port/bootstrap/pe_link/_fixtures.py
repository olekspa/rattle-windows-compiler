"""Small serialized inputs for rt_object. No compiler or previous build required."""

from struct import pack

from ..rt_object import parse_chunks
from ..rt_object._wire import checksum


def u32(n):
    return pack("<I", n)


def word(n):
    return pack("<Q", n)


def checked(b):
    return b + word(checksum(b))


def blob(b):
    return u32(len(b)) + b


def counted(*items):
    return bytes([len(items)]) + b"".join(items)


MAIN_ID = 12930405624297993497  # ItemId::root("app").child("main")
MAIN = b"\0" + word(MAIN_ID)
HEADER = checked(blob(bytes([0, 0, 0, 6, 0, 0, 0, 0])))
HELPER = b"\0" + word(42)
STATIC = b"\1" + word(100)
TLS = b"\2" + word(101)


def decl(symbol, name=b"x", interface=b""):
    if symbol[1:] == word(MAIN_ID):
        name, interface = b"app::main", HEADER
    return symbol + bytes([len(name)]) + name + blob(interface)


def code(symbol, body=b"\xc3", refs=(), name=b"x"):
    return decl(symbol, name) + b"\0" + blob(body) + counted(*refs)


def ref(offset, target, field=b"\0"):
    return u32(offset) + field + target


def pointer(offset, target, addend=0):
    return word(offset) + target + word(addend)


def data(symbol, literal=b"", zeros=0, pointers=(), align=8, kind=1):
    run = word(len(literal)) + literal + word(zeros)
    return decl(symbol) + bytes([kind]) + counted(run) + counted(*pointers) + word(align)


def zero(symbol, size, align=8, kind=3):
    return decl(symbol) + bytes([kind]) + word(size) + word(align)


def chunks(groups, imports=()):
    blocks = [checked(g) for g in groups]
    index = checked(counted(*imports) + blob(b"".join(word(len(b)) for b in blocks))
                    + blob(b"".join(b[-8:] for b in blocks)))
    return b"".join(blocks) + index + checked(u32(len(index)))


def obj(*items, imports=()):
    groups = [counted(*item) if isinstance(item, tuple) else counted(item) for item in items]
    return parse_chunks(chunks(groups, imports))


def full_object():
    # One baseline-style group. Recipe, empty thunk, function and descriptor
    # share an id. The descriptor names the thunk. Only main survives pruning.
    thunk = b"\6" + word(MAIN_ID)
    group = counted(code(b"\5" + word(MAIN_ID), bytes(8)),
                    code(thunk, b""), code(MAIN, b"\xb8\x2a\0\0\0\xc3"),
                    data(b"\7" + word(MAIN_ID), zeros=8, pointers=[pointer(0, thunk)]))
    core = chunks([group])
    block = checked(group)
    pages = word(4) + word(0) + word(len(block)) + block[-8:] + word(MAIN_ID)
    columns = (word(MAIN_ID), word(1 << 32), word(0xe1 << 32),
               word((3 * checksum(b"app::main") + checksum(HEADER)) % (1 << 64)),
               word(5) + word(checksum(pages)))
    head = checked(b"".join(blob(c) for c in columns) + bytes(4) + word(len(core)) + u32(0))
    versions = checked(b"\1\3app" + word(99) + b"\0")
    return (b"rattle 0123456789abcdef object\n" + word(len(versions)) + versions
            + checked(u32(128)) + core + pages + head + checked(u32(len(head)))
            + checked(u32(len(pages) + len(head))))
