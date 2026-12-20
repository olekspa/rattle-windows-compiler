"""Read the PE independently, then run only the small test programs on Windows."""

from pathlib import Path
from struct import unpack_from
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
import os
import subprocess
import sys

from ..rt_object import ObjectError, Symbol, SymbolKind as K
from . import link, link_files, main_symbol
from ._fixtures import (HELPER, MAIN, STATIC, TLS, code, data, decl, full_object,
                        obj, pointer, ref, word, zero)


class PE:
    def __init__(self, test, image):
        self.data = image.data
        test.assertEqual(self.data[:2], b"MZ")
        pe, = unpack_from("<I", self.data, 60)
        sig, machine, n = unpack_from("<4sHH", self.data, pe)
        test.assertEqual((sig, machine), (b"PE\0\0", 0x8664))
        self.opt = pe + 24
        test.assertEqual(unpack_from("<H", self.data, self.opt)[0], 0x20b)
        self.base, = unpack_from("<Q", self.data, self.opt + 24)
        self.sections = {}
        end = 0
        for i in range(n):
            start = self.opt + 240 + i * 40
            name, size, rva, rawsize, raw, flags = unpack_from("<8sIIII12xI", self.data, start)
            test.assertGreaterEqual(rva, end)
            test.assertEqual((rva % 4096, raw % 512), (0, 0))
            test.assertLessEqual(raw + rawsize, len(self.data))
            test.assertNotEqual(flags & 0xa0000000, 0xa0000000)
            self.sections[name.rstrip(b"\0")] = (rva, rawsize, raw, flags)
            end = rva + size

    def directory(self, index):
        return unpack_from("<II", self.data, self.opt + 112 + 8 * index)

    def read(self, rva, size):
        for start, length, pos, _ in self.sections.values():
            if start <= rva and rva + size <= start + length:
                offset = pos + rva - start
                return self.data[offset:offset + size]
        raise AssertionError(f"unmapped RVA {rva:#x}")


