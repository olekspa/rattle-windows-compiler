import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
from runtime_ids import decode_runtime_file, runtime_ids  # noqa: E402


class RuntimeIdTests(unittest.TestCase):
    def test_every_survey_system_call_maps_to_upstream_name(self):
        survey = ROOT / "out/compiler-runtime/SurveyRuntime.lines"
        self.assertTrue(survey.exists(), "run the native runtime survey first")
        mapping = runtime_ids()
        self.assertIn("report", mapping.values())
        entries = []
        for line in survey.read_text(encoding="utf-8").splitlines():
            match = re.search(r"routine_item \(R\.SystemCall (\d+)\)$", line)
            if match:
                self.assertIn(int(match.group(1)), mapping, line)
                entries.append(line)
        self.assertGreater(len(entries), 0)
        with tempfile.TemporaryDirectory() as folder:
            required = Path(folder) / "runtime-required"
            required.write_text("\n".join(entries), encoding="utf-8")
            decoded = decode_runtime_file(required)
        self.assertEqual(len(entries), len(decoded))

    def test_unknown_runtime_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            required = Path(folder) / "runtime-required"
            required.write_text("routine_item (R.SystemCall 0)\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unmapped Windows runtime"):
                decode_runtime_file(required)


if __name__ == "__main__":
    unittest.main()
