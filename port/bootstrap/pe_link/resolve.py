"""Eager counterpart of backend/link/{versions,prune,src/references}."""

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .foreign import Foreign

from ..rt_object import Contents, Definition, Marker, Object, Runtime, Symbol, SymbolKind as K
from ..rt_object.model import child_id
from .runtime import INPUT_BOUNDS, ROUTINES, SETTINGS, TABLE_START, native_service


class LinkError(ValueError):
    """The object was readable, but cannot be linked for this target."""


# codegen/src/program.rt::main_header, mir/src/{packed,item,ty,list,raw}.rt.
# u32 byte count, empty generics and parameters, Int(U8), no variables,
# Entry::Start, empty body, then encoding::to_bytes's checksum.
MAIN_INTERFACE = bytes.fromhex("08000000 0000000600000000 1db69b6baba78384")
POINTEE = {K.THUNK, K.DESCRIPTORS, K.RECIPE}
MAX_ADDEND = (1 << 35) // 6 * 4096 - (1 << 44) - (1 << 31) - (1 << 21) - 4096


def main_symbol(crate: str) -> Symbol:
    root = child_id(0xCBF29CE484222325, crate.encode())
    return Symbol(K.FUNCTION, child_id(root, b"main"))


@dataclass(frozen=True)
class Program:
    main: Symbol
    definitions: tuple[Definition, ...]
    runtime: tuple[Symbol, ...]
    starts: tuple[int, ...]
    holes: tuple[tuple[int, int, int], ...]
    foreign: "Foreign | None" = None


def _versions(objects):
    headers = [o.header for o in objects if o.header is not None]
    if not headers:
        return  # Explicit parse_chunks inputs have no version envelope.
    if len(headers) != len(objects):
        raise LinkError("cannot mix raw chunks and versioned objects")
    names, hashes = set(), set()
    for h in headers:
        if (h.compiler, h.max_type_depth) != (headers[0].compiler, headers[0].max_type_depth):
            raise LinkError("incompatible compiler stamp or max_type_depth")
        if h.own:
            name = h.own[0][0]
            if name in names:
                raise LinkError(f"duplicate crate {name}")
            names.add(name)
        hashes.update(value for _, value in h.own)
    for h in headers:
        for name, value in h.used:
            if value not in hashes:
                reason = "stale" if name in names else "missing"
                raise LinkError(f"{reason} dependency {name}")


def _targets(d):
    for ref in d.relocations or d.pointers:
        yield ref.target


def _crossing(d):
    # abi/ffi/foreign/src/crossing.rt::is_in, also for headerless chunks.
    if (d.symbol.kind == K.STATIC and d.contents == Contents.CONSTANT
            and d.runs and len(d.runs[0].data) >= 8):
        function = int.from_bytes(d.runs[0].data[:8], "little")
        if child_id(function, b"extern-crossing") == d.symbol.item_id:
            return function
    return None


def _reachable(groups, roots):
    # A copy's declaring static stays when every other item it names
    # stays. Wake each dependent once, even in cyclic graphs.
    waiting = defaultdict(list)
    remaining = {}
    pending = list(roots)
    for item, group in groups.items():
        if not any(d.symbol.kind == K.STATIC for d in group):
            continue
        ids = {s.item_id for d in group for s in _targets(d) if s.item_id is not None}
        copies = {i for i in ids if child_id(i, b"declares it") == item}
        if copies:
            needs = (ids - copies - {item}) & groups.keys()
            if not needs:
                pending.append(item)
            remaining[item] = len(needs)
            for need in needs:
                waiting[need].append(item)
    seen = set()
    while pending:
        item = pending.pop()
        if item in seen:
            continue
        seen.add(item)
        for d in groups.get(item, ()):
            pending.extend(t.item_id for t in _targets(d) if t.item_id is not None)
        for copy in waiting.get(item, ()):
            remaining[copy] -= 1
            if not remaining[copy]:
                pending.append(copy)
    return seen


