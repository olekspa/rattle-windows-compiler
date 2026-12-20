"""Run a single producer at a time and seal successful stage directories."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

from . import artifacts
from .plan import Command


def fingerprint(value) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def source_key(repo, crates) -> str:
    paths = set()
    for crate in crates.values():
        paths.add(repo / crate.label.split(":")[0] / "BUILD.bazel")
        paths.add(crate.root)
        paths.update(crate.root.parent.rglob("*.rt"))
    return fingerprint([(str(p), artifacts.digest(p)) for p in sorted(paths)])


def require_output(path: Path) -> None:
    artifacts.plain(path)
    if not path.stat().st_size:
        raise ValueError(f"empty output: {path}")


def run(command: Command, folder: Path) -> None:
    command.check_length()
    if os.path.lexists(command.output):
        raise ValueError(f"unexpected pre-existing output: {command.output}")
    env = os.environ.copy()
    for name in ("ANTT", "TIME", "MAX_TYPE_DEPTH", "SEARCH_DEPTH", "MAX_MACRO_DEPTH"):
        env.pop(name, None)
    env.update(LC_ALL="C", TEMP=str(folder), TMP=str(folder))
    # subprocess quotes each argument for CreateProcess. Never evaluate a shell string.
    try:
        result = subprocess.run(command.argv, cwd=folder, env=env, shell=False,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError as error:
        raise ValueError(f"{command.output}: cannot launch {command.argv[0]}: {error}") from error
    message = result.stdout.decode("utf-8", errors="replace")
    if message:
        print(message, file=sys.stderr, end="" if message.endswith("\n") else "\n")
    if result.returncode or re.search(
        r"(?im)^\s*(?:(?:fatal )?error(?:\[[^\]]+\])?:|found [1-9][0-9]* errors?\b)", message
    ):
        raise ValueError(f"{command.output}: exit {result.returncode}, compiler diagnostic or failure\n"
                         f"  {subprocess.list2cmdline(command.argv)}")
    require_output(command.output)
    if command.output.suffix == ".exe":  # the stage 2 image adapter
        artifacts.executable(command.output)


def inventory(folder: Path, commands: list[Command]) -> dict[str, str]:
    if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
        raise ValueError(f"not a regular stage directory: {folder}")
    expected = {cmd.output.name for cmd in commands[:-1]} | {"rattle.exe"}
    actual = {p.name for p in folder.iterdir()}
    if actual != expected:
        raise ValueError(f"{folder}: missing {sorted(expected-actual)}, unexpected {sorted(actual-expected)}")
    artifacts.executable(folder / "rattle.exe")
    if "image.exe" in expected:
        artifacts.executable(folder / "image.exe")
    result = {}
    for name in sorted(expected):
        path = folder / name
        require_output(path)
        result[name] = artifacts.digest(path)
    return result


def stage(folder: Path, commands: list[Command], previous: str, resume: bool,
          dry_run: bool = False) -> str | None:
    """Validate the complete prefix. No hash or log is written inside compared trees."""
    checkpoint = folder.with_suffix(".json")
    key = fingerprint([1, previous, [c.argv for c in commands]])
    if os.path.lexists(checkpoint) or os.path.lexists(folder):
        if not resume:
            raise ValueError(f"{folder}: already exists, use --resume or a new --out")
        artifacts.plain(checkpoint)
        try:
            saved = json.loads(checkpoint.read_bytes())
        except ValueError as error:
            raise ValueError(f"{checkpoint}: malformed checkpoint: {error}") from error
        current = {"inputs": key, "outputs": inventory(folder, commands)}
        if saved != current:
            raise ValueError(f"{checkpoint}: stale or damaged checkpoint (inputs or outputs changed)")
        print(f"{folder.name}: validated checkpoint", file=sys.stderr)
        return fingerprint(current)
    if dry_run:
        return None

    folder.mkdir(parents=True)
    try:
        for command in commands:
            run(command, folder)
        linked = commands[-1].output
        artifacts.executable(linked)
        linked.rename(folder / "rattle.exe")
        current = {"inputs": key, "outputs": inventory(folder, commands)}
        pending = folder.with_name(f"{folder.name}-{uuid.uuid4().hex}.tmp")
        with pending.open("x", encoding="utf-8") as stream:
            json.dump(current, stream, indent=2)
        pending.rename(checkpoint)
        return fingerprint(current)
    except BaseException:
        # Keep the evidence and make a subsequent --resume possible after a normal failure.
        if not os.path.lexists(checkpoint) and folder.is_dir():
            failed = folder.with_name(f"failed-{folder.name}-{uuid.uuid4().hex}")
            folder.rename(failed)
            print(f"partial outputs retained in {failed}", file=sys.stderr)
        raise


def install(out: Path) -> str:
    left, right = out / "stage4", out / "stage5"
    artifacts.compare(left, right)
    source = right / "rattle.exe"
    artifacts.executable(source)
    target = out / "rattle.exe"
    if os.path.lexists(target):
        artifacts.executable(target)
        if artifacts.digest(target) != artifacts.digest(source):
            raise ValueError(f"refusing to overwrite different installed compiler: {target}")
    else:
        temp = out / f"install-{uuid.uuid4().hex}.tmp"
        with source.open("rb") as src, temp.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        if artifacts.digest(temp) != artifacts.digest(source):
            raise ValueError(f"copy differs from stage 5: {temp}")
        temp.rename(target)
    return artifacts.digest(target)
