"""Black-box CLI tests with a Windows process, never the real compiler."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import fixture
from bootstrap.stages import plan, runner

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[1]


def make_repo(repo):
    for label, deps in [("library/core", []), ("compiler/antt", []),
                        ("compiler/cli/rattle", ["compiler/antt"])]:
        folder = repo / label
        (folder / "src").mkdir(parents=True)
        name = folder.name
        rule = "rattle_binary" if name == "rattle" else "rattle_library"
        rows = "".join(f'        "//{dep}",\n' for dep in deps)
        (folder / "BUILD.bazel").write_text(
            f'{rule}(\n    name = "{name}",\n    deps = [\n{rows}    ],\n)\n', encoding="utf-8")
        root = "main.rt" if name == "rattle" else "lib.rt"
        (folder / "src" / root).write_bytes(b"fixture source\n")
    (repo / "compiler/cli/rattle/profile.txt").write_bytes(b"c 1234 5678\n")


class CommandLine(unittest.TestCase):
    def test_limit_uses_quoted_utf16(self):
        plan.Command(("cc.exe", "x" * 32759), Path("ok")).check_length()
        with self.assertRaisesRegex(ValueError, "32767"):
            plan.Command(("cc.exe", "\U0001f600 " * 11000), Path("bad")).check_length()

    def test_real_dry_run_without_bootstrap(self):
        with tempfile.TemporaryDirectory(dir=HERE) as scratch:
            out = Path(scratch) / "absent"
            result = subprocess.run(
                [sys.executable, "-B", "-m", "bootstrap.stages", "--dry-run", "--commands",
                 "--out", out, "--whole-program"], cwd=WORKSPACE, capture_output=True,
                text=True, errors="replace", timeout=60)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("bootstrap.exe", result.stderr)
            self.assertIn("image.exe", result.stderr)
            self.assertFalse(out.exists())
            self.assertNotIn("Traceback", result.stderr)
            actions = [json.loads(line) for line in result.stdout.splitlines()]
            o3 = [a for a in actions if "--whole-program" in a["argv"]]
            self.assertEqual([a["stage"] for a in o3], [4, 5])
            self.assertTrue(all("--profile" in a["argv"] for a in o3))


@unittest.skipUnless(os.name == "nt", "requires native Windows processes")
class ProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(dir=HERE, prefix="Windows fixture & ")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.exe = fixture.build(Path(cls.temp.name))

    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=self.temp.name, prefix="build (test) ")
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        self.repo = self.home / "source & inputs"
        self.out = self.home / "output folder"
        self.log = self.home / "argv.jsonl"
        make_repo(self.repo)

    def invoke(self, *args, mode="", success=True, builder=False, bootstrap=None):
        command = [sys.executable, "-B", "-m", "bootstrap.stages",
                   "--repo", self.repo, "--out", self.out, "--bootstrap", bootstrap or self.exe,
                   "--image-builder" if builder else "--image", self.exe, *args]
        env = dict(os.environ, RATTLE_FIXTURE_LOG=str(self.log), RATTLE_FIXTURE_MODE=mode,
                   TMP=str(self.home), TEMP=str(self.home))
        result = subprocess.run(command, cwd=WORKSPACE, env=env, capture_output=True,
                                text=True, errors="replace", timeout=90)
        self.assertEqual(result.returncode, 0 if success else 1, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def calls(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8-sig").splitlines()]

    def test_createprocess_quoting(self):
        # Stress the argument boundary independently of the Rattle identifier grammar.
        value = 'a "quoted" value & %PATH% ' + chr(0x03BE) + chr(92)
        argv = ("object", "--crate-name", value, "--output", "quoted file.object")
        cmd = plan.Command((str(self.exe), *argv), self.home / argv[-1])
        with patch.dict(os.environ, RATTLE_FIXTURE_LOG=str(self.log), RATTLE_FIXTURE_MODE=""):
            runner.run(cmd, self.home)
        self.assertEqual(self.calls(), [list(argv)])

    def test_complete_and_resume(self):
        dry = self.invoke("--dry-run", "--commands", builder=True)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.log.exists())
        expected = [json.loads(line)["argv"][1:] for line in dry.stdout.splitlines()]
        result = self.invoke(builder=True)
        self.assertIn("byte-identical", result.stderr)
        self.assertEqual(self.calls(), expected)
        self.assertTrue(any("source & inputs" in arg for call in expected for arg in call))
        self.assertEqual(sum("--profile" in call for call in expected), 6)
        self.assertEqual(sum("--shims" in call for call in expected), 1)
        self.assertEqual((self.out / "rattle.exe").read_bytes(), self.exe.read_bytes())
        self.invoke("--resume", builder=True)
        self.assertEqual(self.calls(), expected)
        profile = self.repo / "compiler/cli/rattle/profile.txt"
        profile.write_bytes(b"c 1234 0000\n")
        self.assertIn("stage4.json", self.invoke("--resume", builder=True, success=False).stderr)
        profile.write_bytes(b"c 1234 5678\n")
        (self.out / "stage3/core.bodies").write_bytes(b"damaged")
        bad = self.invoke("--resume", builder=True, success=False)
        self.assertIn("checkpoint", bad.stderr)
        self.assertEqual(self.calls(), expected)

    def test_whole_program_mismatch(self):
        result = self.invoke("--whole-program", mode="mismatch", success=False)
        self.assertIn("rattle.object", result.stderr)
        self.assertFalse((self.out / "rattle.exe").exists())
        combined = [a for a in self.calls() if "--whole-program" in a]
        self.assertEqual(len(combined), 2)
        self.assertEqual(combined[0][-3:], ["rattle.bodies", "core.bodies", "antt.bodies"])
        calls = self.calls()
        check = self.invoke("--resume", "--whole-program", "--dry-run", success=False)
        self.assertIn("rattle.object", check.stderr)
        self.assertEqual(self.calls(), calls)

    def test_resume_prefix_and_reject_malformed_checkpoint(self):
        self.invoke("--through", "2")
        prefix = self.calls()
        self.invoke("--resume", "--through", "3")
        calls = self.calls()
        self.assertEqual(calls[:len(prefix)], prefix)
        self.assertEqual(calls[len(prefix)][0], "bodies")
        self.assertEqual(sum(a[0] == "link" for a in calls), 2)
        (self.out / "stage2.json").write_bytes(b"{")
        result = self.invoke("--resume", success=False)
        self.assertIn("stage2.json", result.stderr)
        self.assertEqual(self.calls(), calls)

    def test_elf_input_is_never_launched(self):
        bad = self.home / "bootstrap.exe"
        bad.write_bytes(b"\x7fELF" + bytes(256))
        result = self.invoke(bootstrap=bad, success=False)
        self.assertIn("ELF", result.stderr)
        self.assertFalse(self.log.exists())
        self.assertFalse(self.out.exists())

    def test_failures_and_fresh_retry(self):
        for mode, reason in [("fail", "23"), ("diagnostic", "fixture diagnostic"),
                             ("silent", "core.object"), ("elf", "ELF")]:
            with self.subTest(mode=mode):
                result = self.invoke("--through", "2", mode=mode, success=False)
                self.assertIn(reason, result.stderr)
                self.assertFalse((self.out / "stage2.json").exists())
                self.assertFalse((self.out / "stage2").exists())
        self.invoke("--resume", "--through", "2")
        self.assertFalse((self.out / "rattle.exe").exists())
        (self.repo / "library/core/src/lib.rt").write_bytes(b"changed")
        self.assertIn("checkpoint", self.invoke("--resume", success=False).stderr)

    def test_missing_dependency_and_profile(self):
        (self.repo / "compiler/antt/BUILD.bazel").unlink()
        (self.repo / "compiler/cli/rattle/profile.txt").unlink()
        result = self.invoke("--dry-run", success=False)
        self.assertIn("BUILD.bazel", result.stderr)
        self.assertIn("profile.txt", result.stderr)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.log.exists())
