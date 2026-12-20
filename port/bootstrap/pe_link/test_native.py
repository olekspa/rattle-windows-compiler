"""Exercise the emitted PE, including real Win64 transitions, in private dirs."""

import os
from pathlib import Path
from struct import pack
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from ..rt_object import Runtime, Symbol, SymbolKind as K
from ..runtime_ids import runtime_ids
from . import LinkError, link
from ._fixtures import MAIN, STATIC, code, data, obj, pointer, ref, word, zero
from .runtime import CALL_NAMES, INPUT_BOUNDS, SYSTEM_CALLS
from .test_image import PE

IDS = {name: key for key, name in runtime_ids().items()}
BOUNDS = b"\1" + word(2001)


class Probe:
    """Check each branch in the child and return the failing check number."""

    def __init__(self):
        self.body = bytearray()
        self.refs = []
        self.checks = 0

    def emit(self, text):
        self.body.extend(bytes.fromhex(text))

    def address(self, register, target):
        self.refs.append(ref(len(self.body), target, bytes([5, register])))
        self.body.extend(bytes([0x48 | ((register >> 3) << 2), 0x8d,
                                5 | ((register & 7) << 3)]) + bytes(4))

    def call(self, name):
        target = (b"\3\x09" + word(IDS[name]) if isinstance(name, str)
                  else bytes([3, name]))
        self.emit("e8")
        self.refs.append(ref(len(self.body), target))
        self.body.extend(bytes(4))

    def check(self, condition="74"):
        self.checks += 1
        self.emit(f"{condition} 03 b0 {self.checks:02x} c3")

    def image(self, *items):
        return link([obj(code(MAIN, bytes(self.body) + b"\x31\xc0\xc3", self.refs),
                         *items)], "app")


def execute(test, image, *args, env=None):
    with TemporaryDirectory(dir=Path(__file__).parent) as folder:
        exe = Path(folder) / "probe.exe"
        exe.write_bytes(image.data)
        result = subprocess.run([exe, *args], cwd=folder, timeout=10, capture_output=True,
                                env=env, creationflags=subprocess.CREATE_NO_WINDOW)
        test.assertEqual(result.returncode, 0, f"child status {result.returncode:#x}")
        return result


class Contracts(TestCase):
    def test_bridge_ids_and_unsupported_calls(self):
        self.assertEqual(list(SYSTEM_CALLS), [IDS[name] for name in CALL_NAMES])
        p = Probe()
        p.call("socket")
        with self.assertRaisesRegex(LinkError, rf"SYSTEM_CALL\({IDS['socket']}\) in app::main"):
            p.image()

    def test_missing_table_source_is_a_link_error(self):
        from .tables import TableSourceError
        p = Probe()
        p.address(3, b"\3\x0a\0")
        with patch(f"{__package__}.tables.table_definitions",
                   side_effect=TableSourceError("unavailable listing")):
            with self.assertRaisesRegex(LinkError, "table runtime: unavailable listing"):
                p.image()

    def test_missing_runtime_is_an_error(self):
        p = Probe()
        p.call(Runtime.MAP_PAGES)
        with patch("{}.native.OUT".format(__package__), Path(__file__).parent):
            with self.assertRaisesRegex(LinkError, "native"):
                p.image()


