"""Check native stage commands against the actual partial Rattle snapshot."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import unittest


WORKSPACE = Path(__file__).resolve().parents[2]
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from bootstrap.stages import graph, plan  # noqa: E402


LIBRARIES = "core,os,access,heap,global,alloc,std"


class StagePlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = WORKSPACE / "upstream" / "rattle"
        cls.crates, _ = graph.inspect(cls.repo, cls.repo / "build")

    def setUp(self) -> None:
        # These are hypothetical working directories. Planning must not create
        # stage outputs or modify the checked-in partial snapshot.
        self.output_root = WORKSPACE / "tests" / "stages" / "_planned"
        self.image = self.repo / "build" / "cargo" / "x86_64-unknown-linux-musl" / "release" / "image"
        self.profile = self.repo / "compiler" / "cli" / "rattle" / "profile.txt"

    def _order(self) -> list[str]:
        labels = graph.order(self.crates, plan.TARGET)
        self.assertTrue(labels)
        self.assertEqual(labels[-1], plan.TARGET)
        position = {label: index for index, label in enumerate(labels)}
        for label in labels:
            for dependency in self.crates[label].deps:
                self.assertLess(position[dependency], position[label])
        return labels

    @staticmethod
    def _local(path: Path, folder: Path) -> str:
        return Path(os.path.relpath(path, folder)).as_posix()

    def _step(
        self, folder: Path, compiler: Path, name: str, action: str, args: list[str]
    ) -> tuple[str, ...]:
        return (
            str(compiler),
            action,
            "--library-crates",
            LIBRARIES,
            "--crate-name",
            name,
            "--output",
            f"{name}.{action}",
            *args,
        )

    def _source_args(self, label: str, action: str, folder: Path) -> list[str]:
        crate = self.crates[label]
        args: list[str] = []
        for dep_label in crate.deps:
            dep = self.crates[dep_label]
            args.extend(
                [
                    "--interface",
                    f"{dep.name}.interface",
                    "--codegen-interface",
                    f"{dep.name}.codegen-interface",
                ]
            )
        if action == "object":
            args.append("--baseline")
        args.append(self._local(Path(crate.root), folder))
        return args

    def test_actual_snapshot_roots_and_missing_root_error(self) -> None:
        labels = self._order()
        self.assertIn("compiler/antt", labels)

        # These generated crates are written by generate_sources() in
        # bootstrap/steps.sh. Their roots must come from this checkout's build/.
        expected_roots = {
            "compiler_source": self.repo / "build" / "compiler" / "cli" / "source-hash" / "src" / "lib.rt",
            "logic_hashes": self.repo / "build" / "compiler" / "proving" / "logic-hashes" / "src" / "lib.rt",
        }
        by_name = {crate.name: crate for crate in self.crates.values()}
        for name, root in expected_roots.items():
            with self.subTest(crate=name):
                self.assertIn(name, by_name)
                self.assertTrue(root.is_file())
                self.assertEqual(Path(by_name[name].root).resolve(), root.resolve())

        folder = self.output_root / "stage2"
        commands = plan.commands(
            self.crates,
            2,
            folder,
            self.repo / "build" / "stage1" / "bootstrap",
            self.image,
            self.profile,
        )
        for name, root in expected_roots.items():
            command = next(c for c in commands if c.output == folder / f"{name}.object")
            self.assertEqual((folder / command.argv[-1]).resolve(), root.resolve())

        # Partial snapshots can retain a fallback path for a missing root.
        # When that happens, the strict graph loader must reject it.
        absent_build = self.output_root / f"_missing_generated_{os.getpid()}"
        partial, errors = graph.inspect(self.repo, absent_build)
        self.assertTrue(partial)
        self.assertTrue(any("missing source root" in error for error in errors))
        with self.assertRaisesRegex(ValueError, "missing source root"):
            graph.load(self.repo, absent_build)

    def test_stage2_source_order_image_builder_and_link_argv(self) -> None:
        folder = self.output_root / "stage2"
        compiler = self.repo / "build" / "stage1" / "bootstrap"
        builder = self.repo / "build" / "image-builder.exe"
        commands = plan.commands(self.crates, 2, folder, compiler, self.image, self.profile)
        labels = self._order()
        self.assertTrue(all(command.output.is_absolute() for command in commands))
        self.assertEqual(
            plan.commands(
                self.crates,
                2,
                folder,
                compiler,
                self.image,
                self.profile,
                whole_program=True,
            ),
            commands,
        )

        expected_source_steps = [
            (self.crates[label].name, action)
            for label in labels
            for action in ("object", "interface", "codegen-interface")
        ]
        self.assertEqual(
            [
                (c.argv[c.argv.index("--crate-name") + 1], c.argv[1])
                for c in commands[: len(expected_source_steps)]
            ],
            expected_source_steps,
        )

        # Check a representative command in full against source_step()/step().
        target = self.crates[plan.TARGET]
        target_object = next(c for c in commands if c.output == folder / f"{target.name}.object")
        self.assertEqual(
            target_object.argv,
            self._step(
                folder,
                compiler,
                target.name,
                "object",
                self._source_args(plan.TARGET, "object", folder),
            ),
        )
        self.assertEqual(target_object.argv[-1], self._local(target.root, folder))

        with_builder = plan.commands(
            self.crates,
            2,
            folder,
            compiler,
            self.image,
            self.profile,
            image_builder=builder,
        )
        imports = next(i for i, c in enumerate(with_builder) if c.argv[1] == "imports")
        build_image = next(i for i, c in enumerate(with_builder) if c.argv[0] == str(builder))
        link_index = next(i for i, c in enumerate(with_builder) if c.argv[1] == "link")
        self.assertEqual((build_image, link_index), (imports + 1, imports + 2))
        self.assertEqual(
            [c.argv[1] for c in with_builder[-4:]],
            ["shims", "imports", "--shims", "link"],
        )
        self.assertEqual(
            with_builder[build_image].argv,
            (
                str(builder),
                "--shims",
                "antt.shims",
                "--imports",
                "rattle.imports",
                "--output",
                self._local(self.image, folder),
            ),
        )
        expected_objects = sorted(self.crates[label].name + ".object" for label in labels)
        self.assertEqual(
            with_builder[imports].argv,
            self._step(folder, compiler, "rattle", "imports", expected_objects),
        )
        link = with_builder[link_index]
        self.assertEqual(
            link.argv,
            self._step(
                folder,
                compiler,
                "rattle",
                "link",
                ["--unproved", "--image", self._local(self.image, folder), *expected_objects],
            ),
        )
        self.assertEqual(link.output, folder / "rattle.link")

    def test_stage3_dev_objects_and_stage4_stage5_whole_program_delta(self) -> None:
        labels = self._order()
        compiler = self.repo / "build" / "stage2" / "rattle"

        stage3_folder = self.output_root / "stage3"
        stage3 = plan.commands(self.crates, 3, stage3_folder, compiler, self.image, self.profile)
        stage3_whole = plan.commands(
            self.crates,
            3,
            stage3_folder,
            compiler,
            self.image,
            self.profile,
            whole_program=True,
        )
        self.assertEqual(stage3_whole, stage3)
        stage3_objects = [c for c in stage3 if c.argv[1] == "object"]
        self.assertEqual(len(stage3_objects), len(labels))
        target_bodies = next(c for c in stage3_objects if c.output == stage3_folder / "rattle.object")
        self.assertEqual(
            target_bodies.argv,
            self._step(
                stage3_folder,
                compiler,
                "rattle",
                "object",
                [
                    self.crates[label].name + ".bodies"
                    for label in [plan.TARGET, *graph.order(self.crates, plan.TARGET)[:-1]]
                ],
            ),
        )

        for stage in (4, 5):
            with self.subTest(stage=stage):
                folder = self.output_root / f"stage{stage}"
                normal = plan.commands(self.crates, stage, folder, compiler, self.image, self.profile)
                combined = plan.commands(
                    self.crates,
                    stage,
                    folder,
                    compiler,
                    self.image,
                    self.profile,
                    whole_program=True,
                )
                source_actions = {"bodies", "interface", "codegen-interface"}
                self.assertEqual(
                    [c.argv for c in combined if c.argv[1] in source_actions],
                    [c.argv for c in normal if c.argv[1] in source_actions],
                )
                self.assertEqual(
                    len([c for c in normal if c.argv[1] == "object"]), len(labels)
                )
                target_normal = next(
                    c for c in normal if c.output == folder / "rattle.object"
                )
                target_body_inputs = [
                    self.crates[label].name + ".bodies"
                    for label in [plan.TARGET, *graph.order(self.crates, plan.TARGET)[:-1]]
                ]
                self.assertEqual(
                    target_normal.argv,
                    self._step(
                        folder,
                        compiler,
                        "rattle",
                        "object",
                        ["-O3", "--profile", self._local(self.profile, folder), *target_body_inputs],
                    ),
                )
                combined_objects = [c for c in combined if c.argv[1] == "object"]
                self.assertEqual(len(combined_objects), 1)
                expected_args = [
                    "-O3",
                    "--profile",
                    self._local(self.profile, folder),
                    "--whole-program",
                    *[
                        self.crates[label].name + ".bodies"
                        for label in [plan.TARGET, *graph.order(self.crates, plan.TARGET)[:-1]]
                    ],
                ]
                self.assertEqual(
                    combined_objects[0].argv,
                    self._step(folder, compiler, "rattle", "object", expected_args),
                )
                self.assertEqual(combined[-1].argv[-1:], ("rattle.object",))


if __name__ == "__main__":
    unittest.main()
