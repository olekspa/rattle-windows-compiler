# Reading Rattle compiled crates

Use Python 3.12 with the standard library. From the repository root, a caller can read a native file like this.

```python
from port.bootstrap.rt_object import read_object

obj = read_object("example.object")
for owner, relocation in obj.relocations:
    patch_offset = owner.code_offset + relocation.offset
    print(owner.declaration.name, patch_offset, relocation.field.name, relocation.target.key)
```

`parse_object(data)` takes the complete file as bytes. Both entry points accept optional `compiler` (16 lowercase hex digits) and `max_type_depth` expectations. Supply these from the intended build to reject foreign compiler stamps and incompatible limits. Without expectations, the reader checks their encoding and exposes the values in `obj.header`. The compiler stamp itself lies outside the checksummed payloads.

`parse_chunks(data)` accepts just the bytes emitted by `Object::to_chunks`. It has no header or paged listing. The full reader never falls back to this format on a damaged file. Malformed inputs raise `ObjectError` with a section and byte offset. Disk errors propagate as `OSError`.

## What the linker receives

- `definitions` preserves all groups in file order. `functions` and `statics` select those exact symbol kinds. Inspect `contents` for code, initialized data, zeroed storage, thread locals and caches. For example, a recipe can contain code.
- `symbols` includes definitions, imports and fixup targets. Use the full symbol or `symbol.key` for identity. Runtime arguments and marker numbers have their own namespaces. Imports preserve duplicates, names and opaque interface bytes. Declaration equality ignores file positions.
- `relocations` and `pointers` pair each fixup with its owner. Each definition also has its own fixups. Code offsets are relative to the code payload. Pointer offsets refer to expanded data. A run contains literal bytes followed by a zero count. The reader never expands those zeros.
- File positions are absolute within the supplied input. Record offsets locate serialized metadata. `code_offset` and `Run.data_offset` locate literal bytes. End offsets are exclusive.

## Format and checks

Paths below are relative to `port/upstream/rattle/compiler`.

| Writer | Layout and offsets |
| --- | --- |
| `cli/header/src/lib.rt`, `backend/link/versions/src/lib.rt`, `cli/src/disk.rt` | ASCII header line, u64 byte count, checksummed own and used versions, checksummed u32 type depth. The next byte is the block origin. |
| `backend/object/src/file.rt`, `group.rt` | One checksummed list per group. The checked index stores imports, byte lengths and checksum copies. A checked u32 gives the index length including its checksum. Block lengths must cover the entire region. |
| `backend/object/src/stored/listing.rt`, `stored/waiting.rt` | Copies of import payloads, pages, checked head, then two separately checked u32 lengths for the head and whole listing. The latter excludes the 24-byte footer. Import spans start at the listing origin. Block positions start at the block origin. |
| `encoding/src/paged.rt`, `keys.rt` | Record positions use page number times 128 plus word offset in page. A record can extend beyond word 128. Page ends count physical words. The reader recomputes the lookup columns, targets, page checksums, loose, marked and waiting records. |
| `encoding/src/encoder.rt`, `compact.rt`, `checksum.rt` | Little-endian fields. Lists and UTF-8 names use compact counts. Byte strings use u32 lengths, rope literals use u64. Checksum trailers are eight bytes. |

This reader checks framing, group consistency, relocation and pointer bounds, rope overflow and power-of-two alignment. It leaves cross-crate version matching, provider resolution, symbol placement, image limits, ABI selection and patching to the linker. A successful read gives no guarantee that code is Windows-compatible.

Run the isolated tests from the repository root with `python -I -B -m unittest discover -s port/bootstrap/rt_object -t port/bootstrap`. Fixtures follow the checked-in writer sources and do not require a bootstrap.
