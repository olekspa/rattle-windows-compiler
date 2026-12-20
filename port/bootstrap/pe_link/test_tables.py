"""Upstream private table ABI definitions and an executable tag round trip."""

import os
from struct import pack_into
from unittest import TestCase, skipUnless

from ..rt_object import Contents, Field, Runtime, SymbolKind as K
from . import link
from ._fixtures import MAIN, STATIC, code, data, obj, ref, word
from .tables import TABLE_INDICES, table_definitions
from .test_image import run_pe


VALUE = b"\x01" + word(102)


def table_runtime(index):
    return bytes((K.RUNTIME, Runtime.TABLE, index))


class TableDefinitionTests(TestCase):
    def test_upstream_definition_set_and_depth_limit(self):
        definitions = table_definitions(128)
        self.assertEqual(len(definitions), 123)
        indices = tuple(d.symbol.argument for d in definitions)
        self.assertEqual(set(indices), TABLE_INDICES)
        self.assertEqual(indices[:120], tuple(range(120)))
        self.assertEqual(indices[-3:], (253, 254, 255))

        builtin = definitions[120]
        self.assertEqual(builtin.contents, Contents.CONSTANT)
        self.assertEqual(builtin.align, 8)
        self.assertGreater(len(builtin.runs[0].data), 1000)
        self.assertEqual(builtin.pointers, ())

        deeper = table_definitions(129)
        changed = [a.symbol.argument for a, b in zip(definitions, deeper)
                   if a.code is not None and a.code != b.code]
        self.assertTrue(changed, "LoadLimit values must reflect max_type_depth")
        self.assertTrue(all(a.code == b.code for a, b in zip(definitions, deeper)
                            if a.symbol.argument not in changed))

    def test_relocations_name_supported_runtime_symbols(self):
        definitions = table_definitions(128)
        targets = [r.target for d in definitions for r in d.relocations]
        table_targets = {r.argument for r in targets if r.runtime is Runtime.TABLE}
        self.assertTrue(table_targets)
        self.assertLessEqual(table_targets, TABLE_INDICES)
        self.assertIn(253, table_targets)
        self.assertTrue(any(r.runtime is Runtime.SETTINGS for r in targets))
        self.assertTrue(any(r.runtime is Runtime.OVERFLOW for r in targets))

        read_variant = definitions[-2]
        self.assertTrue(any(r.field is Field.NEAR and r.target.runtime is Runtime.TABLE
                            and r.target.argument == 4 for r in read_variant.relocations))
        for definition in definitions:
            for relocation in definition.relocations:
                if relocation.field is Field.ADDRESS:
                    self.assertIsNotNone(relocation.register)
                    self.assertGreaterEqual(relocation.register, 0)
                    self.assertLessEqual(relocation.register, 15)
                    code = definition.code
                    at = relocation.offset
                    self.assertEqual(code[at + 1], 0x8D)
                    rex, modrm = code[at], code[at + 2]
                    register = ((modrm >> 3) & 7) | (((rex >> 2) & 1) << 3)
                    self.assertEqual(relocation.register, register)
                elif relocation.field is Field.NEAR:
                    self.assertIn(definition.code[relocation.offset - 1], (0xE8, 0xE9))

    @skipUnless(os.name == "nt", "executes the generated PE on Windows")
    def test_native_write_then_read_enum_tag(self):
        # This matches the upstream table layout: ENUM flag at INFO+3, tag size
        # at INFO+1, tag offset -24, and tag lookup words from FIRST_OFFSET.
        layout = bytearray(128)
        pointer = 64
        layout[pointer - 15] = 1  # TAG_SIZE
        layout[pointer - 13] = 4  # ENUM
        pack_into("<Q", layout, pointer - 24, 0)  # NICHE_OFFSET / tag offset
        pack_into("<H", layout, pointer - 10, 0)  # FIELD_COUNT
        pack_into("<H", layout, pointer - 56, 0)  # LOWEST
        pack_into("<H", layout, pointer - 54, 2)  # TAGGED_COUNT
        pack_into("<H", layout, pointer - 52, 0xFFFF)  # UNTAGGED
        pack_into("<Q", layout, pointer - 48, 0)  # FIRST_TAG

        body = bytes.fromhex(
            "488d3d00000000 4883c740 488d3500000000 ba01000000 e800000000 "
            "488d3d00000000 4883c740 488d3500000000 e800000000 3c01 7506 "
            "b82a000000 c3 b82b000000 c3"
        )
        image = link([obj(
            code(MAIN, body, [
                ref(0, STATIC, b"\x05\x07"),
                ref(11, VALUE, b"\x05\x06"),
                ref(24, table_runtime(255)),
                ref(28, STATIC, b"\x05\x07"),
                ref(39, VALUE, b"\x05\x06"),
                ref(47, table_runtime(254)),
            ]),
            data(STATIC, bytes(layout)),
            data(VALUE, b"\x00", kind=2),
        )], "app")
        run_pe(self, image, 42)


if __name__ == "__main__":
    import unittest
    unittest.main()
