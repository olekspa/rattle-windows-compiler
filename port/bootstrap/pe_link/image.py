"""Direct AMD64 PE32+ layout. All addresses except pointer values are RVAs."""

from dataclasses import dataclass
from itertools import groupby
from struct import pack, pack_into

from ..rt_object import Contents as C, Marker, Symbol, SymbolKind as K
from .relocate import patch
from .resolve import LinkError, Program
from .runtime import INPUT_BOUNDS, ROUTINES, SETTINGS, TABLE_BYTES, native_service, startup

BASE = 0x140000000
PAGE = 4096
FILE_ALIGN = 512
STACK = 32 << 20
# Keep every pair of locations in direct reach and bound rope expansion.
MAX_IMAGE = 0x7fffffff
MAX_FILE = 512 << 20


def align(n, a):
    return (n + a - 1) & -a


@dataclass(frozen=True)
class Image:
    data: bytes
    rvas: dict[Symbol, int]


@dataclass
class Section:
    name: bytes
    flags: int
    rva: int
    size: int = 0
    raw: int = 0

    @property
    def next_rva(self):
        return self.rva + align(self.size, PAGE)

    @property
    def disk_size(self):
        return 0 if self.name == b".bss" else align(self.size, FILE_ALIGN)

    def slot(self, size, alignment=1):
        # link/src/section.rt::slack reserves a multiple of 16 including
        # worst-case alignment. An empty code label takes no space.
        if not 1 <= alignment <= 65536 or alignment & (alignment - 1):
            raise LinkError(f"unsupported PE alignment {alignment}")
        at = align(self.rva + self.size, alignment)
        self.size += align(size + alignment - 1, 16)
        if self.next_rva > MAX_IMAGE:
            raise LinkError("image too large for direct x64 addressing")
        return at


def _locals(bss, definitions, rvas):
    # Match link/src/section.rt::Widest. A thread's slots start at the
    # first suitably aligned address in its page range. Moving the widest
    # slot first frees the extra alignment room at the front of that range.
    locals_ = [d for d in definitions if d.contents == C.THREAD_LOCAL]
    start = bss.next_rva
    widest = max(locals_, key=lambda d: d.align, default=None)
    alignment = max(PAGE, widest.align) if widest else PAGE
    first = align(start, alignment)
    if locals_:
        bss.size = start - bss.rva
        ordered = locals_
        if alignment > PAGE:
            ordered = [widest] + [d for d in locals_ if d is not widest]
        cursor = first
        for d in ordered:
            before = bss.size
            bss.slot(d.size, d.align)
            rvas[d.symbol] = align(cursor, d.align)
            cursor += bss.size - before
            if d is widest:
                cursor -= alignment - PAGE
    return {Marker.LOAD_ADDRESS: 0, Marker.LOCALS_START: start,
            Marker.LOCALS_END: bss.next_rva, Marker.FIRST_LOCAL: first,
            Marker.LOCALS_ALIGN: alignment}


def _imports(rva):
    # Two import descriptors (second null), ILT, IAT, hint/name and DLL.
    name = b"\0\0ExitProcess\0"
    result = pack("<5I", rva + 40, 0, 0, rva + 72 + len(name), rva + 56)
    result += bytes(20) + pack("<QQ", rva + 72, 0) * 2
    return result + name + b"KERNEL32.dll\0"


def _base_relocs(sites):
    result = bytearray()
    for page, group in groupby(sorted(sites), key=lambda site: site & -PAGE):
        entries = [0xa000 | (site - page) for site in group]  # DIR64
        if len(entries) & 1:
            entries.append(0)  # ABSOLUTE padding
        result.extend(pack("<II", page, 8 + 2 * len(entries)))
        result.extend(pack(f"<{len(entries)}H", *entries))
    return result


def _headers(sections, imports, reloc):
    # DOS stub, COFF header, 240-byte optional header and section table.
    pe = 0x80
    opt = pe + 24
    table = opt + 240
    headers = align(table + 40 * len(sections), FILE_ALIGN)
    cursor = headers
    for sec in sections:
        if sec.disk_size:
            sec.raw = cursor
            cursor += sec.disk_size
    if cursor > MAX_FILE:
        raise LinkError("initialized PE exceeds file size limit")
    data = bytearray(cursor)
    data[:2] = b"MZ"
    pack_into("<I", data, 60, pe)
    pack_into("<4sHHIIIHH", data, pe, b"PE\0\0", 0x8664, len(sections),
              0, 0, 0, 240, 0x22)
    text = sections[0]
    initialized = sum(s.disk_size for s in sections[1:])
    zero = sum(s.size for s in sections if not s.disk_size)
    pack_into("<HBBIIIIIQII", data, opt, 0x20b, 1, 0, text.disk_size, initialized,
              zero, text.rva, text.rva, BASE, PAGE, FILE_ALIGN)
    # OS and subsystem 6.0, console, high entropy ASLR, dynamic base, NX.
    pack_into("<6HIIIIHH", data, opt + 40, 6, 0, 0, 0, 6, 0, 0,
              sections[-1].next_rva, headers, 0, 3, 0x160)
    pack_into("<4QII", data, opt + 72, STACK, STACK, 1 << 20, PAGE, 0, 16)
    for index, rva, size in ((1, imports, 40), (12, imports + 56, 16),
                             (5, reloc.rva, reloc.size)):
        if size:
            pack_into("<II", data, opt + 112 + index * 8, rva, size)
    for i, s in enumerate(sections):
        pack_into("<8sIIII12xI", data, table + i * 40, s.name, s.size, s.rva,
                  s.disk_size, s.raw, s.flags)
    return data


