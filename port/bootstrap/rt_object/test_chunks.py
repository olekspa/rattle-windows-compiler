"""Small hand-assembled Object::to_chunks cases, including valid outer checksums."""

from struct import pack
from unittest import TestCase

from . import Contents, Field, Marker, ObjectError, Runtime, SymbolKind, parse_chunks
from ._wire import checksum


def word(n):
    return pack("<Q", n)


def half(n):
    return pack("<I", n)


def checked(payload):
    return payload + word(checksum(payload))


def blob(data):
    return half(len(data)) + data


def chunks(*groups, imports=b"\0", lengths=None, sums=None):
    blocks = [checked(g) for g in groups]
    if lengths is None:
        lengths = b"".join(word(len(b)) for b in blocks)
    if sums is None:
        sums = b"".join(b[-8:] for b in blocks)
    index = checked(imports + blob(lengths) + blob(sums))
    return b"".join(blocks) + index + checked(half(len(index)))


FUNCTION = b"\0" + word(42)
STATIC = b"\1" + word(42)
DETAILS = b"\1x" + blob(b"abc")
CODE = b"\0" + blob(b"\xc3") + b"\0"
ZERO = b"\3" + word(12) + word(4)
GROUP = b"\1" + FUNCTION + DETAILS + CODE


def one(contents):
    return chunks(b"\1" + STATIC + DETAILS + contents)


