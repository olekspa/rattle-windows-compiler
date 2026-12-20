"""Check byte-for-byte MSVC linking of the retained stage0 memory COFF."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import time


PORT = Path(__file__).resolve().parents[1]
OUT = PORT / "out"
COFF = OUT / "memory.obj"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check_amd64_dll(data: bytes) -> None:
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise RuntimeError("linker output is not a DOS/PE image")
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_offset + 24 > len(data) or data[pe_offset : pe_offset + 4] != b"PE\0\0":
        raise RuntimeError("linker output has no valid PE signature")
    machine, _, _, _, _, _, characteristics = struct.unpack_from(
        "<HHIIIHH", data, pe_offset + 4
    )
    if machine != 0x8664:
        raise RuntimeError(f"expected AMD64 PE machine 0x8664, got 0x{machine:04x}")
    if not characteristics & 0x2000:
        raise RuntimeError("linker output is not marked as a DLL")


def link_once(linker: Path, workdir: Path, obj: bytes) -> bytes:
    local_coff = workdir / COFF.name
    local_coff.write_bytes(obj)
    command = [
        str(linker),
        "/nologo",
        "/dll",
        "/noentry",
        "/nodefaultlib",
        "/machine:x64",
        "/Brepro",
        "/incremental:no",
        "/export:memcpy",
        "/export:memset",
        "/out:memory.dll",
        local_coff.name,
    ]
    env = os.environ.copy()
    for name in ("LINK", "_LINK_"):
        env.pop(name, None)
    env.update(TEMP=str(workdir), TMP=str(workdir))
    result = subprocess.run(command, cwd=workdir, env=env, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(
            f"link failed in {workdir} (exit {result.returncode}):\n"
            f"{result.stdout}{result.stderr}"
        )
    image = (workdir / "memory.dll").read_bytes()
    check_amd64_dll(image)
    return image


def main() -> None:
    linker_file = OUT / "linker.txt"
    if not COFF.is_file():
        raise FileNotFoundError(f"stage0 runtime COFF not found: {COFF}")
    if not linker_file.is_file():
        raise FileNotFoundError(f"stage0 linker path not found: {linker_file}")

    linker = Path(linker_file.read_text(encoding="utf-8").strip())
    if not linker.is_file():
        raise FileNotFoundError(f"MSVC linker not found: {linker}")

    original = COFF.read_bytes()
    with tempfile.TemporaryDirectory(prefix="rattle-repro-link-") as scratch:
        root = Path(scratch)
        first_dir = root / "first"
        second_dir = root / "second"
        first_dir.mkdir()
        second_dir.mkdir()

        first = link_once(linker, first_dir, original)
        # A wall-clock PE timestamp could otherwise pass by chance.
        time.sleep(1.1)
        second = link_once(linker, second_dir, original)

    print(f"input: {COFF}")
    print(f"input_sha256: {sha256(original)}")
    print(f"first_sha256: {sha256(first)}")
    print(f"second_sha256: {sha256(second)}")
    print(f"output_bytes: {len(first)}")
    if first != second:
        mismatch = next(
            (i for i, pair in enumerate(zip(first, second)) if pair[0] != pair[1]),
            min(len(first), len(second)),
        )
        raise RuntimeError(
            f"link outputs differ at byte {mismatch} "
            f"(lengths {len(first)} and {len(second)})"
        )
    print("PASS: independent AMD64 DLL links are byte-identical")
    print(
        "scope: retained stage0 runtime memory.obj linked with MSVC /Brepro "
        "as a no-entry DLL. This does not test an application COFF, compiler "
        "rebuild, runtime behavior, or reproducibility across linker/toolchain versions"
    )


if __name__ == "__main__":
    main()
