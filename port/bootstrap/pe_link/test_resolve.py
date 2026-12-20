"""Reachability and upstream link/tests/src/errors.rt equivalents."""

from dataclasses import replace
from unittest import TestCase

from ..rt_object import Header, Runtime, Symbol, SymbolKind as K, parse_object
from ..rt_object.fixture import SAMPLE
from ..rt_object.model import child_id
from . import LinkError, link
from ._fixtures import (HEADER, HELPER, MAIN, STATIC, code, data, decl, obj, pointer,
                        ref, word, zero)
from .resolve import MAX_ADDEND
from .test_image import PE


def uses(target, owner=MAIN):
    return code(owner, b"\xe8\0\0\0\0\xc3", [ref(1, target)])


class ResolveTests(TestCase):
    def reject(self, message, *objects):
        with self.assertRaisesRegex(LinkError, message):
            link(objects, "app")

    def test_entry_and_versions(self):
        self.reject("undefined app::main", obj(code(HELPER)))
        self.reject("fn\\(\\) -> u8", obj(code(MAIN).replace(HEADER, bytes(len(HEADER)))))
        self.reject("malformed", obj(code(MAIN, b"")))
        a = Header("a" * 16, (("app", 2),), (("lib", 1),), 128)
        b = Header(a.compiler, (("lib", 1),), (), 128)
        app = replace(obj(code(MAIN)), header=a)
        lib = replace(obj(), header=b)
        link([app, lib], "app")
        self.reject("missing dependency lib", app)
        self.reject("stale dependency lib", app, replace(lib, header=replace(b, own=(("lib", 3),))))
        self.reject("duplicate crate", app, app)
        self.reject("incompatible", app, replace(lib, header=replace(b, max_type_depth=64)))
        self.reject("mix raw", app, obj())

    def test_import_identity_even_when_unused(self):
        self.reject("undefined import y", obj(code(MAIN), imports=[decl(HELPER, b"y")]),
                    obj(code(HELPER)))
        self.reject("stale interface", obj(code(MAIN), imports=[decl(HELPER, interface=b"old")]),
                    obj(code(HELPER)))
        self.reject("undefined import x", obj(code(MAIN), imports=[decl(HELPER)]))
        self.reject("duplicate definition", obj(code(MAIN), code(HELPER)), obj(code(HELPER)))
        self.reject("collision", obj(code(MAIN), code(HELPER)), obj(code(HELPER, name=b"y")))

    def test_undeclared_and_unresolved(self):
        self.reject("undeclared target x in app::main", obj(uses(HELPER)), obj(code(HELPER)))
        self.reject("unresolved target FUNCTION 0x2a", obj(uses(HELPER)))
        self.reject("undeclared target", obj(uses(STATIC), data(STATIC, zeros=8,
                    pointers=[pointer(0, HELPER)])), obj(code(HELPER)))
        self.reject("unresolved target", obj(uses(STATIC), data(STATIC, zeros=8,
                    pointers=[pointer(0, HELPER)])))

    def test_cycles_groups_and_unused_runtime(self):
        # main -> table -> descriptor -> thunk and body -> main.
        desc = b"\7" + word(42)
        thunk = b"\6" + word(42)
        app = obj(uses(STATIC), data(STATIC, zeros=8, pointers=[pointer(0, desc, 8)]),
                  imports=[decl(desc)])
        lib = obj((code(thunk, b""), uses(MAIN, HELPER),
                   data(desc, zeros=8, pointers=[pointer(0, thunk)])),
                  uses(b"\3\4", b"\0" + word(43)), imports=[decl(MAIN)])
        image = link([app, lib], "app")
        self.assertEqual(image.rvas[Symbol(K.THUNK, 42)], image.rvas[Symbol(K.FUNCTION, 42)])
        self.assertNotIn(Symbol(K.FUNCTION, 43), image.rvas)
        self.assertEqual(len(image.rvas), 5)

    def test_direct_only_drops_descriptor_thunk_and_recipe(self):
        desc, thunk, recipe = (bytes([k]) + word(42) for k in (7, 6, 5))
        group = (uses(b"\3\x0a\xfc", thunk), code(HELPER), code(recipe),
                 data(desc, zeros=8, pointers=[pointer(0, thunk)]))
        self.assertEqual(len(link([obj(uses(HELPER), group)], "app").rvas), 2)
        self.reject(r"TABLE\(252\)", obj(uses(desc), group))

    def test_runtime_abi(self):
        for tag in (Runtime.START, Runtime.IGNORE_ACTION, Runtime.SYSTEM_CALL, Runtime.TABLE):
            suffix = {9: word(1234), 10: b"\xfc"}.get(tag, b"")
            with self.subTest(tag=tag):
                self.reject(tag.name + {9: r"\(1234\)", 10: r"\(252\)"}.get(tag, ""),
                            obj(uses(bytes([3, tag]) + suffix)))
        for tag, trap in [(1, b"\xcc\x0f\x0b"), (12, b"\x0f\x0b")]:
            image = link([obj(uses(bytes([3, tag])))], "app")
            pos = image.rvas[Symbol(K.RUNTIME, runtime=Runtime(tag))]
            self.assertEqual(PE(self, image).read(pos, len(trap)), trap)
        self.reject("reserved RUNTIME", obj(code(MAIN), code(b"\3\4")))
        self.reject("runtime marker", obj(uses(b"\4\2")))
        bounds = b"\1" + word(2001)
        self.reject("input bounds", obj(uses(bounds), zero(bounds, 48)))
        self.reject("explicit runtime import", obj(uses(bounds), imports=[decl(bounds)]))

    def test_foreign_declaration_and_crossing(self):
        other = parse_object(SAMPLE)
        fn = other.functions[0].declaration
        symbol = b"\0" + word(fn.symbol.item_id)
        caller = obj(uses(symbol), imports=[decl(symbol, fn.name.encode(), fn.interface)])
        self.reject("foreign import foreign_probe", caller, replace(other, header=None))
        crossing = b"\1" + word(child_id(42, b"extern-crossing"))
        self.reject("foreign target", obj(uses(HELPER), code(HELPER), data(crossing, word(42))))
        # A dead foreign call does not require linking an adapter.
        self.assertEqual(len(link([obj(code(MAIN)), replace(other, header=None)], "app").rvas), 1)

    def test_startup_fills_are_not_raw_pointers(self):
        for tag in (5, 8):
            target = bytes([tag]) + word(100)
            self.reject("table initialization", obj(uses(STATIC),
                        data(STATIC, zeros=8, pointers=[pointer(0, target)])))

    def test_invalid_fill_slots(self):
        recipe, slots = (bytes([tag]) + word(100) for tag in (5, 8))
        for at in (1, 16, 1 << 31):
            holder = data(STATIC, zeros=8, pointers=[pointer(0, slots, at)])
            self.reject("table initialization slot", obj(uses(STATIC),
                        (holder, code(recipe, bytes(16)), zero(slots, 16, kind=5))))

    def test_bad_layout_before_expansion(self):
        self.reject("alignment", obj(uses(STATIC), zero(STATIC, 2, 1 << 17)))
        self.reject("too large", obj(uses(STATIC), data(STATIC, zeros=1 << 50)))
        self.reject("file size limit", obj(uses(STATIC), data(STATIC, zeros=1 << 30)))
        self.reject("malformed pointer", obj(uses(STATIC), data(STATIC, zeros=8,
                    pointers=[pointer(0, MAIN, MAX_ADDEND + 1)])))
        self.reject("malformed pointer", obj(uses(STATIC), data(STATIC, zeros=12,
                    pointers=[pointer(4, MAIN), pointer(0, MAIN)])))
        self.reject("malformed definition", obj(uses(STATIC), zero(STATIC, 8, kind=4)))
        self.reject("malformed definition", obj(uses(HELPER), zero(HELPER, 8)))

    def test_empty_thunk_cannot_alias_unrelated_code(self):
        thunk = b"\6" + word(42)
        self.reject("empty thunk", obj(uses(thunk), code(thunk, b"")))

    def test_copy_waits_for_all_needs(self):
        copy = b"\0" + word(84)
        declaration_id = child_id(84, b"declares it")
        marker = b"\1" + word(declaration_id)
        declaring = data(marker, zeros=16, pointers=[pointer(0, copy), pointer(8, HELPER)])
        items = [code(HELPER), code(copy), declaring]
        self.assertEqual(len(link([obj(code(MAIN), *items)], "app").rvas), 1)
        image = link([obj(uses(HELPER), *items)], "app")
        self.assertIn(Symbol(K.STATIC, declaration_id), image.rvas)
        self.assertIn(Symbol(K.FUNCTION, 84), image.rvas)
