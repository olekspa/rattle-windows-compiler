from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from bootstrap.stages import graph


WORKSPACE = Path(__file__).resolve().parents[2]


class RealMetadataTests(unittest.TestCase):
    def test_compiler_closure_matches_upstream_metadata(self) -> None:
        repo = WORKSPACE / "upstream" / "rattle"
        generated = repo / "build"
        crates, errors = graph.inspect(repo, generated)

        self.assertEqual(len(crates), 209)
        ordered = graph.order(crates, "compiler/cli/rattle")
        self.assertEqual(len(ordered), 209)
        self.assertEqual(list(crates), ordered)
        self.assertEqual(ordered[0], "library/core")
        self.assertEqual(ordered[-1], "compiler/cli/rattle")
        positions = {label: index for index, label in enumerate(ordered)}
        for label, crate in crates.items():
            for dependency in crate.deps:
                if dependency in positions:
                    self.assertLess(positions[dependency], positions[label], (label, dependency))

        listings = crates["compiler/backend/abi/tables/listings:table_listings"]
        self.assertEqual(
            listings.deps,
            (
                "library/core",
                "compiler/backend/x86/assembler",
                "library/std",
            ),
        )
        self.assertEqual(
            listings.root,
            (generated / "compiler/backend/abi/tables/listings/src/lib.rt").resolve(),
        )

        missing_target = repo / "compiler/backend/codegen/optimizing/x86/target/BUILD.bazel"
        if missing_target.exists():
            self.assertFalse(any(str(missing_target) in error for error in errors))
        else:
            self.assertTrue(any(str(missing_target) in error for error in errors), errors)

        sparse_root = repo / "compiler/cli/sparse/src/lib.rt"
        generated_sparse = generated / "compiler/cli/sparse/src/lib.rt"
        if not sparse_root.exists() and not (repo / "compiler/cli/sparse/src/main.rt").exists() and not generated_sparse.exists():
            self.assertTrue(any("compiler/cli/sparse:sparse_file" in error for error in errors), errors)
        else:
            self.assertFalse(any("missing source root for compiler/cli/sparse:sparse_file" in error for error in errors))

        if errors:
            with self.assertRaisesRegex(ValueError, "invalid crate graph"):
                graph.load(repo, generated)
        else:
            self.assertEqual(graph.load(repo, generated), crates)


class IsolatedGraphTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory(prefix="graph-", dir=Path(__file__).parent)
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.repo = self.root / "repo"
        self.generated = self.root / "generated"
        self.repo.mkdir()
        self.generated.mkdir()

    def write(self, relative: str, contents: str = "") -> Path:
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
        return path

    def crate(self, package: str, name: str, *, rule: str = "rattle_library", args: str = "") -> None:
        self.write(
            f"{package}/BUILD.bazel",
            f'{rule}(name = "{name}", {args})\n',
        )

    def source(self, package: str, name: str = "lib.rt", *, generated: bool = False) -> Path:
        base = self.generated if generated else self.repo
        path = base / package / "src" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
        return path

    def core(self) -> None:
        self.crate("library/core", "core", args="uses_core = False")
        self.source("library/core")

    def test_postorder_and_label_normalization(self) -> None:
        self.core()
        self.crate("a", "alpha", args='deps = ["//library/core"]')
        self.source("a")
        self.crate("b", "b", args='deps = ["//a:alpha"]')
        self.source("b")
        self.crate(
            "compiler/cli/rattle",
            "rattle",
            rule="rattle_binary",
            args='deps = ["//a:alpha", "//b"]',
        )
        self.source("compiler/cli/rattle", "main.rt")

        crates = graph.load(self.repo, self.generated)
        expected = ["library/core", "a:alpha", "b", "compiler/cli/rattle"]
        self.assertEqual(list(crates), expected)
        self.assertEqual(graph.order(crates, "//compiler/cli/rattle"), expected)
        self.assertEqual(crates["a:alpha"].deps, ("library/core",))

    def test_generated_crate_uses_expected_generated_root_before_generation(self) -> None:
        self.core()
        self.crate(
            "compiler/backend/listings",
            "table_listings",
            rule="printed_crate",
            args='deps = ["//library/core"]',
        )
        self.crate(
            "compiler/backend/generated_source",
            "generated_source",
            args='root = "source"',
        )
        self.crate(
            "compiler/cli/rattle",
            "rattle",
            rule="rattle_binary",
            args=(
                'deps = ["//compiler/backend/listings:table_listings", '
                '"//compiler/backend/generated_source:generated_source"]'
            ),
        )
        self.source("compiler/cli/rattle", "main.rt")

        crates, errors = graph.inspect(self.repo, self.generated)
        for label, package in (
            ("compiler/backend/listings:table_listings", "compiler/backend/listings"),
            ("compiler/backend/generated_source", "compiler/backend/generated_source"),
        ):
            expected = self.generated / package / "src/lib.rt"
            self.assertEqual(crates[label].root, expected.resolve())
            self.assertFalse(expected.exists())
            self.assertTrue(any(str(expected) in error for error in errors), errors)
        with self.assertRaisesRegex(ValueError, "invalid crate graph"):
            graph.load(self.repo, self.generated)

    def test_missing_dependency_is_a_placeholder_and_load_rejects_it(self) -> None:
        self.core()
        self.crate(
            "compiler/cli/rattle",
            "rattle",
            rule="rattle_binary",
            args='deps = ["//missing:ghost"]',
        )
        self.source("compiler/cli/rattle", "main.rt")

        crates, errors = graph.inspect(self.repo, self.generated)
        self.assertIn("missing:ghost", crates)
        ghost = crates["missing:ghost"]
        self.assertEqual(ghost.root, (self.repo / "missing/src/lib.rt").resolve())
        self.assertEqual(ghost.deps, ("library/core",))
        missing_build = str(self.repo / "missing/BUILD.bazel")
        self.assertTrue(any(missing_build in error for error in errors), errors)
        with self.assertRaisesRegex(ValueError, "missing.*BUILD.bazel"):
            graph.load(self.repo, self.generated)

    def test_ambiguous_and_missing_ordinary_roots_are_reported(self) -> None:
        self.core()
        self.crate("ambiguous", "ambiguous")
        self.source("ambiguous", "lib.rt")
        self.source("ambiguous", "main.rt")
        self.crate("missing_root", "missing_root")
        self.crate(
            "compiler/cli/rattle",
            "rattle",
            rule="rattle_binary",
            args='deps = ["//ambiguous", "//missing_root"]',
        )
        self.source("compiler/cli/rattle", "main.rt")

        crates, errors = graph.inspect(self.repo, self.generated)
        self.assertEqual(
            crates["missing_root"].root,
            (self.repo / "missing_root/src/lib.rt").resolve(),
        )
        self.assertTrue(any("ambiguous source roots for ambiguous" in error for error in errors), errors)
        self.assertTrue(any("missing source root for missing_root" in error for error in errors), errors)

    def test_cycles_and_output_name_collisions_are_reported(self) -> None:
        self.core()
        self.crate("first", "same", args='deps = ["//second:same"]')
        self.source("first")
        self.crate("second", "same", args='deps = ["//first:same"]')
        self.source("second")
        self.crate(
            "compiler/cli/rattle",
            "rattle",
            rule="rattle_binary",
            args='deps = ["//first:same"]',
        )
        self.source("compiler/cli/rattle", "main.rt")

        crates, errors = graph.inspect(self.repo, self.generated)
        self.assertTrue(any("dependency cycle" in error for error in errors), errors)
        self.assertTrue(any("crate output-name collision 'same'" in error for error in errors), errors)
        with self.assertRaisesRegex(ValueError, "dependency cycle"):
            graph.order(crates, "first:same")

    def test_unsafe_and_unsupported_dependencies_are_reported(self) -> None:
        self.core()
        self.crate(
            "compiler/cli/rattle",
            "rattle",
            rule="rattle_binary",
            args='deps = ["../../outside", "@external//pkg:crate"]',
        )
        self.source("compiler/cli/rattle", "main.rt")

        crates, errors = graph.inspect(self.repo, self.generated)
        self.assertIn("compiler/cli/rattle", crates)
        self.assertTrue(any("unsupported dependency '../../outside'" in error for error in errors), errors)
        self.assertTrue(any("unsupported dependency '@external//pkg:crate'" in error for error in errors), errors)

    def test_nonliteral_dependency_expressions_are_reported(self) -> None:
        self.core()
        self.write(
            "compiler/cli/rattle/BUILD.bazel",
            'rattle_binary(name = "rattle", deps = shared_deps)\n',
        )
        self.source("compiler/cli/rattle", "main.rt")

        _, errors = graph.inspect(self.repo, self.generated)
        self.assertTrue(any("unsupported deps expression" in error and "shared_deps" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
