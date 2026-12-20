"""Construct argv vectors in the dependency order of bootstrap/steps.sh."""
from dataclasses import dataclass
import os
from pathlib import Path, PureWindowsPath
import re
import subprocess

from .graph import Crate, order

TARGET = "compiler/cli/rattle"
LIBRARIES = "core,os,access,heap,global,alloc,std"


@dataclass(frozen=True)
class Command:
    argv: tuple[str, ...]
    output: Path

    def check_length(self) -> None:
        # CreateProcessW's limit includes the terminating NUL, in UTF-16 units.
        size = len(subprocess.list2cmdline(self.argv).encode("utf-16-le")) // 2 + 1
        if size > 32767:
            raise ValueError(f"{self.output}: Windows command line too long ({size} > 32767)")


def commands(crates: dict[str, Crate], stage: int, folder: Path, compiler: Path,
             image: Path, profile: Path, whole_program: bool = False,
             image_builder: Path | None = None) -> list[Command]:
    if stage not in range(2, 6):
        raise ValueError(f"invalid stage {stage}")
    result = []

    def local(path: Path) -> str:
        # Keep even the widest object/link invocation short. Rattle splits paths on /.
        try:
            return Path(os.path.relpath(path, folder)).as_posix()
        except ValueError:  # different drive
            return path.as_posix()

    def step(name: str, action: str, args: list[str]) -> None:
        # cli::arguments::parse_name plus Windows device names such as CON.
        if (not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name)
                or name in {"_", "crate", "self", "Self", "super", "extern"}
                or PureWindowsPath(name).is_reserved()):
            raise ValueError(f"invalid Windows Rattle crate name: {name!r}")
        output = folder / f"{name}.{action}"
        argv = (str(compiler), action, "--library-crates", LIBRARIES,
                "--crate-name", name, "--output", output.name, *args)
        result.append(Command(argv, output))

    def source(crate: Crate, action: str) -> None:
        args = []
        for dep in crate.deps:
            name = crates[dep].name
            args.extend(["--interface", name + ".interface",
                         "--codegen-interface", name + ".codegen-interface"])
        if action == "object":
            args.append("--baseline")
        step(crate.name, action, [*args, local(crate.root)])

    for crate in crates.values():
        source(crate, "object" if stage == 2 else "bodies")
        source(crate, "interface")
        source(crate, "codegen-interface")

    combined = whole_program and stage >= 4
    objects = (["rattle.object"] if combined else
               sorted(c.name + ".object" for c in crates.values()))
    if stage == 2:
        source(crates["compiler/antt"], "shims")
        step("rattle", "imports", objects)
        if image_builder is not None:
            result.append(Command((str(image_builder), "--shims", "antt.shims",
                                   "--imports", "rattle.imports", "--output", local(image)), image))
    else:
        flags = ["-O3", "--profile", local(profile)] if stage >= 4 else []
        if combined:
            flags.append("--whole-program")
        for label in ([TARGET] if combined else crates):
            # Each input closure gets its own DFS, not a filter of the global order.
            below = order(crates, label)[:-1]
            bodies = [crates[k].name + ".bodies" for k in [label, *below]]
            step(crates[label].name, "object", [*flags, *bodies])

    step("rattle", "link", ["--unproved", "--image", local(image), *objects])
    return result
