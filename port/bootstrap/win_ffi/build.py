"""Compile AnTT with the local Rust toolchain without modifying Cargo caches."""

import os
from pathlib import Path
from subprocess import run

PORT = Path(__file__).resolve().parents[2]
RUSTC = PORT.parent / "tool/bin/rustc.exe"
DEPS = ("elab", "meter", "native", "process_sys", "terms", "text")


def _compile(folder, args):
    env = dict(os.environ, TMP=str(folder), TEMP=str(folder))
    result = run([RUSTC, "--edition=2024", "-Coverflow-checks=yes", "-Copt-level=1",
                  *args], cwd=folder, env=env, timeout=180, capture_output=True,
                 creationflags=0x08000000)
    detail = (result.stdout + result.stderr).decode(errors="replace")
    if result.returncode:
        raise ValueError(f"AnTT rustc failed: {detail[:3500]}")
    return detail


def dependencies():
    # Use port/host's native test profile. Release rlibs can be bitcode only.
    root = PORT / "out/target/debug"
    paths = sorted(root.rglob("lib*.rlib"))
    search = [f"-Ldependency={p}" for p in sorted({p.parent for p in paths})]
    externs = []
    for suffix in DEPS:
        name = "antt_" + suffix
        matches = [p for p in paths if p.name.startswith(f"lib{name}-")]
        if len(matches) != 1:
            raise ValueError(f"expected one native {name} rlib in {root}, found {len(matches)}")
        externs.extend(["--extern", f"{name}={matches[0]}"])
    return search, externs


def facade(folder):
    search, externs = dependencies()
    src = PORT / "upstream/rattle/compiler/antt-facade/src/lib.rs"
    _compile(folder, ["--crate-name", "antt_facade", "--crate-type=rlib",
                      "-Funsafe-code", "-Zallow-features=", *search, *externs, src])
    return folder / "libantt_facade.rlib"


def staticlib(folder, source):
    lib = facade(folder)
    search, _ = dependencies()
    return _compile(folder, ["--crate-name", "win_ffi", "--crate-type=staticlib",
                             "--print=native-static-libs", *search, "--extern",
                             f"antt_facade={lib}", source, "-o", "win_ffi.lib"])


def link_args(folder, linker, sdk, source):
    path = folder / "shims.rs"
    path.write_text(source, encoding="utf-8")
    diagnostics = staticlib(folder, path)
    libraries = next((line.removeprefix("note: native-static-libs: ").split()
                      for line in diagnostics.splitlines()
                      if line.startswith("note: native-static-libs: ")), None)
    if not libraries:
        raise ValueError("rustc did not report native AnTT dependencies")
    # Let the CRT initialize Rust's process and TLS support. The PE startup
    # routine already ends in ExitProcess and never returns to the CRT.
    vc = linker.parents[3] / "lib/x64"
    ucrt = sdk.parents[1] / "ucrt/x64"
    # inputs.obj carries an unused /MT default. Rust requests the dynamic CRT.
    return ["/entry:mainCRTStartup", "/alternatename:main=rt_entry", "/nodefaultlib:libcmt",
            f"/libpath:{vc}", f"/libpath:{sdk}", f"/libpath:{ucrt}",
            "win_ffi.lib", *libraries]
