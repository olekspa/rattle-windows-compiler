"""Isolated acceptance check for a completed, trusted stage-two input set."""

from pathlib import Path
from tempfile import TemporaryDirectory

from ..rt_object import read_object
from ..stages import graph, plan, runner
from ..win_ffi.generate import REPOSITORY, STAGE2_INPUTS
from .image import emit
from .resolve import resolve


def main():
    crates = graph.load(REPOSITORY, REPOSITORY / "build")
    paths = sorted(STAGE2_INPUTS / (c.name + ".object") for c in crates.values())
    # The producer schedules the interface after its object, and the imports
    # after antt.shims. Never consume the producer's in-progress output.
    if (not all(p.with_suffix(".interface").is_file() for p in paths)
            or not (STAGE2_INPUTS / "rattle.imports").is_file()):
        raise ValueError("waiting for completed stage-two objects and AnTT shims")
    program = resolve(tuple(map(read_object, paths)), "rattle")
    if not program.foreign:
        raise ValueError("stage-two compiler did not reach the AnTT facade")
    image = emit(program)
    print(f"{len(paths)} objects, {len(program.foreign.shims)} reached AnTT shims, "
          f"{len(image.data)} PE bytes", flush=True)

    with TemporaryDirectory(dir=Path(__file__).parent) as tmp:
        folder = Path(tmp)
        compiler = folder / "rattle.exe"
        compiler.write_bytes(image.data)
        steps = plan.commands(crates, 2, folder, compiler, folder/"image.exe", folder/"profile")
        for name in ("antt.shims", "antt.object"):
            step = next(s for s in steps if s.output.name == name)
            argv = list(step.argv)
            for i, arg in enumerate(step.argv):
                if arg in ("--interface", "--codegen-interface"):
                    argv[i+1] = (STAGE2_INPUTS / argv[i+1]).as_posix()
            runner.run(plan.Command(tuple(argv), step.output), folder)
            actual = step.output.read_bytes()
            if actual != (STAGE2_INPUTS / name).read_bytes():
                raise ValueError(f"stage-two compiler did not reproduce {name}")
            print(f"{name} matched all {len(actual)} bytes", flush=True)


if __name__ == "__main__":
    main()
