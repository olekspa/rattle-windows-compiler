"""Private Win64 thread ABI layout and native behavior tests."""

from pathlib import Path
from tempfile import TemporaryDirectory
import os
import subprocess
from unittest import TestCase, skipUnless

from ..rt_object import Runtime, SymbolKind as K
from . import link
from ._fixtures import (HELPER, MAIN, STATIC, TLS, code, data, obj, pointer,
                        ref, word, zero)
from .resolve import resolve
from .threads import THREADS, THREAD_OBJECTS, validate_threads


def _program(tls_alignment=1, runtimes=(Runtime.SPAWN,)):
    refs = [ref(0, TLS, b"\x05\x0a")]
    refs.extend(ref(8, bytes((K.RUNTIME, int(runtime)))) for runtime in runtimes)
    body = b"\x4c\x8d\x15\0\0\0\0\xe8\0\0\0\0\xc3"
    return resolve([obj(code(MAIN, body, refs),
                        zero(TLS, 1, tls_alignment, kind=4))], "app")


def _native_fixture():
    """A parent waits while one Rattle child writes isolated TLS and wakes it."""
    runtime = lambda item: bytes((K.RUNTIME, int(item)))
    body, refs, labels, branches = bytearray(), [], {}, []

    def address(opcode, target, register):
        start = len(body)
        body.extend(bytes.fromhex(opcode))
        refs.append(ref(start, target, bytes((5, register))))
        body.extend(bytes(4))

    def call(target):
        body.append(0xE8)
        refs.append(ref(len(body), target, b"\0"))
        body.extend(bytes(4))

    def branch(opcode, label):
        body.extend(bytes.fromhex(opcode))
        branches.append((len(body), label))
        body.append(0)

    def mark(label):
        labels[label] = len(body)

    # Direct Rattle code passes a descriptor one word after its code pointer.
    body.extend(bytes.fromhex("4883ec08"))  # Align the private call sites for Win64.
    address("488d3d", b"\7" + word(42), 7)
    body.extend(bytes.fromhex("4883c708"))
    address("488d35", STATIC, 6)
    body.extend(bytes.fromhex("ba00001000"))  # one MiB stack
    call(runtime(Runtime.SPAWN))
    body.extend(bytes.fromhex("4885c0"))
    branch("74", "failed")

    mark("wait_loop")
    address("4c8d15", STATIC, 10)
    body.extend(bytes.fromhex("418b02 85c0"))
    branch("75", "completed")
    address("488d3d", STATIC, 7)
    body.extend(bytes.fromhex("31f6 31d2 31c9"))  # expected=0, untimed, ns=0
    call(runtime(Runtime.WAIT))
    branch("eb", "wait_loop")

    mark("completed")
    address("4c8d15", STATIC, 10)
    body.extend(bytes.fromhex("418b02 83f801"))
    branch("75", "failed")
    body.extend(bytes.fromhex("41837a0400"))
    branch("75", "failed")
    address("4c8d15", TLS, 10)
    body.extend(bytes.fromhex("41803a00"))
    branch("75", "failed")

    body.extend(bytes.fromhex("b82a000000"))
    body.extend(bytes.fromhex("4883c408"))
    body.append(0xC3)
    mark("failed")
    body.extend(bytes.fromhex("b801000000"))
    body.extend(bytes.fromhex("4883c408"))
    body.append(0xC3)
    for displacement_at, label in branches:
        displacement = labels[label] - (displacement_at + 1)
        if not -128 <= displacement <= 127:
            raise AssertionError(f"short branch to {label} is out of range")
        body[displacement_at] = displacement & 0xFF

    child, child_refs = bytearray(), []
    child.extend(bytes.fromhex("4c8d15"))
    child_refs.append(ref(0, TLS, bytes((5, 10))))
    child.extend(bytes(4))
    child.extend(bytes.fromhex("43803c3200"))  # child TLS byte must start zero
    child.extend(bytes.fromhex("7507"))         # otherwise skip the TLS write
    child.extend(bytes.fromhex("43c6043241"))  # private copy only
    child.extend(bytes.fromhex("eb04"))
    child.extend(bytes.fromhex("f0ff4704"))     # shared failure count
    child.extend(bytes.fromhex("f0ff07"))       # publish completion
    child.extend(bytes.fromhex("beffffff7f"))   # wake all waiters
    child.extend(bytes.fromhex("4883ec08"))     # align Win64 call
    child.append(0xE8)
    child_refs.append(ref(len(child), runtime(Runtime.WAKE), b"\0"))
    child.extend(bytes(4))
    child.extend(bytes.fromhex("4883c408 c3"))

    thunk = b"\6" + word(42)
    descriptor = b"\7" + word(42)
    descriptor_data = data(descriptor, zeros=8, pointers=[pointer(0, thunk)])
    return obj(code(MAIN, bytes(body), refs), code(thunk, b""),
               code(HELPER, bytes(child), child_refs), descriptor_data,
               zero(STATIC, 8, 4), zero(TLS, 1, 1, kind=4))


class ThreadTests(TestCase):
    def test_thread_service_bindings(self):
        self.assertEqual(THREADS, {
            Runtime.SPAWN: "rt_spawn",
            Runtime.WAIT: "rt_wait",
            Runtime.WAKE: "rt_wake",
        })
        self.assertEqual(THREAD_OBJECTS, ("spawn.obj", "spawn_abi.obj", "wait.obj"))

    def test_spawn_tls_alignment_limit(self):
        validate_threads(_program(4096))
        with self.assertRaisesRegex(ValueError, "exceeds the 4096-byte alignment"):
            validate_threads(_program(8192))
        # Wait/wake alone do not allocate a per-thread TLS copy.
        validate_threads(_program(8192, (Runtime.WAIT, Runtime.WAKE)))

    @skipUnless(os.name == "nt", "native Windows runtime")
    def test_spawn_wait_wake_and_tls_isolation(self):
        image = link([_native_fixture()], "app")
        with TemporaryDirectory(dir=Path(__file__).parent) as folder:
            executable = Path(folder) / "thread-fixture.exe"
            executable.write_bytes(image.data)
            result = subprocess.run(
                [executable], cwd=folder, timeout=15, capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(result.returncode, 42,
                         (result.stdout + result.stderr).decode(errors="replace"))