def emit(program: Program) -> Image:
    native = program.foreign is not None or any(map(native_service, program.runtime))
    # The native path initially uses section-relative offsets. MSVC assigns
    # page-aligned bases, preserving alignment inside every Rattle section.
    text = Section(b".text", 0x60000020, 0 if native else PAGE)
    entry_size = len(startup(program))
    text.slot(entry_size)
    rvas = {}
    for routine in program.runtime:
        if routine.runtime in ROUTINES:
            rvas[routine] = text.slot(len(ROUTINES[routine.runtime]))

    # Lay out each class in object order. Keep constants with fixups in
    # data as in Section::of. No section has both write and execute access.
    locations = []
    sites = []

    def place(sec, kinds):
        for d in program.definitions:
            if d.contents not in kinds:
                continue
            if d.contents == C.CONSTANT and bool(d.pointers) != (sec.name == b".data"):
                continue
            size = d.size if d.contents == C.CODE else max(1, d.size)
            rva = sec.slot(size, d.align)
            rvas[d.symbol] = rva
            locations.append((sec, rva, d))
            sites.extend(rva + p.offset for p in d.pointers)

    place(text, (C.CODE,))
    ro = Section(b".rdata", 0x40000040, 0 if native else text.next_rva)
    if not native:
        imports = _imports(ro.rva)
        ro.slot(len(imports))
    place(ro, (C.CONSTANT,))
    rw = Section(b".data", 0xc0000040, 0 if native else ro.next_rva)
    place(rw, (C.CONSTANT, C.VARIABLE))
    bss = Section(b".bss", 0xc0000080, 0 if native else rw.next_rva)
    if INPUT_BOUNDS in program.runtime:
        # rt_prepare_inputs protects the entire page after publication.
        rvas[INPUT_BOUNDS] = bss.slot(PAGE)
    if SETTINGS in program.runtime:
        rvas[SETTINGS] = bss.slot(128 + TABLE_BYTES, 8)
    place(bss, (C.ZEROED,))
    bss.size = align(bss.size, PAGE)
    place(bss, (C.CACHE,))
    markers = _locals(bss, program.definitions, rvas)
    for sec, rva, d in locations:
        if d.symbol.kind == K.THUNK and not d.size:
            if rvas.get(Symbol(K.FUNCTION, d.symbol.item_id)) != rva:
                raise LinkError(f"empty thunk without adjacent body {d.declaration.name}")

    if native:
        from .native import bind
        # Keep TLS boundary symbols defined even for an empty range.
        bss.size = max(1, bss.size)
        sections = [s for s in (text, ro, rw, bss) if s.size]
        data, services, bindings = bind(program, sections, sites, markers, BASE,
                                        STACK, MAX_FILE, MAX_IMAGE)
        for s in rvas:
            if s in (INPUT_BOUNDS, SETTINGS) or s.kind == K.THREAD_LOCAL:
                rvas[s] += bss.rva
            elif s.runtime in ROUTINES:
                rvas[s] += text.rva
        for marker in (Marker.LOCALS_START, Marker.LOCALS_END, Marker.FIRST_LOCAL):
            markers[marker] += bss.rva
        locations = [(sec, sec.rva + at, d) for sec, at, d in locations]
        rvas.update((d.symbol, at) for _, at, d in locations)
        rvas.update(services)
    else:
        blocks = _base_relocs(sites)
        reloc = Section(b".reloc", 0x42000040, bss.next_rva, len(blocks))
        if reloc.next_rva > MAX_IMAGE:
            raise LinkError("PE image too large")
        sections = [s for s in (text, ro, rw, bss, reloc) if s.size]
        data = _headers(sections, ro.rva, reloc)
        data[ro.raw:ro.raw + len(imports)] = imports
        bindings = {"__imp_ExitProcess": ro.rva + 56}
        if blocks:
            data[reloc.raw:reloc.raw + len(blocks)] = blocks
    data[text.raw:text.raw + text.disk_size] = b"\xcc" * text.disk_size
    data[text.raw:text.raw + entry_size] = startup(program, text.rva, rvas, bindings)
    for s in program.runtime:
        if s.runtime in ROUTINES:
            start = text.raw + rvas[s] - text.rva
            code = ROUTINES[s.runtime]
            data[start:start + len(code)] = code

    def address(target):
        if target.kind == K.MARKER:
            return markers[target.marker]
        return rvas[target]

    for sec, rva, d in locations:
        start = sec.raw + rva - sec.rva
        if d.contents == C.CODE:
            data[start:start + d.size] = d.code
            for r in d.relocations:
                patch(data, start + r.offset, rva + r.offset, address(r.target), r.field, r.gap)
        else:
            cursor = start
            for run in d.runs:
                data[cursor:cursor + len(run.data)] = run.data
                cursor += len(run.data) + run.zeros
            for p in d.pointers:
                pack_into("<Q", data, start + p.offset, BASE + address(p.target) + p.addend)
    return Image(bytes(data), rvas)
