"""End-to-end checks using the independently assembled, fixed disk image."""

from pathlib import Path
from struct import unpack_from
from tempfile import NamedTemporaryFile
from unittest import TestCase

from . import Contents, Field, ObjectError, parse_chunks, parse_object, read_object
from .fixture import OFFSETS as AT, SAMPLE
from .test_chunks import checked, half, word


class ObjectTests(TestCase):
    def test_disk_image(self):
        with NamedTemporaryFile(dir=Path(__file__).parent, suffix=".object",
                                delete_on_close=False) as f:
            f.write(SAMPLE)
            f.close()
            obj = read_object(f.name, compiler="f018920681d18df4", max_type_depth=128)
        self.assertEqual(obj.header.own, (("samplecrate", 0x0102030405060708),))
        self.assertEqual(obj.header.used, ())
        self.assertEqual(obj.blocks_offset, AT["object_core"])
        self.assertEqual(obj.index_offset, AT["object_index"])
        self.assertEqual(obj.listing_offset, AT["listing_declared_import"])
        self.assertEqual(len(SAMPLE), AT["sample_end"])
        self.assertEqual([(b.file_offset, b.length) for b in obj.blocks], [(81, 64), (145, 63)])
        fn, = obj.functions
        self.assertEqual(fn.declaration.file_offset, AT["function_symbol_tag"])
        self.assertEqual(fn.declaration.end_offset, AT["function_contents_tag"])
        self.assertEqual((fn.declaration.name, fn.declaration.interface), ("invoke", b"fn()->u32"))
        self.assertEqual(fn.code_offset, AT["function_code"])
        self.assertEqual(fn.code, b"\xe8\0\0\0\0\xc3")
        rel, = fn.relocations
        self.assertEqual(rel.file_offset, AT["function_relocation_offset"])
        self.assertEqual((rel.offset, rel.field), (1, Field.NEAR))
        self.assertEqual(fn.code_offset + rel.offset, 117)
        static, = obj.statics
        self.assertEqual(static.declaration.file_offset, AT["static_symbol_tag"])
        self.assertEqual(static.declaration.name, "ANSWER")
        self.assertEqual((static.contents, static.size, static.align), (Contents.CONSTANT, 4, 4))
        self.assertEqual(static.runs[0].data_offset, AT["static_rope_bytes"])
        self.assertEqual(static.runs[0].data, half(42))
        decl, = obj.imports
        self.assertEqual(decl.file_offset, AT["index_import_symbol_tag"])
        self.assertEqual(decl.end_offset, AT["index_lengths_words_length"])
        self.assertEqual(decl.symbol, rel.target)
        self.assertEqual(decl.name, "foreign_probe")
        self.assertTrue(decl.is_foreign)

    def test_writer_origins(self):
        # file.rt::index_of counts block trailers. stored/listing.rt::places_of
        # starts at zero. Listing::finish excludes both footer words from whole.
        u32 = lambda at: unpack_from("<I", SAMPLE, at)[0]
        u64 = lambda at: unpack_from("<Q", SAMPLE, at)[0]
        front = AT["object_core"]
        end = len(SAMPLE) - 24
        listing = end - u32(end + 12)
        head = end - u32(end)
        index = listing - 12 - u32(listing - 12)
        self.assertEqual((listing, head, index), (296, 395, 208))
        self.assertEqual(u64(head + 121), listing - front)
        self.assertEqual(u32(head + 129), AT["listing_pages"] - listing)
        self.assertEqual(u64(AT["versions_length"]) + AT["versions"], AT["limits"])
        for i, name in enumerate(("function", "static")):
            record = AT[("listing_first_page_record", "listing_second_page_record")[i]]
            start = front + u64(record + 8)
            size = u64(AT["index_lengths_words"] + 8 * i)
            self.assertEqual(start, AT[name + "_block"])
            self.assertEqual(start + size, AT[name + "_block_end"])
            self.assertEqual(size, u64(record + 16))
            self.assertEqual(u64(record + 24), u64(start + size - 8))
            self.assertEqual(u64(record + 24), u64(AT["index_checksums_bytes"] + 8 * i))
        core = parse_chunks(SAMPLE[front:listing])
        self.assertEqual(core.functions[0].code_offset, AT["function_code"] - front)
        self.assertEqual(core.imports, parse_object(SAMPLE).imports)

    def test_strict_envelope(self):
        with self.assertRaisesRegex(ObjectError, "stamp"):
            parse_object(SAMPLE, compiler="0" * 16)
        with self.assertRaisesRegex(ObjectError, "max_type_depth"):
            parse_object(SAMPLE, max_type_depth=64)
        for n in range(len(SAMPLE)):
            with self.subTest(prefix=n), self.assertRaises(ObjectError):
                parse_object(SAMPLE[:n])
        for n in range(len(SAMPLE)):
            bad = bytearray(SAMPLE)
            bad[n] ^= 1
            with self.subTest(mutation=n), self.assertRaises(ObjectError):
                parse_object(bytes(bad), compiler="f018920681d18df4")

    def test_rechecksummed_listing_mismatches(self):
        start, end = AT["listing_head"], AT["listing_head_end"]
        for offset, message in [(491, "stored import"), (508, "stored import"),
                                (516, "listing offsets"), (524, "listing offsets")]:
            payload = bytearray(SAMPLE[start:end - 8])
            payload[offset - start] ^= 1
            bad = SAMPLE[:start] + checked(bytes(payload)) + SAMPLE[end:]
            with self.subTest(offset=offset), self.assertRaisesRegex(ObjectError, message):
                parse_object(bad)

    def test_used_versions(self):
        versions = checked(b"\0\1\3dep" + word(123))
        data = SAMPLE[:31] + word(len(versions)) + versions + SAMPLE[AT["limits"]:]
        obj = parse_object(data)
        self.assertEqual(obj.header.used, (("dep", 123),))
        self.assertEqual(obj.functions[0].code_offset, AT["function_code"] + len(versions) - 30)