def run_pe(test, image, expected):
    if os.name == "nt":
        with TemporaryDirectory(dir=Path(__file__).parent) as folder:
            path = Path(folder) / "fixture.exe"
            path.write_bytes(image.data)
            result = subprocess.run([path], cwd=folder, timeout=5, capture_output=True,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            test.assertEqual(result.returncode, expected, hex(result.returncode & 0xffffffff))


def indirect():
    # Load an ASLR-adjusted pointer from a variable, call it, read a byte
    # through another adjusted pointer at +8.
    table = data(STATIC, b"abc", 13, [pointer(0, HELPER), pointer(8, b"\1" + word(99), 3)],
                 align=64, kind=2)
    body = bytes.fromhex("4883ec08 488d1d00000000 ff13 488b5308 0202 4883c408 c3")
    app = obj(code(MAIN, body, [ref(4, STATIC, b"\5\3")]), imports=[decl(STATIC)])
    lib = obj(code(HELPER, bytes.fromhex("b820000000 c3")), table,
              data(b"\1" + word(99), b"abc\x0a"))
    return link([lib, app], "app")


class ImageTests(TestCase):
    def test_reader_to_pe(self):
        with TemporaryDirectory(dir=Path(__file__).parent) as folder:
            path = Path(folder) / "app.rto"
            path.write_bytes(full_object())
            image = link_files([path], "app", compiler="0123456789abcdef", max_type_depth=128)
            with self.assertRaisesRegex(ObjectError, "compiler stamp"):
                link_files([path], "app", compiler="ff" * 8)
            self.assertEqual(image.data, link_files([path], "app").data)
        self.assertEqual(list(image.rvas), [main_symbol("app")])
        pe = PE(self, image)
        self.assertEqual(pe.directory(5), (0, 0))
        self.assertIn(b"ExitProcess\0", image.data)
        run_pe(self, image, 42)

    def test_absolute_and_relative(self):
        image = indirect()
        pe = PE(self, image)
        main = image.rvas[main_symbol("app")]
        table = image.rvas[Symbol(K.STATIC, 100)]
        self.assertEqual(table % 64, 0)
        self.assertEqual(pe.read(main + 4, 3), b"\x48\x8d\x1d")
        self.assertEqual(main + 11 + int.from_bytes(pe.read(main + 7, 4), "little", signed=True),
                         table)
        self.assertEqual(unpack_from("<QQ", pe.read(table, 16)),
                         (pe.base + image.rvas[Symbol(K.FUNCTION, 42)],
                          pe.base + image.rvas[Symbol(K.STATIC, 99)] + 3))
        rva, size = pe.directory(5)
        self.assertEqual(unpack_from("<IIHH", pe.read(rva, size)),
                         (table, 12, 0xa000, 0xa008))
        run_pe(self, image, 42)

    def test_bss_and_tls(self):
        # Write a byte and read it back through r14 + RVA-derived address.
        body = bytes.fromhex("488d1500000000 41c604162a 420fb60432 c3")
        image = link([obj(code(MAIN, body, [ref(0, TLS, b"\5\2")]),
                          zero(TLS, 1 << 20, 65536, 4))], "app")
        pe = PE(self, image)
        self.assertEqual(pe.sections[b".bss"][1], 0)
        self.assertEqual(image.rvas[Symbol(K.THREAD_LOCAL, 101)] % 65536, 0)
        self.assertLess(len(image.data), 8192)
        run_pe(self, image, 42)

    @skipUnless(os.name == "nt", "native Windows executable")
    def test_byte_runtime(self):
        # fill first four bytes, copy forward, then overlap backwards.
        # Compare all eight, and verify unsigned ordering in both directions.
        for last, result in [(42, 0), (41, 1), (200, 255)]:
            buf, expected = STATIC, b"\1" + word(88)
            body, refs = bytearray(), []

            def address(op, target, reg):
                refs.append(ref(len(body), target, bytes([5, reg])))
                body.extend(bytes.fromhex(op) + bytes(4))

            def call(n, count):
                body.extend(b"\xba" + count.to_bytes(4, "little") + b"\xe8")
                refs.append(ref(len(body), bytes([3, n])))
                body.extend(bytes(4))

            body.extend(bytes.fromhex("4883ec08"))
            address("488d3d", buf, 7)
            body.extend(bytes.fromhex("be2a000000"))
            call(13, 4)
            address("488d35", buf, 6)
            body.extend(bytes.fromhex("488d7e04"))
            call(7, 4)
            address("488d35", buf, 6)
            # A forward copy of this overlapping range would smear 0x11.
            body.extend(bytes.fromhex("c60611"))
            body.extend(bytes.fromhex("488d7e01"))
            call(7, 7)
            address("488d3d", buf, 7)
            address("488d35", expected, 6)
            call(14, 8)
            body.extend(bytes.fromhex("4883c408 c3"))
            image = link([obj(code(MAIN, bytes(body), refs), zero(buf, 8),
                              data(expected, bytes([17, 17] + [42] * 5 + [last])))], "app")
            run_pe(self, image, result)

    def test_widest_local_and_markers(self):
        wide = b"\2" + word(102)
        targets = [TLS, wide] + [bytes([4, tag]) for tag in (3, 4, 5, 6)]
        table = data(STATIC, zeros=48, pointers=[pointer(i * 8, t) for i, t in enumerate(targets)])
        image = link([obj(code(MAIN, bytes(4), [ref(0, STATIC)]), table,
                          zero(TLS, 8, 8, 4), zero(wide, 16, 65536, 4))], "app")
        pe = PE(self, image)
        values = unpack_from("<6Q", pe.read(image.rvas[Symbol(K.STATIC, 100)], 48))
        small, large, start, end, first, align = [v - pe.base for v in values]
        self.assertEqual((start % 4096, end % 4096, first % 65536), (0, 0, 0))
        self.assertEqual((first, align), (large, 65536))
        self.assertTrue(start <= large < small < end)

    def test_baseline_frame_and_overflow_branch(self):
        # baseline/src/{prologue,codegen}.rt open_frame and lower_stack.
        prefix = bytes.fromhex("48896c24f8 488d6c24f8 488d45f0 4c39f8 0f8c")
        body = prefix + bytes(4) + bytes.fromhex("4889c4 b82a000000 4889ec 5d c3")
        image = link([obj(code(MAIN, body, [ref(len(prefix), b"\3\1")]))], "app")
        run_pe(self, image, 42)

    def test_descriptor_call(self):
        # The Rattle function pointer is one word past the code address.
        # Load r10 with it and call [r10-8], like runtime/src/thread.rt.
        descriptor, thunk = b"\7" + word(42), b"\6" + word(42)
        group = (code(thunk, b""), code(HELPER, bytes.fromhex("b82a000000 c3")),
                 data(descriptor, zeros=8, pointers=[pointer(0, thunk)]))
        table = data(STATIC, zeros=8, pointers=[pointer(0, descriptor, 8)])
        body = bytes.fromhex("4883ec08 4c8d1500000000 4d8b12 41ff52f8 4883c408 c3")
        image = link([obj(code(MAIN, body, [ref(4, STATIC, b"\5\x0a")]), table, group)], "app")
        run_pe(self, image, 42)

    def test_standalone_adapter(self):
        with TemporaryDirectory(dir=Path(__file__).parent) as folder:
            src = Path(folder) / "app.object"
            out = Path(folder) / "output.exe"
            src.write_bytes(full_object())

            def invoke():
                return subprocess.run(
                    [sys.executable, "-B", "-m", "port.bootstrap.pe_link",
                     "--main-crate", "app", "-o", out, src],
                    cwd=Path(__file__).resolve().parents[3], capture_output=True, timeout=10,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

            success = invoke()
            self.assertEqual(success.returncode, 0, success.stderr)
            data = out.read_bytes()
            self.assertEqual(data, link_files([src], "app").data)
            self.assertNotEqual(invoke().returncode, 0)
            self.assertEqual(out.read_bytes(), data)
            out.unlink()
            src.write_bytes(b"truncated")
            self.assertNotEqual(invoke().returncode, 0)
            self.assertFalse(out.exists())