@skipUnless(os.name == "nt", "native Windows executable")
class NativeTests(TestCase):
    def test_remainder_bits(self):
        p = Probe()
        for wide in (False, True):
            def bits(number):
                return int.from_bytes(pack("<d" if wide else "<f", number), "little")

            tiny = 2.0 ** (-1074 if wide else -149)
            for a, b, expected in [
                (-7.5, 2.0, -1.5), (5.0, -2.0, 1.0), (-6.0, 3.0, -0.0),
                (7*tiny, 3*tiny, tiny), (1.0, tiny, 0.0),
                (2.0, float("inf"), 2.0), (float("inf"), 1.0, float("nan")),
                (-3.0, 0.0, -float("nan")), (1.0, float("nan"), float("nan")),
            ]:
                # Ignore unspecified upper bits of narrow operands.
                high = 0 if wide else 0xdeadbeef00000000
                p.body.extend(b"\x48\xbf" + word(high | bits(a)))
                p.body.extend(b"\x48\xbe" + word(high | bits(b)))
                p.emit("ba01000000" if wide else "31d2")
                p.call(Runtime.REMAINDER)
                p.body.extend(b"\x48\xb9" + word(bits(expected)))
                p.emit("4839c8")
                p.check()
        execute(self, p.image())

    def test_settings(self):
        p = Probe()
        p.address(3, b"\3\x08")
        p.emit("488d8380000000 483903")
        p.check()
        p.emit("48817b0800000010")  # 256 MiB of table space
        p.check()
        p.emit("48817b1000008000")  # 8 MiB default child stack
        p.check()
        p.emit("48833800")
        p.check()
        image = p.image()
        self.assertLess(len(image.data), 8192)
        execute(self, image)

    def test_static_table_fill(self):
        # recipes/src/format.rt: plain, no parameters, one word beneath
        # the descriptor, steps at unit 8. END returns scalar U8 (4*4+3).
        recipe, slots = (bytes([tag]) + word(100) for tag in (5, 8))
        plain = pack("<10H", 1, 0, 1, 0, 0, 0, 0, 8, 0, 19)
        holder = data(STATIC, zeros=16, pointers=[pointer(8, slots)])
        p = Probe()
        p.address(3, STATIC)
        p.address(6, slots)
        p.emit("488b4308 483b06")
        p.check()  # startup replaced &slot with its value
        p.emit("4885c0")
        p.check("75")
        p.emit("488378f801")  # U8 size
        p.check()
        execute(self, p.image((holder, code(recipe, plain), zero(slots, 8, kind=5))))

    def test_table_interning_with_native_services(self):
        # Two plain recipes intern the same nonzero constant via NUMBER
        # (step 4, four item units), into slot 1. END copies it to slot 0.
        # A correctly filled shared arena yields one address with value 42.
        plain = pack("<18H", 1, 0, 1, 0, 0, 0, 0, 8,
                     0x44, 9, 0, 0, 42, 0, 0, 0, 0, 9)
        p = Probe()
        groups = []
        for item, register in [(100, 3), (101, 6)]:
            static, recipe, slots = (bytes([tag]) + word(item) for tag in (1, 5, 8))
            holder = data(static, zeros=8, pointers=[pointer(0, slots, 8)])
            groups.append((holder, code(recipe, plain), zero(slots, 16, kind=5)))
            p.address(register, static)
        p.emit("488b03 483b06")
        p.check()
        p.emit("4885c0")
        p.check("75")
        p.emit("488378182a")
        p.check()
        p.address(3, BOUNDS)
        p.emit("48833b00")
        p.check("75")
        execute(self, p.image(*groups))

    def test_inputs_and_reports(self):
        p = Probe()
        p.address(3, BOUNDS)  # rbx points at {args,env,end,argv,envp,limit}
        p.emit("488b4318 488b10 483b13")
        p.check()  # *argv == args
        p.emit("488b5320 488d4820 4839ca")
        p.check()  # three arguments and a sentinel
        p.emit("48837af800")
        p.check()
        p.emit("488b0a 483b4b08")
        p.check()  # *envp == env
        p.emit("488b4b28 488379f800")
        p.check()
        p.emit("483b0b")
        p.check()  # limit == start of string block
        p.emit("488b7008 488b5308 4829f2 bf01000000")
        p.call("write")
        p.emit("488b7b08 488b7310 4829fe")
        p.call("report")
        image = p.image()
        self.assertEqual(image.rvas[INPUT_BOUNDS] % 4096, 0)
        arg = "two words \u03a9"
        result = execute(self, image, arg, "", env={**os.environ, "RT_PROBE": "\u03bb"})
        self.assertEqual(result.stdout, arg.encode() + b"\0\0")
        self.assertIn(b"RT_PROBE=\xce\xbb", result.stderr.split(b"\0"))
        self.assertTrue(result.stderr.endswith(b"\0"))

    def test_page_growth_and_failure(self):
        p = Probe()
        p.emit("31ff")
        p.call(Runtime.MAP_PAGES)
        p.emit("4885c0")
        p.check("75")
        p.emit("4889c3 4889c7 31f6")
        p.call(Runtime.UNMAP_PAGES)  # zero length is a no-op
        p.emit("48833b00")
        p.check()
        p.emit("c6032a 4889df be00100000 baff0f0000")
        p.call(Runtime.REMAP_PAGES)
        p.emit("4885c0")
        p.check()
        p.emit("4889df be00100000 ba01200000")
        p.call(Runtime.REMAP_PAGES)
        p.emit("4885c0")
        p.check("75")
        p.emit("80382a")
        p.check()
        p.emit("80b80020000000")
        p.check()
        p.emit("4889c7 be01200000")
        p.call(Runtime.UNMAP_PAGES)
        execute(self, p.image())

    def test_stage2_services(self):
        p = Probe()
        buf, vec, path, delay = (b"\1" + word(i) for i in (94, 95, 96, 97))
        p.address(7, STATIC)
        p.emit("beff010000")
        p.call("mkdir")
        p.emit("4885c0")
        p.check()
        p.address(7, STATIC)
        p.address(6, buf)
        p.call("lstat")
        p.emit("4885c0")
        p.check()
        p.address(7, path)
        p.emit("bec2000000 ba80010000")  # O_CREAT | O_EXCL | O_RDWR
        p.call("open")
        p.emit("4883f803")
        p.check("7d")
        p.emit("4889c3 4889df")
        p.address(6, STATIC)
        p.emit("ba05000000 31c9")
        p.call("pwrite64")
        p.emit("4883f805")
        p.check()
        p.emit("4889df")
        p.address(6, vec)
        p.emit("ba02000000")
        p.call("readv")
        p.emit("4883f805")
        p.check()
        p.address(6, buf)
        p.emit("66813e6162")
        p.check()
        p.emit("66817e086364")
        p.check()
        p.emit("807e0a65")
        p.check()
        p.emit("4889df")
        p.call("close")
        p.emit("31ff be80000000")
        p.address(2, buf)
        p.call("sched_getaffinity")
        p.emit("4883f808")
        p.check()
        p.address(6, buf)
        p.emit("48833e00")
        p.check("75")
        p.address(7, delay)
        p.emit("31f6")
        p.call("nanosleep")
        p.emit("4885c0")
        p.check()
        slots = word(0) + word(2) + word(0) + word(6)
        execute(self, p.image(data(STATIC, b"abcde\0"), data(path, b"abcde/file\0"),
                              zero(buf, 256), data(delay, word(0) + word(1000000)),
                              data(vec, slots, pointers=[pointer(0, buf), pointer(16, buf, 8)])))

    def test_file_workflow(self):
        p = Probe()
        buf, other = b"\1" + word(99), b"\1" + word(98)
        p.emit("bf9cffffff")
        p.address(6, STATIC)
        p.emit("bac2000000 b980010000")  # O_CREAT | O_EXCL | O_RDWR
        p.call("openat")
        p.emit("4883f803")
        p.check("7d")
        p.emit("4889c3 4889df")
        p.address(6, STATIC)
        p.emit("ba03000000 b907000000")
        p.call("pwrite64")
        p.emit("4883f803")
        p.check()
        p.emit("4889df")
        p.address(6, buf)
        p.emit("ba03000000 b907000000")
        p.call("pread64")
        p.emit("4883f803")
        p.check()
        p.address(6, buf)
        p.emit("813e61626300")
        p.check()
        # Verify the file length through all three upstream stat layouts,
        # including statx's fifth argument (R8 -> Win64 stack).
        for name in ("fstat", "newfstatat", "statx"):
            if name == "fstat":
                p.emit("4889df")
                p.address(6, buf)
            else:
                p.emit("bf9cffffff")
                p.address(6, STATIC)
                if name == "statx":
                    p.emit("31d2 b9ff070000")
                    p.address(8, buf)
                else:
                    p.address(2, buf)
                    p.emit("31c9")
            p.call(name)
            p.emit("4885c0")
            p.check()
            p.address(6, buf)
            p.emit("48837e280a" if name == "statx" else "48837e300a")
            p.check()
        p.emit("4889df be07000000 31d2")
        p.call("lseek")
        p.emit("4883f807")
        p.check()
        p.emit("4889df")
        p.address(6, buf)
        p.emit("ba10000000")
        p.call("read")
        p.emit("4883f803")
        p.check()
        p.emit("4889df")
        p.call("close")
        p.emit("4885c0")
        p.check()
        p.emit("4889df")
        p.call("close")
        p.emit("4883f8f7")  # full-width -EBADF
        p.check()
        p.emit("bf9cffffff 89fa")
        p.address(6, STATIC)
        p.address(1, other)
        p.emit("41b801000000")
        p.call("renameat2")
        p.emit("4885c0")
        p.check()
        p.emit("bf9cffffff")
        p.address(6, other)
        p.emit("31d2")
        p.call("unlinkat")
        p.emit("4885c0")
        p.check()
        execute(self, p.image(data(STATIC, b"abc\0"), data(other, b"def\0"), zero(buf, 256)))

    def test_directory_and_time(self):
        p = Probe()
        buf = b"\1" + word(99)
        p.address(7, STATIC)
        p.emit("be00000100 31d2")  # open(".", O_DIRECTORY)
        p.call("open")
        p.emit("4883f803")
        p.check("7d")
        p.emit("4889c3 4889c7")
        p.address(6, buf)
        p.emit("ba00100000")
        p.call("getdents64")
        p.emit("4883f818")
        p.check("7d")  # at least one aligned directory record
        p.emit("4889df")
        p.call("close")
        p.emit("4885c0")
        p.check()
        p.emit("31ff")
        p.address(6, buf)
        p.call("clock_gettime")
        p.emit("4885c0")
        p.check()
        p.address(7, buf)
        p.emit("31f6")
        p.call("gettimeofday")
        p.emit("4885c0")
        p.check()
        p.address(7, buf)
        p.emit("be10000000 31d2")
        p.call("getrandom")
        p.emit("4883f810")
        p.check()
        p.emit("bf00010000")
        p.call("exit_group")  # only the low byte is the status
        p.emit("0f0b")
        execute(self, p.image(data(STATIC, b".\0"), zero(buf, 4096)))

    def test_native_pointers_and_all_bindings(self):
        # Exercise the loader's DIR64 on the native path and a distinct
        # ADDR32NB for every bridge, including calls unused by this fixture.
        p = Probe()
        p.address(3, STATIC)
        p.emit("488b3b be03000000 ff5308 4883f803")
        p.check()
        msg = b"\1" + word(98)
        calls = ["report"] + [n for n in CALL_NAMES if n != "report"]
        ptrs = [pointer(0, msg)]
        for i, name in enumerate(calls, 1):
            ptrs.append(pointer(8*i, b"\3\x09" + word(IDS[name])))
        image = p.image(data(msg, b"abc", align=65536),
                        data(STATIC, zeros=8*len(ptrs), pointers=ptrs))
        self.assertEqual(image.rvas[Symbol(K.STATIC, 98)] % 65536, 0)
        self.assertEqual(len({image.rvas[Symbol(K.RUNTIME, runtime=Runtime.SYSTEM_CALL,
                                              argument=IDS[n])] for n in calls}), len(calls))
        self.assertTrue(PE(self, image).directory(5)[1])
        self.assertEqual(execute(self, image).stderr, b"abc")
