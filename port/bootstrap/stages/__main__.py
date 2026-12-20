"""Run with python -B -m bootstrap.stages from the workspace root."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys

from . import artifacts, generated, graph, plan, runner

WORKSPACE = Path(__file__).resolve().parents[2]


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=WORKSPACE / "upstream/rattle")
    parser.add_argument("--generated", type=Path, help="generated source tree (default REPO/build)")
    parser.add_argument("--out", type=Path, default=Path(__file__).parent / "work")
    parser.add_argument("--bootstrap", type=Path, help="stage 1 PE (default OUT/stage1/bootstrap.exe)")
    images = parser.add_mutually_exclusive_group()
    images.add_argument("--image", type=Path, help="matching prebuilt PE image (default OUT/image.exe)")
    images.add_argument("--image-builder", type=Path,
                        help="native adapter accepting --shims FILE --imports FILE --output FILE")
    parser.add_argument("--through", type=int, choices=range(2, 6), default=5)
    parser.add_argument("--whole-program", action="store_true",
                        help="combine all bodies into one profiled O3 object in stages 4 and 5")
    parser.add_argument("--resume", action="store_true", help="reuse only fully validated checkpoints")
    parser.add_argument("--dry-run", action="store_true", help="inspect and validate without writes or launches")
    parser.add_argument("--commands", action="store_true", help="emit planned cwd and argv as JSON lines")
    return parser.parse_args(argv)


def check_profile(path: Path):
    artifacts.plain(path)
    # Profile::parse ignores unrecognized lines. Require at least one usable record.
    text = path.read_text(encoding="utf-8")
    if not re.search(r"(?m)^(?:c [\da-fA-F]{1,16} [\da-fA-F]{1,16}|"
                     r"f [\da-fA-F]{1,16} [\da-fA-F]{1,8} [0-9a-z]+)(?: |$)", text):
        raise ValueError(f"no usable O3 profile records: {path}")


def build(args):
    repo = args.repo.resolve()
    generated_dir = (args.generated or repo / "build").resolve()
    out = args.out.resolve()
    if not out.is_relative_to(WORKSPACE) or out.is_relative_to(repo) or out.is_relative_to(generated_dir):
        raise ValueError(f"--out must be in the workspace and outside source trees: {out}")
    bootstrap = (args.bootstrap or out / "stage1/bootstrap.exe").absolute()
    builder = args.image_builder.absolute() if args.image_builder else None
    image = out / "stage2/image.exe" if builder else (args.image or out / "image.exe").absolute()
    profile = repo / "compiler/cli/rattle/profile.txt"
    crates, errors = graph.inspect(repo, generated_dir)
    complete_graph = not errors

    def check(what, function, *values, **options):
        try:
            function(*values, **options)
        except (ValueError, OSError) as error:
            errors.append(f"{what}: {error}")

    check("stage 1 bootstrap", artifacts.executable, bootstrap)
    check("image builder" if builder else "shared image", artifacts.executable, builder or image)
    if args.through >= 4:
        check("O3 profile", check_profile, profile)
    check("generated sources", generated.validate, repo, generated_dir,
          [c.root for c in crates.values()], check_stamp=complete_graph)
    if not complete_graph:
        print("incomplete graph, cannot verify the generated compiler source stamp", file=sys.stderr)

    print(f"{len(crates)} crates reachable" + (" (incomplete plan)" if errors else ""),
          file=sys.stderr)
    stages = {}
    if "compiler/antt" in crates and plan.TARGET in crates:
        for n in range(2, args.through + 1):
            folder = out / f"stage{n}"
            compiler = bootstrap if n == 2 else out / f"stage{n - 1}/rattle.exe"
            commands = plan.commands(crates, n, folder, compiler, image, profile,
                                     args.whole_program, builder)
            stages[folder] = commands
            counts = Counter()
            for cmd in commands:
                cmd.check_length()
                counts[cmd.output.suffix[1:]] += 1
                if args.commands:
                    print(json.dumps({"stage": n, "cwd": str(folder), "argv": cmd.argv}))
            print(f"stage {n}: {len(commands)} commands {dict(counts)}", file=sys.stderr)
    else:
        errors.append("compiler/cli/rattle must depend on compiler/antt for stage 2 shims")
    if args.dry_run and args.through == 5:
        print(f"planned: compare stage4 and stage5 recursively before installing {out / 'rattle.exe'}",
              file=sys.stderr)
    if errors:
        raise ValueError("\n".join(dict.fromkeys(errors)))
    if os.name != "nt" and not args.dry_run:
        raise ValueError("execution requires native Windows")

    # Check for gaps before launching anything. Never build over part of an older run.
    gap = False
    for folder in stages:
        occupied = os.path.lexists(folder) or os.path.lexists(folder.with_suffix(".json"))
        if occupied and (gap or not args.resume):
            reason = "missing earlier stage" if gap else "use --resume or a new --out"
            raise ValueError(f"{folder}: already exists, {reason}")
        gap = gap or not occupied

    key = runner.fingerprint([runner.source_key(repo, crates), artifacts.digest(bootstrap),
                              artifacts.digest(builder or image)])
    for folder, commands in stages.items():
        if folder.name == "stage4":
            key = runner.fingerprint([key, artifacts.digest(profile)])
        if not args.dry_run:
            print(f"building or checking {folder.name}", file=sys.stderr, flush=True)
        key = runner.stage(folder, commands, key, args.resume, args.dry_run)
    if args.dry_run:
        if args.through == 5 and key is not None:
            artifacts.compare(out / "stage4", out / "stage5")
        print("dry run only, no compiler launched or files written", file=sys.stderr)
    elif args.through == 5:
        digest = runner.install(out)
        print(f"stages 4 and 5 byte-identical, unproved compiler {out / 'rattle.exe'} "
              f"SHA256 {digest}", file=sys.stderr)
    else:
        print(f"completed through stage {args.through}, no fixed-point check", file=sys.stderr)


def main(argv=None):
    try:
        build(arguments(argv))
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
