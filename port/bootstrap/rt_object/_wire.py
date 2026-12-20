"""Bounded, absolute-offset decoding of compiler/encoding/src primitives."""

from enum import IntEnum
from struct import Struct
from typing import NoReturn

MASK = (1 << 64) - 1
_STATE = 0x8F3AD52C69E41B7D
_WORD = 0xD6B14C937E25A8F7
_FOUR = Struct("<4Q")


def _mix(state: int, word: int) -> int:
    value = state ^ ((word * _WORD) & MASK)
    return (((value << 29) | (value >> 35)) * _STATE) & MASK


def checksum(data: bytes | memoryview) -> int:
    """checksum.rt mixes a padded final block even at a 32-byte boundary."""
    size = len(data)
    boundary = size - size % 32
    a = b = c = d = _STATE
    for w, x, y, z in _FOUR.iter_unpack(memoryview(data)[:boundary]):
        a, b, c, d = _mix(a, w), _mix(b, x), _mix(c, y), _mix(d, z)
    tail = _FOUR.unpack(bytes(data[boundary:]).ljust(32, b"\0"))
    result = size
    for lane, word in zip((a, b, c, d), tail):
        result = _mix(result, _mix(lane, word))
    return result


class ObjectError(ValueError):
    """A structural error. offset is relative to the beginning of the input."""

    def __init__(self, section: str, offset: int, message: str):
        self.section = section
        self.offset = offset
        super().__init__(f"{section} at 0x{offset:x}: {message}")


class Cursor:
    def __init__(self, data: memoryview, start: int, end: int, section: str):
        if not 0 <= start <= end <= len(data):
            raise ObjectError(section, max(0, start), "invalid section bounds")
        self.data = data
        self.pos = start
        self.end = end
        self.section = section

    def fail(self, message: str, at: int | None = None) -> NoReturn:
        raise ObjectError(self.section, self.pos if at is None else at, message)

    def take(self, size: int) -> memoryview:
        start = self.pos
        if not 0 <= size <= self.end - start:
            self.fail(f"need {size} bytes, have {self.end - start}")
        self.pos += size
        return self.data[start:self.pos]

    def checked(self, size: int, section: str) -> "Cursor":
        start = self.pos
        if size < 8:
            self.fail(f"{section} has no checksum")
        block = self.take(size)
        if checksum(block[:-8]) != int.from_bytes(block[-8:], "little"):
            raise ObjectError(section, self.pos - 8, "checksum mismatch")
        return Cursor(self.data, start, self.pos - 8, section)

    def finish(self) -> None:
        if self.pos != self.end:
            self.fail(f"{self.end - self.pos} trailing bytes")

    def u8(self) -> int:
        if self.pos == self.end:
            self.fail("missing byte")
        self.pos += 1
        return self.data[self.pos - 1]

    def tag[T: IntEnum](self, enum: type[T]) -> T:
        value = self.u8()
        try:
            return enum(value)
        except ValueError:
            self.fail(f"unknown {enum.__name__} tag {value}", self.pos - 1)

    def u32(self) -> int:
        return int.from_bytes(self.take(4), "little")

    def u64(self) -> int:
        return int.from_bytes(self.take(8), "little")

    def compact(self) -> int:
        first = self.u8()
        if first != 255:
            return first
        value = self.u32()
        if value < 255:
            self.fail("noncanonical compact length", self.pos - 5)
        return value

    def count(self, minimum: int) -> range:
        count = self.compact()
        if count > (self.end - self.pos) // minimum:
            self.fail("list count exceeds section")
        return range(count)

    def name(self) -> str:
        raw = self.take(self.compact())
        try:
            return bytes(raw).decode("utf-8")
        except UnicodeDecodeError as exc:
            self.fail("invalid UTF-8", self.pos - len(raw) + exc.start)

    def words(self) -> memoryview:
        raw = self.take(self.u32())
        if len(raw) % 8:
            self.fail("partial u64 in Words", self.pos - len(raw))
        return raw
