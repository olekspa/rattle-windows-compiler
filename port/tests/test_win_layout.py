import math
from pathlib import Path
import sys
import unittest


PORT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORT / "bootstrap"))

from win_layout import (  # noqa: E402
    ANTT_IMPORTS,
    LayoutError,
    PAGE_SIZE,
    _parse_row,
    main_item_from_survey,
    parse_item,
    parse_items,
    plan,
    runtime_hash,
)


MAIN = (
    "function_item (callee "
    "57896044618658097711785492504343953926634992332820282019728792003956564819968 "
    "C.no_args)"
)


def synthetic_items():
    return [
        f"code 220183605138994540 80 1 0 {MAIN}",
        "code 500 16 1 0 function_item (callee 100 C.no_args)",
        "constant 1000 8 8 1 descriptor_item (callee 101 C.no_args)",
        "data 1001 12 4 0 table_item (C.array_of (C.scalar (M.int M.u8)) 12)",
        "data 999 32 8 0 static_item 16",
        "zeros 1002 8193 8192 0 static_item 17",
        "local 1003 8192 4 0 local_item 7",
        "local 1004 1024 8 0 local_item 8",
    ]


def synthetic_runtime():
    return [
        "routine_item R.Overflow",
        "routine_item R.Panic",
        "routine_item R.MapPages",
        "routine_item R.UnmapPages",
        "routine_item R.RemapPages",
        "routine_item R.Wait",
        "routine_item R.Wake",
        "routine_item (R.SystemCall 9)",
        "routine_item (R.SystemCall 2)",
        "routine_item R.Spawn",
        "static_item 2001",
    ]


