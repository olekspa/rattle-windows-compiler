"""Vectors from object/src/relocation.rt and link/tests/src/stubs.rt."""

from struct import unpack_from
from unittest import TestCase

from ..rt_object import Field as F, Symbol, SymbolKind as K
from . import LinkError, link, main_symbol
from ._fixtures import HELPER, MAIN, STATIC, code, data, obj, pointer, ref, u32, word
from .relocate import patch
from .test_image import PE, run_pe


class RelocationTests(TestCase):
    def test_small_upstream_vector(self):
        # First 12 bytes of a_small_executable_has_no_stubs. "first" has
        # 24 bytes and sits in a 32-byte slot just before "next".
        body = bytes.fromhex("e8 00000000 4c8d25 00000000") + bytes(12)
        image = link([obj(code(MAIN, body, [ref(1, HELPER), ref(5, HELPER, b"\5\x0c")]),
                          code(HELPER))], "app")
        rva = image.rvas[main_symbol("app")]
        pe = PE(self, image)
        self.assertEqual(pe.read(rva, 12), bytes.fromhex("e8 1b000000 4c8d25 14000000"))
        self.assertEqual(pe.read(rva + 24, 8), b"\xcc" * 8)

    def test_distance_halves_negative_and_positive(self):
        for base, target in [(0x2000, 0x1000), (0, (1 << 43) + 23), (1 << 41, 3)]:
            b = bytearray(26)
            for offset, field in [(0, F.FAR_LOW), (14, F.FAR_HIGH),
                                  (18, F.WORD_LOW), (22, F.WORD_HIGH)]:
                patch(b, offset, base + offset, target, field)
            lo = int.from_bytes(b[:4], "little")
            hi = int.from_bytes(b[14:18], "little", signed=True)
            self.assertLess(lo, 1 << 31)
            self.assertEqual(base + 4 + lo + (hi << 31), target)
            self.assertEqual(base + 18 + int.from_bytes(b[18:], "little", signed=True), target)

    def test_or_stub_boundary_and_preserved_bytes(self):
        for distance in [-0x80000000, -0x7fffffff, 0x7fffffff, 0x80000000]:
            for field in (F.NEAR_OR_STUB, F.ADDRESS_OR_STUB):
                b = bytearray.fromhex("4c8d25 0000aaaa")
                place = 1 << 34
                target = place + field.width + distance
                patch(b, 0, place, target, field, 92)
                if abs(distance) <= 0x7fffffff:
                    self.assertEqual(b[field.width - 4:field.width], u32(distance & 0xffffffff))
                    if field == F.ADDRESS_OR_STUB:
                        self.assertEqual(b[:3], b"\x4c\x8d\x25")
                elif field == F.NEAR_OR_STUB:
                    self.assertEqual(b[:4], u32(92))
                else:
                    self.assertEqual(b, b"\xe9" + u32(92) + b"\xaa\xaa")
        with self.assertRaisesRegex(LinkError, "out of range"):
            patch(bytearray(4), 0, 0, 1 << 33, F.NEAR)

    def test_native_backward_call_and_negative_recipe_word(self):
        body = bytes.fromhex("4883ec08 e800000000 4883c408 c3")
        recipe = b"\5" + word(42)
        refs = [ref(0, HELPER, b"\3"), ref(4, HELPER, b"\4")]
        image = link([obj(code(HELPER, b"\xb8\x2a\0\0\0\xc3"),
                          code(recipe, bytes(8), refs),
                          code(MAIN, body, [ref(5, HELPER)]))], "app")
        pe = PE(self, image)
        self.assertEqual(pe.read(image.rvas[Symbol(K.RECIPE, 42)], 8),
                         (-16).to_bytes(8, "little", signed=True))
        self.assertEqual(pe.directory(5), (0, 0))
        run_pe(self, image, 42)

    def test_pointer_pages_padding_and_load_address(self):
        storage = data(STATIC, b"abc", 4101, [pointer(3, b"\4\0"), pointer(4096, MAIN)])
        image = link([obj(code(MAIN, bytes(4), [ref(0, STATIC)]), storage)], "app")
        pe = PE(self, image)
        start = image.rvas[Symbol(K.STATIC, 100)]
        self.assertEqual(pe.read(start, 12), b"abc" + word(pe.base) + b"\0")
        self.assertEqual(pe.read(start + 4096, 8), word(pe.base + image.rvas[main_symbol("app")]))
        reloc = pe.read(*pe.directory(5))
        self.assertEqual(len(reloc), 24)
        for offset, page, field in [(0, start, 3), (12, start + 4096, 0)]:
            self.assertEqual(unpack_from("<IIHH", reloc, offset), (page, 12, 0xa000 + field, 0))
