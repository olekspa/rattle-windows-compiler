"""Validate reached AnTT ShimImport constants and materialize their adapters."""

from dataclasses import dataclass
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from ..rt_object import (Contents, Declaration, Definition, Field, Relocation,
                         Symbol, SymbolKind as K)
from ..rt_object._wire import Cursor
from .resolve import LinkError


@dataclass(frozen=True)
class Foreign:
    source: str
    shims: tuple[Declaration, ...]


@dataclass(frozen=True)
class Crossing:
    name: str
    shim: Declaration
    adapter: Declaration
    header: bytes
    slices: tuple[bool, ...]


def _decode(constant, wrapper, pair):
    # foreign/src/crossing.rt: the leading function id is outside Rest's
    # checksum. The wrapper interface is the separately checksummed header.
    if constant.pointers or constant.size > 65536:
        raise ValueError("invalid crossing constant")
    data = b"".join(r.data + bytes(r.zeros) for r in constant.runs)
    cur = Cursor(memoryview(data), 8, len(data), "crossing").checked(len(data)-8, "Rest")
    name = cur.name()
    raw = wrapper.declaration.interface
    body = Cursor(memoryview(raw), 0, len(raw), "interface").checked(len(raw), "header")
    header = bytes(body.take(body.u32()))
    body.finish()
    if name != wrapper.declaration.name:
        raise ValueError("wrong crossing owner")
    # std::thread calls this ordinary private-ABI body directly. No Windows
    # callback or C export is requested by the stage2 executable.
    if name == "os::thread_local::destroy_all" and cur.u8() == 4:
        if (cur.u8() or cur.u32() != 7 or bytes(cur.take(7)) != bytes(7)
                or header != bytes(7) or cur.u8()):
            raise ValueError("wrong ThreadEnd signature")
        cur.finish()
        return None
    if not name.startswith("antt::facade::"):
        raise ValueError("expected AnTT facade wrapper")
    if cur.u8() != 1 or cur.u8() != 1:
        raise ValueError("expected ShimImport with a symbol")
    shim = cur.name()
    escaped = re.sub(r"[^a-zA-Z0-9]", lambda m: f"_{ord(m[0]):02x}", name)
    if not re.fullmatch(r"rattle_shim_" + escaped + "_[a-f0-9]{16}", shim):
        raise ValueError("wrong shim name")
    if bytes(cur.take(cur.u32())) != header:
        raise ValueError("wrong wrapper interface")
    flags = bytes(cur.take(cur.compact()))
    cur.finish()
    if any(flag > 1 for flag in flags):
        raise ValueError("invalid slice flags")
    adapter = name + "::adapter"
    if shim not in pair or adapter not in pair:
        raise ValueError("undeclared shim or adapter")
    if not any(r.target == pair[adapter].symbol for r in wrapper.relocations):
        raise ValueError("wrapper does not reference its adapter")
    return Crossing(name, pair[shim], pair[adapter], header, tuple(map(bool, flags)))


def prepare(constants, reached, objects, providers, *, shim_source=None):
    """Only reached wrappers need an adapter, even in a crate with many imports."""
    needed = []
    by_object = {}
    for fn, (i, constant) in constants.items():
        if fn not in reached:
            continue
        provider = providers.get(Symbol(K.FUNCTION, fn))
        if provider is None or provider[0] != i:
            raise LinkError(f"unsupported foreign target {fn:#x}: missing local wrapper")
        wrapper = provider[1]
        try:
            if i not in by_object:
                by_object[i] = {d.name: d for d in objects[i].imports if d.is_foreign}
            crossing = _decode(constant, wrapper, by_object[i])
        except ValueError as exc:
            raise LinkError(f"unsupported foreign target {wrapper.declaration.name}: {exc}") from exc
        if crossing is None:
            continue
        if crossing.adapter.symbol in providers or crossing.shim.symbol in providers:
            raise LinkError(f"foreign definition collision for {crossing.name}")
        needed.append(crossing)
    if not needed:
        return (), None

    from ..win_ffi.generate import generate
    from .adapters import build_adapter
    try:
        if shim_source is not None:
            from ..win_ffi.generate import PREAMBLE
            if not shim_source.startswith(PREAMBLE):
                raise LinkError("invalid AnTT shim source")
            source = shim_source.decode("utf-8")
        else:
            with TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / "win_ffi") as tmp:
                source = generate(Path(tmp) / "source").read_text(encoding="utf-8")
        signatures = dict(re.findall(
            r'unsafe extern "C" fn (rattle_shim_\w+)(\([^\n]*?\) -> [^{\n]+) \{', source))
        definitions = []
        for crossing in needed:
            shim = crossing.shim
            if shim.name not in signatures:
                raise LinkError(f"missing generated AnTT shim {shim.name}")
            adapter = build_adapter(crossing.name, shim.name, crossing.header,
                                    crossing.slices, signatures[shim.name])
            call = Relocation(adapter.call_offset, Field.NEAR, shim.symbol, 0)
            definitions.append(Definition(crossing.adapter, Contents.CODE, len(adapter.code),
                                          1, code=adapter.code, relocations=(call,)))
        return definitions, Foreign(source, tuple(c.shim for c in needed))
    except (OSError, ValueError, RuntimeError) as exc:
        raise LinkError(f"cannot generate AnTT adapters: {exc}") from exc