class WindowsLayoutTests(unittest.TestCase):
    def test_places_and_piece_batches_include_fixed_and_dynamic_runtime(self):
        main_source = "\n".join([
            f"needs {MAIN}",
            "needs static_item 2001",
        ])
        layout = plan(synthetic_items(), synthetic_runtime(), main_item=main_source, batch_size=3)

        self.assertEqual(layout.main_item, MAIN)
        self.assertEqual(layout.offset_of(MAIN), 32)
        self.assertEqual(dict(layout.fixed_offsets), {
            "routine_item R.Overflow": 0,
            "routine_item R.Panic": 2,
            "routine_item R.MapPages": 4,
            "routine_item R.UnmapPages": 9,
            "routine_item R.RemapPages": 14,
            "routine_item R.Wait": 19,
            "routine_item R.Wake": 24,
        })
        self.assertEqual(layout.offset_of("routine_item (R.SystemCall 2)"), 112)
        self.assertEqual(layout.offset_of("routine_item (R.SystemCall 9)"), 117)
        self.assertEqual(layout.offset_of("routine_item R.Spawn"), 122)
        self.assertEqual(layout.system_calls, (2, 9))

        input_page = next(item for item in layout.items if item.item == "static_item 2001")
        self.assertEqual((input_page.pe_kind, input_page.size, input_page.offset % PAGE_SIZE),
                         (4, PAGE_SIZE, 0))
        self.assertTrue(input_page.synthetic)

        writable = [item for item in layout.items if item.pe_kind == 3]
        self.assertEqual(len(writable), 2)
        for item in writable:
            self.assertEqual(item.offset % PAGE_SIZE, 0)
            self.assertEqual(item.reserved_size % PAGE_SIZE, 0)
            self.assertTrue(item.writable)
        self.assertGreaterEqual(writable[1].offset, writable[0].reserved_end)
        self.assertEqual(writable[1].offset % 8192, 0)

        locals_ = [item for item in layout.items if item.pe_kind == 6]
        self.assertEqual([item.item for item in locals_], ["local_item 7", "local_item 8"])
        self.assertEqual(locals_[0].offset % PAGE_SIZE, 0)
        self.assertEqual(locals_[1].offset, locals_[0].reserved_end)
        self.assertEqual(locals_[-1].reserved_end, layout.image_size)

        flattened = [piece for batch in layout.batches for piece in batch.pieces]
        self.assertEqual(len(flattened), len(layout.items))
        self.assertEqual(
            [piece.offset for piece in flattened],
            sorted((piece.offset for piece in layout.items), reverse=True),
        )
        self.assertTrue(all(len(batch.pieces) <= 3 for batch in layout.batches))
        self.assertIn("search_entries", layout.places_term)
        self.assertIn("same_item", layout.places_term)
        self.assertIn("hash wanted", layout.places_term)
        self.assertEqual(layout.places_term.count("(entry "), len(layout.offsets))
        self.assertLessEqual(layout.directory_depth, math.ceil(math.log2(len(layout.offsets) + 1)))
        self.assertIn("from RattleMini.Linker.Directory use hash, search_entries, same_item", ANTT_IMPORTS)

    def test_survey_main_uses_the_synthetic_wrapper_item(self):
        lines = [
            f"needs {MAIN}",
            "runtime routine_item R.Wait",
            "code 10 4 1 0 function_item (callee 5 C.no_args)",
        ]
        self.assertEqual(main_item_from_survey(lines), MAIN)
        self.assertEqual(main_item_from_survey(lines[0]), MAIN)
        self.assertEqual(main_item_from_survey(lines[2]), "function_item (callee 5 C.no_args)")

    def test_runtime_hash_matches_directory_runtime_key_modulo(self):
        call_id = 1273297736864098972
        runtime_number = 15 + 2 * call_id
        expected = ((16 * runtime_number + 3) % (1 << 32)) * 2
        self.assertEqual(runtime_hash(f"routine_item (R.SystemCall {call_id})"), expected)
        self.assertEqual(runtime_hash("routine_item R.MapPages"), 70)
        self.assertEqual(runtime_hash("routine_item R.Spawn"), 134)

    def test_large_function_id_and_survey_hash_are_not_artificially_capped(self):
        huge_id = 1 << 255
        row = f"code {10**18 + 2} 1 1 0 function_item (callee {huge_id} C.no_args)"
        parsed = parse_items([row])
        self.assertEqual(parsed[0].item_hash, 10**18 + 2)
        self.assertEqual(parsed[0].term.value, huge_id)

    def test_rejects_stubs_missing_bad_alignment_collisions_and_oversize(self):
        for kind in ("stub", "missing"):
            with self.subTest(kind=kind), self.assertRaisesRegex(LayoutError, kind):
                parse_items([f"{kind} 1 5 1 0 {MAIN}"])
        with self.assertRaisesRegex(LayoutError, "invalid alignment"):
            parse_items([f"code 2 5 3 0 {MAIN}"])
        with self.assertRaisesRegex(LayoutError, "hash collision"):
            plan([
                "code 8 5 1 0 function_item (callee 8 C.no_args)",
                "code 8 5 1 0 function_item (callee 9 C.no_args)",
            ], [], main_item="function_item (callee 8 C.no_args)")
        with self.assertRaisesRegex(LayoutError, "image limit"):
            plan([f"code 2 600 1 0 {MAIN}"], [], main_item=MAIN, max_image_size=512)

    def test_rejects_runtime_items_without_a_windows_binding(self):
        with self.assertRaisesRegex(LayoutError, "no Windows binding"):
            plan(synthetic_items(), ["routine_item R.Start"], main_item=MAIN)

    def test_all_current_reachable_survey_rows_parse_and_runtime_dependencies_plan(self):
        survey_dir = PORT / "out" / "compiler-reachable"
        main_path = survey_dir / "SurveyMain.lines"
        runtime_path = survey_dir / "runtime-required"
        survey_files = sorted(survey_dir.glob("Survey[0-9]*.lines"))
        if not main_path.is_file() or not runtime_path.is_file() or not survey_files:
            self.skipTest("current compiler-reachable survey output is not present")

        expected_main = main_item_from_survey(main_path)
        item_rows = []
        parsed_count = 0
        for path in survey_files:
            for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                line = raw.strip()
                if not line:
                    continue
                if line.startswith("needs "):
                    parse_item(line[6:])
                elif line.startswith("runtime "):
                    parse_item(line[8:])
                else:
                    row = _parse_row(line, line_number)
                    parsed_count += 1
                    if row.term.text == expected_main:
                        item_rows = [line]
        self.assertGreater(parsed_count, 0)
        self.assertEqual(len(item_rows), 1, "SurveyMain wrapper must have one code row")

        layout = plan(item_rows, runtime_path, main_item=main_path)
        self.assertEqual(layout.main_item, expected_main)
        self.assertEqual(layout.offset_of(layout.main_item), 32)
        self.assertGreater(len(layout.system_calls), 0)
        self.assertIn("routine_item R.Spawn", layout.offsets)
        self.assertEqual(layout.offset_of("static_item 2001") % PAGE_SIZE, 0)


if __name__ == "__main__":
    unittest.main()