def _validate(d):
    s, c, name = d.symbol, d.contents, d.declaration.name
    if (s.kind == K.FUNCTION and (c != Contents.CODE or not d.size)
            or s.kind == K.THUNK and c != Contents.CODE
            or s.kind == K.SHORTCUT and c != Contents.CACHE
            or (s.kind == K.THREAD_LOCAL) != (c == Contents.THREAD_LOCAL)
            or s.kind == K.STATIC and s.item_id in (2000, 2002)):
        raise LinkError(f"malformed definition {name}")
    if s == INPUT_BOUNDS:
        raise LinkError(f"unsupported runtime input bounds in {name}")
    end = 0
    for p in sorted(d.pointers, key=lambda p: p.offset):
        if p.offset < end or p.offset + 8 > d.size or not 0 <= p.addend <= MAX_ADDEND:
            raise LinkError(f"malformed pointer in {name} at {p.offset}")
        end = p.offset + 8


def _imports(objects, providers, reached, adapters, used):
    imports = [set() for _ in objects]
    for i, obj in enumerate(objects):
        for decl in obj.imports:
            s = decl.symbol
            if "::extern-" in decl.name and s not in used[i]:
                continue
            if decl.is_foreign:
                if s in used[i]:
                    if adapters.get(s) != decl:
                        raise LinkError(f"unsupported foreign import {decl.name}")
                    imports[i].add(s)
                continue
            if s.kind == K.RUNTIME or s == INPUT_BOUNDS:
                raise LinkError(f"unsupported explicit runtime import {decl.name}")
            # prune/index.rt retains missing and stale declarations for
            # diagnostics even when no remaining instruction uses them.
            if s not in providers or providers[s][1].declaration.name != decl.name:
                raise LinkError(f"undefined import {decl.name}")
            if providers[s][1].declaration != decl:
                raise LinkError(f"stale interface for {decl.name}")
            if s.item_id in reached:
                imports[i].add(s)
    return imports


def _fills(definitions):
    # codegen/src/fills.rt::unproved starts copies before holders, then
    # replaces pointers to shortcut slots with their initialized values.
    by_symbol = {d.symbol: d for d in definitions}
    copies, holders, holes = [], [], []
    for d in definitions:
        if d.symbol.kind != K.STATIC or not d.pointers:
            continue
        item, name = d.symbol.item_id, d.declaration.name
        recipe = Symbol(K.RECIPE, item)
        shortcut = Symbol(K.SHORTCUT, item)
        copy = d.pointers[0].target == recipe
        slots = [p for p in d.pointers if p.target.kind == K.SHORTCUT]
        if not copy and not slots:
            continue
        if (recipe not in by_symbol or by_symbol[recipe].contents != Contents.CODE
                or shortcut not in by_symbol or by_symbol[shortcut].size < 8):
            raise LinkError(f"incomplete table initialization in {name}")
        if copy:
            copies.append(item)
        if slots:
            holders.append(item)
        for p in slots:
            if (p.target != shortcut or p.addend + 8 > by_symbol[shortcut].size
                    or p.addend % 8 or max(p.offset, p.addend) > 0x7fffffff):
                raise LinkError(f"invalid table initialization slot in {name}")
            holes.append((item, p.offset, p.addend))
    starts = copies + holders
    if max(len(starts), len(holes)) > 1 << 23:
        raise LinkError("too many static tables")
    return tuple(starts), tuple(holes)