class ChunkTests(TestCase):
    def test_checksum_boundaries(self):
        # Independent lane-by-lane evaluation of encoding/specs/Checksum.antt.
        for n, value in [(0, 0x28C26FCAB913297B), (31, 0x28B2C7151297BA5B),
                         (32, 0xA5AF09189F9D3E00), (33, 0x10D3C3C9EFE6E7CB),
                         (64, 0x015BCC55B4158FBB)]:
            self.assertEqual(checksum(bytes(range(n))), value)

    def test_empty_and_grouped(self):
        self.assertEqual(parse_chunks(chunks()).blocks, ())
        group = b"\2" + FUNCTION + DETAILS + CODE + STATIC + DETAILS + ZERO
        obj = parse_chunks(chunks(group, GROUP))
        self.assertEqual(len(obj.blocks), 2)
        self.assertEqual(len(obj.functions), 2)
        self.assertEqual(obj.statics[0].align, 4)
        self.assertEqual(obj.statics[0].size, 12)
        self.assertEqual([d.symbol.key for d in obj.definitions], [672, 673, 672])
        self.assertEqual(obj.blocks[1].file_offset, len(group) + 8)

    def test_empty_label_and_duplicate_imports(self):
        label = b"\1\6" + word(42) + DETAILS + b"\0" + blob(b"") + b"\0"
        obj = parse_chunks(chunks(label, GROUP, imports=b"\2" + (STATIC + DETAILS) * 2))
        self.assertEqual(obj.definitions[0].code, b"")
        self.assertEqual(len(obj.imports), 2)
        self.assertEqual(obj.imports[0], obj.imports[1])
        self.assertNotEqual(obj.imports[0].file_offset, obj.imports[1].file_offset)
        self.assertEqual([s.kind for s in obj.symbols],
                         [SymbolKind.THUNK, SymbolKind.FUNCTION, SymbolKind.STATIC])

    def test_symbols_and_runtime_numbers(self):
        symbols = [bytes([k]) + word(42) for k in (0, 1, 2, 5, 6, 7, 8)]
        symbols += [bytes([4, i]) for i in range(7)]
        symbols += [bytes([3, i]) + {9: word(2**64 - 1), 10: b"\xff"}.get(i, b"")
                    for i in range(17)]
        decls = b"".join(s + DETAILS for s in symbols)
        obj = parse_chunks(chunks(imports=bytes([len(symbols)]) + decls))
        found = [d.symbol for d in obj.imports]
        self.assertEqual({s.kind for s in found}, set(SymbolKind))
        self.assertEqual([s.marker for s in found[7:14]], list(Marker))
        self.assertEqual([s.runtime for s in found[14:]], list(Runtime))
        numbers = [*range(9), 15 + 2 * (2**64 - 1), 526, *range(9, 15)]
        self.assertEqual([s.key for s in found[14:]], [16 * n + 3 for n in numbers])
        self.assertEqual(len({s.key for s in found}), len(found))

    def test_compact_lengths_and_foreign(self):
        name = "é" * 128
        long = b"\xff" + half(256) + name.encode()
        imports = b"\xff" + half(255) + (FUNCTION + long + blob(b"")) * 255
        obj = parse_chunks(chunks(imports=imports))
        self.assertEqual(len(obj.imports), 255)
        self.assertEqual(obj.imports[-1].name, name)
        self.assertFalse(obj.imports[0].is_foreign)
        value = 0xcbf29ce484222325
        for b in b"extern\xffputs\xff":
            value = ((value ^ b) * 0x100000001b3) % 2**64
        foreign = b"\1\0" + word(value) + b"\4puts" + half(0)
        self.assertTrue(parse_chunks(chunks(imports=foreign)).imports[0].is_foreign)

    def test_all_relocation_fields(self):
        fields = [bytes([i]) for i in range(5)] + [
            b"\5\x0f", b"\6" + half(12345), b"\7" + half(67890)]
        records = b"".join(half(i * 7) + f + STATIC for i, f in enumerate(fields))
        code = b"\0" + blob(bytes(56)) + b"\10" + records
        obj = parse_chunks(chunks(b"\1" + FUNCTION + DETAILS + code))
        rel = obj.functions[0].relocations
        self.assertEqual([r.field for r in rel], list(Field))
        self.assertEqual([r.field.width for r in rel], [4, 4, 4, 4, 4, 7, 4, 7])
        self.assertEqual((rel[5].register, rel[6].gap, rel[7].gap), (15, 12345, 67890))
        self.assertEqual(rel[-1].offset, 49)
        self.assertEqual(obj.relocations[-1], (obj.functions[0], rel[-1]))
        self.assertEqual(obj.symbols[-1], rel[-1].target)

    def test_sparse_data_and_reserved_storage(self):
        runs = b"\2" + word(2) + b"ab" + word(9) + word(0) + word(1 << 48)
        pointer = b"\1" + word(3) + FUNCTION + word(2**64 - 1)
        for tag in (1, 2):
            raw = one(bytes([tag]) + runs + pointer + word(8))
            d = parse_chunks(raw).statics[0]
            self.assertEqual(d.contents, Contents(tag))
            self.assertEqual(d.size, (1 << 48) + 11)
            self.assertEqual(raw[d.runs[0].data_offset:][:2], b"ab")
            self.assertEqual(d.runs[1].zeros, 1 << 48)
            self.assertEqual(d.pointers[0].addend, 2**64 - 1)
        for tag in (3, 4, 5):
            d = parse_chunks(one(bytes([tag]) + word(8000) + word(16))).statics[0]
            self.assertEqual((d.contents, d.size, d.align), (Contents(tag), 8000, 16))
            self.assertEqual(d.runs, ())

    def test_invalid_framing_and_groups(self):
        raw = chunks(GROUP)
        for bad in (
            b"", raw[:-1], raw + b"!", b"!" + raw, raw[:-12] + checked(half(2**32 - 1)),
            chunks(GROUP, lengths=word(2**64 - 1)), chunks(GROUP, sums=b""),
            chunks(GROUP, sums=word(0)), chunks(GROUP, lengths=b"1"),
            chunks(GROUP + b"!"), chunks(b"\0"), chunks(b"\2" + GROUP[1:] * 2),
            chunks(b"\2" + GROUP[1:] + STATIC + b"\1y" + blob(b"abc") + ZERO),
            chunks(b"\1\xff"), chunks(b"\1\3\x11"), chunks(b"\1\4\7"),
            chunks(b"\1" + FUNCTION + b"\1\xff" + half(0) + CODE),
            chunks(imports=b"\xff" + half(1) + FUNCTION + DETAILS),
            chunks(imports=b"\xff" + half(2**32 - 1)),
        ):
            with self.subTest(bad=bad[:32]), self.assertRaises(ObjectError):
                parse_chunks(bad)

    def test_invalid_contents_with_valid_checksums(self):
        for contents, message in [
            (b"\6", "Contents"),
            (b"\0" + blob(bytes(4)) + b"\1" + half(1) + b"\0" + FUNCTION, "relocation"),
            (b"\0" + blob(bytes(6)) + b"\1" + half(0) + b"\5\0" + FUNCTION, "relocation"),
            (b"\0" + blob(bytes(7)) + b"\1" + half(0) + b"\10" + FUNCTION, "Field"),
            (b"\1\1" + word(1) + b"x" + word(2**64 - 1) + b"\0" + word(8), "rope"),
            (b"\2\0\1" + word(0) + FUNCTION + word(0) + word(8), "pointer"),
            (b"\3" + word(8) + word(0), "alignment"),
            (b"\4" + word(8) + word(3), "alignment"),
        ]:
            with self.subTest(message=message), self.assertRaisesRegex(ObjectError, message):
                parse_chunks(one(contents))
