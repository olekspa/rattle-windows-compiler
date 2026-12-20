"""x86-64 fields in backend/object/src/relocation.rt are all relative."""

from struct import pack_into

from ..rt_object import Field
from .resolve import LinkError


def patch(data: bytearray, offset: int, place: int, target: int, field: Field,
          gap: int | None = None):
    """Patch at a file offset, using the RVA of the field's *first* byte."""
    if offset < 0 or offset + field.width > len(data):
        raise LinkError("relocation outside code")
    delta = target - place
    if field in (Field.NEAR, Field.ADDRESS, Field.NEAR_OR_STUB, Field.ADDRESS_OR_STUB):
        value = delta - field.width
        # Upstream is_close excludes INT_MIN. No PE layout here needs
        # generated stubs, but honor existing OrStub fields exactly.
        if not -0x7fffffff <= value <= 0x7fffffff:
            if field not in (Field.NEAR_OR_STUB, Field.ADDRESS_OR_STUB) or gap is None:
                raise LinkError("relative address out of range")
            if field == Field.ADDRESS_OR_STUB:
                pack_into("<BI", data, offset, 0xe9, gap)
                return
            value = gap
        offset += field.width - 4
    elif field == Field.FAR_LOW:
        value = (delta - 4) & 0x7fffffff
    elif field == Field.FAR_HIGH:
        value = (delta + 10) >> 31
    elif field == Field.WORD_LOW:
        value = delta
    elif field == Field.WORD_HIGH:
        value = (delta + 4) >> 32
    else:
        raise LinkError(f"unknown field {field}")
    # Mask after shifting to reproduce wrapping u64 subtraction on negative
    # distances. WordLow/High store a distance, never a PE absolute pointer.
    pack_into("<I", data, offset, value & 0xffffffff)
