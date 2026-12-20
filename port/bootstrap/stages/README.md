# Native Windows Rattle stages 2–5

Use 64-bit Python 3.12 or newer from the workspace root. No shell, WSL, Cargo
download or package installation is involved. The tests compile a small managed
x64 PE with the local .NET Framework 4.x compiler. They use only temporary
subdirectories of `tests/stages`.

```powershell
$py = "$HOME\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
& $py -B -m unittest discover -s tests/stages -v
& $py -B -m bootstrap.stages --dry-run
& $py -B -m bootstrap.stages --dry-run --whole-program --commands |
    Select-String -SimpleMatch '"--whole-program"'
```

Until the bootstrap executable and shared image exist, both dry runs should
exit 1. Check `$LASTEXITCODE`.
The dry run emits counts and prerequisite errors on stderr. With `--commands`,
stdout contains one JSON object per planned process with stage, cwd and argv.
On missing metadata the plan is partial, with provisional paths for absent
roots and no way to enumerate unknown transitive edges. No command from a
partial graph is executed. A valid dry run exits 0 without creating outputs.

## Inputs for a real build

Supply a complete Rattle source tree with `--repo` (default `upstream/rattle`).
Preserve source symlinks and the logical crate paths used by the source hash.
The stages consume the three generated crates under `REPO/build` or a
`--generated` directory laid out like that build tree. The upstream generation
step requires AnTT, the model and logic dependencies outside this driver's
scope. Source hash validation uses the procedure in `bootstrap/generate.py`.

Set `--bootstrap` to a trusted stage 1 x64 PE implementing the bootstrap CLI.
Supply either a matching prebuilt x64 PE via `--image` or a trusted
`--image-builder` executable. The latter runs once in stage 2 as
`BUILDER --shims antt.shims --imports rattle.imports --output image.exe`.
It must build the native image for those exact inputs, including the foreign
runtime. A prebuilt image's compatibility depends on the provider and the
compiler's link checks. The driver checks PE structure and hashes inputs.
It cannot establish ABI compatibility from a PE header.

The checked-in upstream hosted linker explicitly consumes ELF
(`compiler/backend/abi/ffi/hosted/src/lib.rt`). A functioning native compiler
and compatible image/link backend are prerequisites. This driver does not
port that backend or produce stage 1. The supplied fixtures only exercise
process orchestration. All real links use upstream's `--unproved`.

After those inputs exist, use paths such as the following.

```powershell
$inputs = @('--whole-program', '--repo', '.\upstream\rattle',
            '--bootstrap', '.\out\compiler-native\rattle-bootstrap.exe', '--image', '.\inputs\image.exe',
            '--out', '.\bootstrap\stages\work')
& $py -B -m bootstrap.stages @inputs --dry-run
& $py -B -m bootstrap.stages @inputs --through 3
& $py -B -m bootstrap.stages @inputs --resume
```

## Ordering, checkpoints and publication

* Stage 2 runs baseline objects, interfaces and codegen interfaces in dependency
  order, then AnTT shims, sorted object imports, optional image construction
  and link. Stage 3 builds bodies and development objects. Each optimized
  object takes its own bodies first and a fresh DFS postorder of its dependencies.
* Stages 4 and 5 default to the per-crate `-O3 --profile` of `bootstrap.sh`.
  `--whole-program` selects the alternate O3 mode in `cli/rattle/src/bodies.rt`.
  It builds a single rattle object from every crate's bodies and links only that
  object. Use the same mode when resuming. Both modes use the checked-in profile.
* Each process runs synchronously in its own stage's directory. Arguments are
  passed as a list, with short stage-local paths. The driver checks the quoted
  UTF-16 command length, forwards diagnostics and rejects nonzero status,
  error diagnostics, absent or empty outputs, and non-PE links. Use trusted
  tools only. Running a process with its cwd and TEMP set is not containment.
* Keep the inputs unchanged during a build. Use a dedicated workspace output
  directory outside the source trees. Stage JSON files beside the directories
  record hashes of inputs, command arguments, the preceding checkpoint and
  every output. Resume checks the entire prefix and rejects stale checkpoints,
  unexpected entries and incomplete stages. A normal failed process leaves
  its files in a uniquely named failed-stage directory. Use a fresh output
  directory after a hard interruption or a stale checkpoint.
* Only a complete byte comparison of both trees permits copying stage 5 to
  `OUT/rattle.exe`. The driver prints its SHA-256 and refuses to overwrite a
  different existing compiler. No timestamps, logs or checkpoint files are
  added to the compared trees.
