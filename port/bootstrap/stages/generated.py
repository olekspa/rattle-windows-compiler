"""Validate the three source files generated before the Rattle stage builds."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Iterable


_GENERATED_ROOTS = {
    "listings": Path("compiler/backend/abi/tables/listings/src/lib.rt"),
    "logic-hashes": Path("compiler/proving/logic-hashes/src/lib.rt"),
    "source-hash": Path("compiler/cli/source-hash/src/lib.rt"),
}
_SOURCE_HASH_CRATE = Path("compiler/cli/source-hash")
_STAMP_RE = re.compile(
    rb'\A#!\[dialect\(Rust\)\]\r?\npub const HASH: &\[u8\] = b"([0-9a-f]{16})";\r?\n\Z'
)
_HASHES_PREFIX = b'#![dialect(Rust)]\npub const HASHES: &str = "'
_HASHES_SUFFIX = b'";\n'
_HASH_RE = re.compile(rb"[0-9a-f]{64}\Z")


def _has_suffix(path: Path, suffix: Path) -> bool:
    parts = path.parts
    return len(parts) >= len(suffix.parts) and parts[-len(suffix.parts) :] == suffix.parts


def _has_sequence(path: Path, sequence: Path) -> bool:
    parts = path.parts
    width = len(sequence.parts)
    return any(parts[index : index + width] == sequence.parts for index in range(len(parts) - width + 1))


def _read_nonempty(path: Path, what: str) -> bytes:
    try:
        if not path.is_file():
            raise FileNotFoundError(path)
        data = path.read_bytes()
    except OSError as exc:
        raise ValueError(f"missing {what}: {path}") from exc
    if not data.strip():
        raise ValueError(f"empty {what}: {path}")
    return data


def _present_generated(roots: Iterable[Path]) -> set[str]:
    present: set[str] = set()
    for root in roots:
        root = Path(root)
        for name, suffix in _GENERATED_ROOTS.items():
            if _has_suffix(root, suffix):
                present.add(name)
    return present


def _configured_root(repo: Path, generated: Path, root: Path) -> Path:
    """Resolve a root path, allowing graph paths to be relative to repo or build."""
    root = Path(root)
    repo = repo.resolve()
    generated = generated.resolve()

    # Generated roots always come from the configured output tree, even when the
    # graph was described with the repository's usual ``build/`` path.
    for suffix in _GENERATED_ROOTS.values():
        if _has_suffix(root, suffix):
            candidate = generated / suffix
            if candidate.is_file():
                return candidate.absolute()

    candidates = [root] if root.is_absolute() else []
    if not root.is_absolute():
        if root.parts and root.parts[0] == "build":
            candidates.append(generated.joinpath(*root.parts[1:]))
        candidates.extend((generated / root, repo / root))

    for candidate in candidates:
        if candidate.is_file():
            return candidate.absolute()
    raise ValueError(f"missing crate root: {root}")


def _source_name(repo: Path, generated: Path, path: Path) -> str:
    """Return the path spelling used by hash_sources.sh for one source file."""
    for base in (generated, repo):
        try:
            relative = path.relative_to(base)
            break
        except ValueError:
            continue
    else:
        raise ValueError(f"source is outside repo and generated build directory: {path}")

    # bootstrap/generate.py mirrors hash_sources.sh, whose inputs below build/
    # are named as though that directory were the repository root.
    if relative.parts and relative.parts[0] == "build":
        relative = Path(*relative.parts[1:])
    return relative.as_posix()


def source_stamp(repo: Path, generated: Path, roots: list[Path]) -> str:
    """Compute the 16-hex source stamp written by the upstream bootstrap.

    The source-hash crate is deliberately excluded to avoid hashing its own
    generated value. Each other crate contributes every ``.rt`` file beneath
    the directory containing its root module.
    """
    repo = Path(repo).resolve()
    generated = Path(generated).resolve()
    rows: list[str] = []

    for raw_root in roots:
        raw_root = Path(raw_root)
        if _has_sequence(raw_root, _SOURCE_HASH_CRATE):
            continue

        root = _configured_root(repo, generated, raw_root)
        for path in root.parent.rglob("*.rt"):
            try:
                contents = path.read_bytes()
            except OSError as exc:
                raise ValueError(f"cannot read compiler source: {path}") from exc
            digest = hashlib.sha256(contents).hexdigest()
            rows.append(f"{digest}  {_source_name(repo, generated, path)}\n")

    # This is the same byte stream built by bootstrap/generate.py and the
    # upstream hash_sources.sh pipeline: sorted sha256sum-style rows, then a
    # second SHA-256, truncated to 16 lowercase hex characters.
    joined = "".join(sorted(rows)).encode("utf-8")
    return hashlib.sha256(joined).hexdigest()[:16]


def _validate_listing(repo: Path, path: Path) -> None:
    data = _read_nonempty(path, "generated assembly listing")
    source = repo / "compiler/backend/abi/tables/listings/line.rt"
    try:
        header = source.read_bytes()
    except OSError as exc:
        raise ValueError(f"cannot read assembly listing header: {source}") from exc
    if not header:
        raise ValueError(f"empty assembly listing header: {source}")
    if not data.startswith(header):
        raise ValueError(f"generated assembly listing does not begin with {source}: {path}")
    body = data[len(header) :]
    if not body.strip() or not body.startswith(b"pub const COUNT:"):
        raise ValueError(f"generated assembly table is missing after the listing header: {path}")


def _validate_logic_hashes(path: Path) -> None:
    data = _read_nonempty(path, "generated logic hashes").replace(b"\r\n", b"\n")
    if not data.startswith(_HASHES_PREFIX) or not data.endswith(_HASHES_SUFFIX):
        raise ValueError(f"generated logic hashes have an invalid HASHES declaration: {path}")

    payload = data[len(_HASHES_PREFIX) : -len(_HASHES_SUFFIX)]
    if not payload.strip() or b'"' in payload or b"\\" in payload:
        raise ValueError(f"generated logic hashes have an empty or escaped payload: {path}")

    rows = payload.splitlines()
    if not rows:
        raise ValueError(f"generated logic hashes contain no libraries: {path}")
    for number, row in enumerate(rows, 1):
        fields = row.split()
        if len(fields) < 3 or not _HASH_RE.fullmatch(fields[1]):
            raise ValueError(f"invalid generated logic hash row {number}: {path}")
        if any(not field.endswith(b".antt") for field in fields[2:]):
            raise ValueError(f"invalid generated logic source path on row {number}: {path}")


def _validate_source_hash(path: Path, expected: str | None) -> None:
    data = _read_nonempty(path, "generated compiler source hash")
    match = _STAMP_RE.fullmatch(data)
    if match is None:
        raise ValueError(f"generated compiler source hash has an invalid HASH declaration: {path}")
    found = match.group(1).decode("ascii")
    if expected is not None and found != expected:
        raise ValueError(
            f"stale compiler source stamp in {path}: found {found}, expected {expected}"
        )


def validate(
    repo: Path,
    generated: Path,
    roots: list[Path],
    *,
    check_stamp: bool = True,
) -> None:
    """Validate generated compiler inputs already present in ``generated``.

    Only generated crates in ``roots`` are required, so small graphs that do
    not include any of these inputs need neither stage0 nor extra source mounts.
    Set ``check_stamp=False`` when the generated inputs are available but some
    source packages needed to recompute their stamp are not mounted.
    """
    repo = Path(repo).resolve()
    generated = Path(generated).resolve()
    present = _present_generated(roots)
    if not present:
        return

    paths = {name: generated / suffix for name, suffix in _GENERATED_ROOTS.items()}
    if "listings" in present:
        _validate_listing(repo, paths["listings"])
    if "logic-hashes" in present:
        _validate_logic_hashes(paths["logic-hashes"])
    if "source-hash" in present:
        expected = source_stamp(repo, generated, roots) if check_stamp else None
        _validate_source_hash(paths["source-hash"], expected)

