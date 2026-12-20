"""Exercise compiler-emitted wrappers and real AnTT in an isolated Windows PE."""

from dataclasses import replace
import os
from pathlib import Path
from unittest import TestCase, skipUnless

from ..rt_object import read_object
from . import LinkError, link
from ._fixtures import MAIN, STATIC, code, data, obj, pointer, ref, word
from .foreign import _decode
from .resolve import _crossing, resolve
from .test_native import execute

INPUT = Path(__file__).resolve().parents[2] / "out/stage2-inputs/antt.object"


def _fixture(all_imports=False):
    # Keep the compiler's actual crossings, declarations and machine code.
    # Only the caller and the input text are synthetic. This excludes all
    # unrelated crate dependencies and doesn't need an entire stage build.
    antt = read_object(INPUT)
    constants = {fn: d for d in antt.definitions if (fn := _crossing(d)) is not None}
    wrappers = {d.declaration.name: d for d in antt.functions if d.symbol.item_id in constants}
    body, refs = bytearray.fromhex("4883ec18"), []

    def call(name):
        fn = wrappers["antt::facade::" + name]
        body.append(0xe8)
        refs.append(ref(len(body), b"\0" + word(fn.symbol.item_id)))
        body.extend(bytes(4))

    def check():
        # Branch over failure return. Restore the caller's stack in both paths.
        body.extend(bytes.fromhex("7407 b0") + bytes([len(refs)]) + bytes.fromhex("4883c418 c3"))

    refs.append(ref(len(body), STATIC, b"\5\7"))
    body.extend(bytes.fromhex("488d3d00000000 be05000000"))  # "foo x"
    call("parsed")
    body.extend(bytes.fromhex("48890424 4889e7"))  # &Box<Parsed>
    call("part_count")
    body.extend(bytes.fromhex("4883f802"))
    check()
    body.extend(bytes.fromhex("4889e7 31f6"))
    call("part_name")
    body.extend(bytes.fromhex("4883fa03"))  # RDX is the slice length
    check()
    body.extend(bytes.fromhex("668138666f"))
    check()
    body.extend(bytes.fromhex("8078026f"))
    check()
    body.extend(bytes.fromhex("4889e7"))
    call("impl-Drop-for-Parsed::drop")
    if all_imports:
        # arguments("foo x y", "foo", 1) puts the index in R8 on
        # Rattle's side and on the stack after Win64's home space.
        refs.append(ref(len(body), STATIC, b"\5\7"))
        body.extend(bytes.fromhex("488d3d00000000 be07000000 4889fa b903000000 41b801000000"))
        call("arguments")
        body.extend(bytes.fromhex("48890424 4889e7"))
        call("name_count")
        body.extend(bytes.fromhex("4883f801"))
        check()
        body.extend(bytes.fromhex("4889e7 31f6"))
        call("name_at")
        body.extend(bytes.fromhex("4883fa01"))
        check()
        body.extend(bytes.fromhex("803879"))  # 'y'
        check()
        body.extend(bytes.fromhex("4889e7"))
        call("impl-Drop-for-Names::drop")
    body.extend(bytes.fromhex("31c0 4883c418 c3"))

    # Optionally retain all wrapper addresses to check even the less
    # frequently called shims and their native symbol bindings.
    slots = [pointer(8*i, b"\0" + word(d.symbol.item_id))
             for i, d in enumerate(wrappers.values(), 1)] if all_imports else []
    app = obj(code(MAIN, bytes(body), refs), data(STATIC, b"foo x y", 1+8*len(slots), slots))
    items = (*app.definitions, *wrappers.values(), *constants.values())
    return replace(app, blocks=(replace(app.blocks[0], definitions=items),),
                   imports=tuple(d for d in antt.imports if d.is_foreign))


@skipUnless(os.name == "nt" and INPUT.with_suffix(".interface").exists(),
            "requires a completed stage2 antt.object followed by its interface")
class ForeignTests(TestCase):
    def test_antt_windows(self):
        fixture = _fixture(all_imports=True)
        image = link([fixture], "app")
        bound = [d.name for d in fixture.imports if d.symbol in image.rvas]
        self.assertEqual(len(bound), 2 * 141)
        execute(self, image)

    def test_only_reachable_wrappers(self):
        program = resolve((_fixture(),), "app")
        self.assertEqual(len(program.foreign.shims), 4)

    def test_thread_end_is_an_ordinary_private_call(self):
        library = read_object(INPUT.with_name("os.object"))
        constant, = [d for d in library.definitions if _crossing(d) is not None]
        wrapper, = [f for f in library.functions if f.symbol.item_id == _crossing(constant)]
        self.assertEqual(wrapper.declaration.name, "os::thread_local::destroy_all")
        self.assertIsNone(_decode(constant, wrapper, {}))

    def test_wrong_crossing_checksum(self):
        fixture = _fixture()
        block, = fixture.blocks
        items = list(block.definitions)
        index = next(i for i, d in enumerate(items)
                     if _crossing(d) is not None and b"::part_name\x01" in d.runs[0].data)
        crossing = items[index]
        run, = crossing.runs
        broken = replace(run, data=run.data[:-1] + bytes([run.data[-1] ^ 1]))
        items[index] = replace(crossing, runs=(broken,))
        with self.assertRaisesRegex(LinkError, "checksum mismatch"):
            resolve((replace(fixture, blocks=(replace(block, definitions=tuple(items)),)),), "app")

    def test_missing_shim_declaration(self):
        fixture = _fixture()
        imports = tuple(d for d in fixture.imports if "3apart_5fname_" not in d.name)
        with self.assertRaisesRegex(LinkError, "undeclared shim"):
            resolve((replace(fixture, imports=imports),), "app")
