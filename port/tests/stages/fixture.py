"""Build the native Windows executable used by the stage integration tests."""

import os
import subprocess
import tempfile
from pathlib import Path


def build(folder: Path) -> Path:
    """Compile Fixture.cs as an x64 Windows executable into ``folder``."""
    destination = Path(folder).resolve()
    destination.mkdir(parents=True, exist_ok=True)

    source = Path(__file__).with_name("Fixture.cs").resolve()
    windows_dir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    compiler = windows_dir / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
    if not compiler.is_file():
        raise FileNotFoundError("Framework64 v4 csc.exe not found: {}".format(compiler))

    executable = destination / "fixture.exe"
    with tempfile.TemporaryDirectory(prefix="rattle-fixture-csc-", dir=str(source.parent)) as scratch:
        environment = os.environ.copy()
        environment["TEMP"] = scratch
        environment["TMP"] = scratch
        subprocess.run(
            [
                str(compiler),
                "/nologo",
                "/target:exe",
                "/platform:x64",
                "/optimize+",
                "/debug-",
                "/reference:System.Web.Extensions.dll",
                "/out:" + str(executable),
                str(source),
            ],
            check=True,
            cwd=str(destination),
            env=environment,
        )

    if not executable.is_file():
        raise RuntimeError("csc.exe completed without producing {}".format(executable))
    return executable
