"""Directory edge cases for stored/listing.rt and encoding/src/paged.rt."""

from unittest import TestCase

from . import ObjectError, parse_object
from ._wire import checksum
from .test_chunks import CODE, DETAILS, blob, checked, chunks, half, word


def words(values):
    return b"".join(map(word, values))


HEADER = b"rattle 0123456789abcdef object\n" + word(10) + checked(b"\0\0") + checked(half(64))


def listed(front, pages, head):
    head = checked(head + word(len(front)) + half(0))
    return HEADER + front + pages + head + checked(half(len(head))) + checked(half(len(pages) + len(head)))


def multi_page():
    # 31 reverse-sorted functions, a copy declaration, a marked FFI constant
    # and a runtime definition. The copy record makes page 0 end at word 130.
    copy = 0xE9C24B44E4074F06  # ItemId(7).child("declares it")
    ffi = 0x3AF2C7C50B713F13   # ItemId(9).child("extern-crossing")
    groups = [b"\1\0" + word(i) + DETAILS + CODE for i in range(31, 0, -1)]
    pointers = b"".join(word(i * 8) + b"\0" + word(t) + word(0)
                        for i, t in enumerate((7, 11, 7)))
    groups.append(b"\1\1" + word(copy) + DETAILS + b"\1\1" + word(0) + word(24)
                  + b"\3" + pointers + word(8))
    groups.append(b"\1\1" + word(ffi) + DETAILS + b"\1\1" + word(8) + word(9)
                  + word(0) + b"\0" + word(8))
    groups.append(b"\1\3\0" + DETAILS + CODE)

    places, records = [], []
    start = 0
    for i, group in enumerate(groups):
        place = words([start, len(group) + 8, checksum(group)])
        places.append(place)
        records.append(word(5) + place + words([7, 11]) if i == 31 else word(3) + place)
        start += len(group) + 8
    first, second = b"".join(records[:32]), b"".join(records[32:])
    keys = words([*range(1, 32), ffi, copy])
    buckets = b"".join(map(half, [0, 31, 31, 32, 32, 32, 32, 32, 32, 33]))
    rows = words([(1 << 32) + i * 4 for i in range(30, -1, -1)])
    rows += words([(2 << 32) + 128, (2 << 32) + 124])
    extras = word((3 * checksum(b"x") + checksum(b"abc")) % 2**64) * 33
    pages = words([130, checksum(first), 138, checksum(second)])
    head = b"".join(map(blob, [keys, buckets, rows, extras, pages]))
    head += b"\1" + half(132) + b"\1" + places[32]  # loose, marked
    head += b"\1" + word(copy) + b"\1" + word(11) + b"\0"  # waiting, imports
    return chunks(*groups), first + second, head


class ListingTests(TestCase):
    def test_empty_file(self):
        # Keys::columns writes a single zero bucket word even without rows.
        head = blob(b"") + blob(word(0)) + blob(b"") * 3 + bytes(4)
        obj = parse_object(listed(chunks(), b"", head))
        self.assertEqual(obj.definitions, ())
        self.assertEqual(obj.blocks_offset, 61)
        self.assertEqual(obj.listing_offset, 90)

    def test_malformed_sections(self):
        front, pages, head = multi_page()
        raw = listed(front, pages, head)
        for bad in (
            raw.replace(b" object\n", b" bodies\n", 1),
            raw[:31] + word(2**64 - 1) + raw[39:],
            raw[:-24] + checked(half(2**32 - 1)) + raw[-12:],
            raw[:-12] + checked(half(2**32 - 1)),
            listed(front, pages + b"x", head),
            listed(front, pages, head + b"x"),
            listed(front, pages[1:], head),
        ):
            with self.subTest(length=len(bad)), self.assertRaises(ObjectError):
                parse_object(bad)

    def test_multi_page(self):
        front, pages, head = multi_page()
        obj = parse_object(listed(front, pages, head))
        self.assertEqual(len(obj.blocks), 34)
        self.assertEqual(len(obj.functions), 31)
        self.assertEqual(obj.marked, (obj.blocks[32],))
        self.assertEqual(obj.blocks[31].definitions[0].pointers[1].target.item_id, 11)

    def test_damaged_directory_with_new_checksum(self):
        front, pages, head = multi_page()
        for i, message in [(4, "keys"), (272, "buckets"), (316, "rows"),
                           (584, "extras"), (852, "pages"), (-48, "loose"),
                           (-42, "marked"), (-10, "waiting"), (-1, "import count")]:
            bad = bytearray(head)
            bad[i] ^= 1
            with self.subTest(i=i), self.assertRaisesRegex(ObjectError, message):
                parse_object(listed(front, pages, bytes(bad)))
