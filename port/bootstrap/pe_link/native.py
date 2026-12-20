"""Let MSVC lay out the Windows objects around reserved Rattle sections.

The COFF object only describes sizes, loader fixups and bridge bindings. We
patch the Rattle payload after LINK chooses the RVAs, so even split relative
fields use exactly the same implementation as the standalone PE writer.
"""

from pathlib import Path
from struct import pack, pack_into, unpack_from
from subprocess import run, TimeoutExpired
from tempfile import TemporaryDirectory
import os

from ..rt_object import Marker, Runtime
from .runtime import EXTRA_CALLS, CALL_NAMES, INPUT_BOUNDS, PAGES, SYSTEM_CALLS
from .resolve import LinkError
from .threads import THREAD_OBJECTS, THREADS, validate_threads

OUT = Path(__file__).resolve().parents[2] / "out"
NAMES = {b".text": b".rtcode", b".rdata": b".rtconst", b".data": b".rtdata",
         b".bss": b".rtzero"}


def _coff(sections, names, sites, tls):
    # ADDR32NB entries expose native RVAs without parsing a localized map.
    # ADDR64 at each pointer requests a loader fixup. Replace its initial
    # address (rt_entry) with the real VA after final placement.
    strings = bytearray(4)
    symbols = bytearray()

    def symbol(name, section=0, offset=0):
        field = pack("<II", 0, len(strings))
        strings.extend(name.encode("ascii") + b"\0")
        symbols.extend(pack("<8sIhHBB", field, offset, section, 0, 2, 0))

    symbol("rt_entry", 1)
    for name in names:
        symbol(name)
    for index, sec in enumerate(sections, 1):
        if sec.name == b".bss":
            symbol("rt_tlslo", index, tls[0])
            symbol("rt_tlshi", index, tls[1])

    count = len(sections) + 1
    info = bytearray(20 + count * 40)

    def section(index, name, size, flags, relocs):
        raw = 0
        if not flags & 0x80:
            raw = len(info)
            info.extend(bytes(size))
        start = len(info) if relocs else 0
        n = len(relocs)
        if n >= 0xffff:
            flags |= 0x01000000  # IMAGE_SCN_LNK_NRELOC_OVFL
            info.extend(pack("<IIH", n + 1, 0, 0))
        for offset, sym, kind in relocs:
            info.extend(pack("<IIH", offset, sym, kind))
        pack_into("<8sIIIIIIHHI", info, 20 + index * 40, name, 0, 0, size, raw,
                  start, 0, min(n, 0xffff), 0, flags)

    for i, sec in enumerate(sections):
        pointers = [(p, 0, 1) for p in sites] if sec.name == b".data" else []
        section(i, NAMES[sec.name], sec.size, sec.flags, pointers)
    section(count - 1, b".rtbind", len(names) * 4, 0x40000040,
            [(i * 4, i + 1, 3) for i in range(len(names))])
    pack_into("<HHIIIHH", info, 0, 0x8664, count, 0, len(info), len(symbols) // 18, 0, 0)
    pack_into("<I", strings, 0, len(strings))
    info.extend(symbols)
    info.extend(strings)
    return info


def _link(coff, objects, libs, stack, base, alignment, foreign):
    if os.name != "nt":
        raise LinkError("native Windows runtime requires MSVC on Windows")
    try:
        linker = Path((OUT / "linker.txt").read_text().strip())
        sdk = Path((OUT / "kernel.txt").read_text().strip()).parent
        if not linker.is_absolute() or not sdk.is_absolute():
            raise LinkError("expected absolute MSVC and Windows SDK paths")
        with TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            folder = Path(tmp)
            (folder / "layout.obj").write_bytes(coff)
            args = [linker, "/nologo", "/subsystem:console",
                    "/incremental:no", "/Brepro", "/dynamicbase",
                    f"/base:{base:#x}", f"/stack:{stack},{stack}", "/out:linked.exe"]
            if foreign is None:
                args.extend(["/nodefaultlib", "/entry:rt_entry"])
            else:
                from ..win_ffi.build import link_args
                try:
                    args.extend(link_args(folder, linker, sdk, foreign.source))
                except ValueError as exc:
                    raise LinkError(str(exc)) from exc
                # Use the CRT implementations with Rust's std library.
                objects.discard("memory.obj")
            if alignment > 4096:
                args.append(f"/align:{alignment}")
            args.extend(["layout.obj", *(OUT / o for o in sorted(objects)),
                         *(sdk / lib for lib in sorted(libs))])
            result = run(args, cwd=tmp, timeout=60, capture_output=True,
                         creationflags=0x08000000,
                         env={**{k: v for k, v in os.environ.items()
                                 if k.upper() not in ("LINK", "_LINK_")},
                              "TEMP": tmp, "TMP": tmp})
            if result.returncode:
                detail = (result.stdout + result.stderr).decode(errors="replace")
                raise LinkError(f"native MSVC link failed: {detail.strip()}")
            return bytearray((folder / "linked.exe").read_bytes())
    except (OSError, TimeoutExpired) as exc:
        raise LinkError(f"native runtime tools or inputs unavailable: {exc}") from exc


def bind(program, sections, sites, markers, base, stack, max_file, max_image):
    """Set section RVAs and file offsets. Return PE, native bindings and IAT."""
    objects, libs = set(), {"kernel32.lib"}
    bindings = {}
    names = ["__imp_ExitProcess"]
    if INPUT_BOUNDS in program.runtime:
        objects.update(("inputs.obj", "memory.obj"))
        libs.add("shell32.lib")
        names.append("rt_prepare_inputs")
    if any(s.runtime in THREADS for s in program.runtime):
        try:
            validate_threads(program)
        except ValueError as exc:
            raise LinkError(str(exc)) from exc
        objects.update(THREAD_OBJECTS)
        libs.add("synchronization.lib")
    for s in program.runtime:
        if s.runtime in PAGES:
            objects.add("pages.obj")
            bindings[s] = PAGES[s.runtime]
        elif s.runtime == Runtime.SYSTEM_CALL:
            objects.update(("syscalls.obj", "memory.obj", "fileio.obj", "paths.obj",
                            "time_win.obj", "stat_win.obj", "dirents.obj"))
            libs.add("bcrypt.lib")
            if s.argument in EXTRA_CALLS:
                objects.update(("stage2.obj", "stage2_abi.obj"))
                bindings[s] = EXTRA_CALLS[s.argument]
            else:
                bindings[s] = SYSTEM_CALLS[s.argument]
        elif s.runtime in THREADS:
            bindings[s] = THREADS[s.runtime]
    if program.foreign:
        bindings.update((d.symbol, d.name) for d in program.foreign.shims)
    names.extend(bindings.values())
    if "syscalls.obj" in objects:
        # rtxNNN names are positional. Reject a stale bridge manifest.
        expected = [f'case {key}ull: return "{label}"; // {name}'
                    for (key, label), name in zip(SYSTEM_CALLS.items(), CALL_NAMES, strict=True)]
        try:
            actual = (OUT / "syscalls.inc").read_text(encoding="ascii").splitlines()
        except OSError as exc:
            raise LinkError(f"missing native syscall manifest: {exc}") from exc
        if actual != expected:
            raise LinkError("native syscall manifest disagrees with the private ABI")

    if sum(s.disk_size for s in sections) > max_file:
        raise LinkError("initialized PE exceeds file size limit")
    if sum(s.size for s in sections) > max_image:
        raise LinkError("image too large for direct x64 addressing")
    alignment = max(4096, max(d.align for d in program.definitions))
    tls = (markers[Marker.LOCALS_START], markers[Marker.LOCALS_END])
    data = _link(_coff(sections, names, sites, tls), objects, libs, stack, base,
                 alignment, program.foreign)
    pe, = unpack_from("<I", data, 60)
    count, = unpack_from("<H", data, pe + 6)
    opt = pe + 24
    if (unpack_from("<Q", data, opt + 24)[0] != base or
            unpack_from("<I", data, opt + 56)[0] > max_image or len(data) > max_file):
        raise LinkError("unexpected native PE base or image size")
    found = {}
    for i in range(count):
        name, size, rva, length, raw, flags = unpack_from("<8sIIII12xI", data, opt + 240 + 40*i)
        found[name.rstrip(b"\0")] = (rva, raw, size, length, flags)
    for s in sections:
        s.rva, s.raw, size, length, flags = found[NAMES[s.name]]
        if (size < s.size or length < s.disk_size or s.rva % alignment
                or (flags ^ s.flags) & 0xe0000000):
            raise LinkError(f"unexpected native section layout for {s.name!r}")
    values = unpack_from(f"<{len(names)}I", data, found[b".rtbind"][1])
    addresses = dict(zip(names, values, strict=True))
    if not all(addresses.values()):
        raise LinkError("missing Windows runtime address")
    return data, {s: addresses[n] for s, n in bindings.items()}, addresses