def resolve(objects: tuple[Object, ...], crate: str, *, shim_source=None) -> Program:
    _versions(objects)
    main = main_symbol(crate)
    providers, groups, crossings = {}, defaultdict(list), {}
    for index, obj in enumerate(objects):
        for d in obj.definitions:
            s = d.symbol
            if s.kind in (K.RUNTIME, K.MARKER):
                raise LinkError(f"reserved {s.kind.name} definition {d.declaration.name}")
            if s in providers:
                old = providers[s][1].declaration.name
                if old == d.declaration.name:
                    raise LinkError(f"duplicate definition {old}")
                raise LinkError(f"symbol collision {old} and {d.declaration.name}")
            providers[s] = index, d
            groups[s.item_id].append(d)
            fn = _crossing(d)
            if fn is not None:
                crossings[fn] = index, d

    reached = _reachable(groups, [main.item_id])
    if main not in providers:
        raise LinkError(f"undefined {crate}::main")
    entry = providers[main][1].declaration
    if entry.name != f"{crate}::main" or entry.interface != MAIN_INTERFACE:
        raise LinkError(f"expected {crate}::main with interface fn() -> u8")

    kept = [(i, d) for s, (i, d) in providers.items() if s.item_id in reached]
    used = [set() for _ in objects]
    described, named = set(), set()
    for i, d in kept:
        if d.symbol.kind == K.DESCRIPTORS:
            described.add(d.symbol.item_id)
        for t in _targets(d):
            used[i].add(t)
            if t.kind in POINTEE and not (
                    d.symbol.kind in POINTEE and d.symbol.item_id == t.item_id):
                named.add(t.item_id)
    from .foreign import prepare
    generated, foreign = prepare(crossings, reached, objects, providers, shim_source=shim_source)
    adapters = {d.symbol: d.declaration for d in generated}
    imports = _imports(objects, providers, reached, adapters, used)
    named.update(t.item_id for symbols in imports for t in symbols if t.kind in POINTEE)

    # prune/pointees.rt removes the mutually referring companions of
    # direct-only functions. Their thunks can otherwise call Table(0).
    drop = described - named
    runtime = {}
    kept = [(i, d) for i, d in kept if d.symbol.kind not in POINTEE
            or d.symbol.item_id not in drop]
    definitions = [d for _, d in kept]
    starts, holes = _fills(definitions)
    definitions.extend(generated)
    constants = {d.symbol for _, d in crossings.values()}
    for i, d in kept:
        s, name = d.symbol, d.declaration.name
        if d.declaration.is_foreign or s in constants:
            raise LinkError(f"unsupported foreign ABI for {name}")
        _validate(d)
        for t in _targets(d):
            if t.kind == K.RUNTIME or t == INPUT_BOUNDS:
                if t.runtime == Runtime.TABLE:
                    from .tables import TABLE_INDICES
                    supported = t.argument in TABLE_INDICES
                else:
                    supported = t.runtime in ROUTINES or t == SETTINGS or native_service(t)
                if not supported:
                    arg = "" if t.argument is None else f"({t.argument})"
                    raise LinkError(f"unsupported runtime {t.runtime.name}{arg} in {name}")
                runtime[t] = None
            elif t.kind == K.MARKER:
                if t.marker in (Marker.POINTERS_START, Marker.POINTERS_END):
                    raise LinkError(f"unsupported runtime marker {t.marker.name} in {name}")
            elif t in adapters:
                if t not in imports[i]:
                    raise LinkError(f"undeclared foreign adapter in {name}")
            elif t not in providers:
                raise LinkError(f"unresolved target {t.kind.name} {t.item_id:#x} in {name}")
            elif providers[t][0] != i and t not in imports[i]:
                raise LinkError(f"undeclared target {providers[t][1].declaration.name} in {name}")
    if starts:
        runtime[TABLE_START] = None
    if any(s.runtime == Runtime.TABLE for s in runtime):
        from .tables import table_definitions
        try:
            header = objects[0].header
            tables = table_definitions(header.max_type_depth if header else 128)
        except (OSError, ValueError) as exc:
            raise LinkError(f"cannot emit table runtime: {exc}") from exc
        runtime[SETTINGS] = None
        available = {d.symbol for d in tables}
        needed = {s for s in runtime if s.runtime == Runtime.TABLE}
        needed.update(t for d in tables for t in _targets(d))
        for target in needed - available - {SETTINGS}:
            if target.runtime not in ROUTINES:
                raise LinkError(f"missing table runtime dependency {target}")
            runtime[target] = None
        definitions.extend(tables)
    return Program(main, tuple(definitions), tuple(runtime), starts, holes, foreign)
