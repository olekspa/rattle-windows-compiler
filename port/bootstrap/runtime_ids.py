"""Resolve Rattle runtime SystemCall item ids from the pinned upstream sources."""
from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "upstream/rattle/compiler"
FNV_OFFSET = 0xCBF29CE484222325
FNV_PRIME = 0x100000001B3
MASK = (1 << 64) - 1


def _item_id(name: str) -> int:
    value = FNV_OFFSET
    for byte in name.encode("utf-8") + b"\xff":
        value = ((value ^ byte) * FNV_PRIME) & MASK
    return value


def runtime_ids() -> dict[int, str]:
    """Return item id to syscall name, derived from upstream CALLS and ItemId::root."""
    source = (UPSTREAM / "backend/runtime/src/calls.rt").read_text(encoding="utf-8")
    calls = re.findall(r'^\s*\("([a-zA-Z0-9_]+)"\s*,\s*\d+\s*,\s*\d+\s*\),', source, re.M)
    if not calls:
        raise ValueError("upstream CALLS table was empty or changed format")
    # runtime::report_if_wanted uses ItemId::root("report") outside the CALLS table.
    names = [*calls, "report"]
    result: dict[int, str] = {}
    for name in names:
        key = _item_id(name)
        if key in result and result[key] != name:
            raise ValueError(f"upstream runtime item id collision: {name} and {result[key]}")
        result[key] = name
    return result


def decode_runtime_file(path: Path) -> list[str]:
    """Decode every runtime SystemCall required by the backend survey."""
    mapping = runtime_ids()
    decoded = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.search(r"routine_item \(R\.SystemCall (\d+)\)$", line)
        if not match:
            continue
        value = int(match.group(1))
        try:
            name = mapping[value]
        except KeyError as exc:
            raise ValueError(f"unmapped Windows runtime dependency id {value} in {path}") from exc
        decoded.append(name)
    return decoded


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime_file", nargs="?", type=Path,
                        default=ROOT / "out/compiler-whole/runtime-required")
    args = parser.parse_args()
    if not args.runtime_file.exists():
        parser.error(f"runtime dependency file not found: {args.runtime_file}")
    for name in decode_runtime_file(args.runtime_file):
        print(name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
