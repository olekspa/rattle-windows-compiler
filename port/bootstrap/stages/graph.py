"""Read the Rattle crate dependency graph from Bazel BUILD files."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import re


COMPILER = "compiler/cli/rattle"
CORE = "library/core"
_CRATE_RULES = {"rattle_library", "rattle_binary", "printed_crate"}
_SAFE_COMPONENT = re.compile(r"[A-Za-z0-9_.-]+\Z")


@dataclass(frozen=True)
class Crate:
    """A crate target and its resolved source and direct crate dependencies."""

    label: str
    name: str
    root: Path
    deps: tuple[str, ...]


@dataclass(frozen=True)
class _Definition:
    label: str
    name: str
    package: str
    deps: tuple[str, ...]
    build_file: Path
    generated: bool = False


def _canonical_label(label: str, package: str = "") -> str | None:
    """Return a Bazel label without ``//``, folding default target names."""
    if label.startswith("@"):
        return None
    if label.startswith("//"):
        body = label[2:]
        if "\\" in body or body.startswith("/"):
            raise ValueError(f"unsafe Bazel package label {label!r}")
        if ":" in body:
            package, target = body.rsplit(":", 1)
        else:
            package = body
            target = package.rsplit("/", 1)[-1]
    elif label.startswith(":"):
        target = label[1:]
    else:
        return None

    if not _valid_package(package):
        raise ValueError(f"unsafe Bazel package label {label!r}")
    if not _valid_target(target):
        raise ValueError(f"unsafe Bazel target label {label!r}")
    if package and target == package.rsplit("/", 1)[-1]:
        return package
    return f"{package}:{target}" if package else f":{target}"


def _valid_package(package: str) -> bool:
    if not package:
        return True
    if "\\" in package or package.startswith("/") or package.endswith("/"):
        return False
    return all(
        part not in ("", ".", "..") and _SAFE_COMPONENT.fullmatch(part)
        for part in package.split("/")
    )


def _valid_target(target: str) -> bool:
    return (
        target not in ("", ".", "..")
        and "/" not in target
        and "\\" not in target
        and ":" not in target
        and _SAFE_COMPONENT.fullmatch(target) is not None
    )


def _dependency_strings(node: ast.AST) -> list[str]:
    """Read statically written labels from a deps list or ``select`` value."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return [label for item in node.elts for label in _dependency_strings(item)]
    if isinstance(node, ast.Dict):
        # In select({...}), keys are platform conditions, not crate deps.
        return [label for item in node.values if item is not None for label in _dependency_strings(item)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _dependency_strings(node.left) + _dependency_strings(node.right)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "select"
        and node.args
        and not node.keywords
    ):
        return _dependency_strings(node.args[0])
    raise ValueError(ast.unparse(node))


def _package_definitions(repo: Path, package: str, errors: list[str]) -> dict[str, _Definition]:
    definitions: dict[str, _Definition] = {}
    build_file = repo / Path(*package.split("/")) / "BUILD.bazel" if package else repo / "BUILD.bazel"
    if not build_file.is_file():
        return definitions
    try:
        tree = ast.parse(build_file.read_text(encoding="utf-8"), filename=str(build_file))
    except (OSError, SyntaxError, UnicodeError) as exc:
        errors.append(f"cannot parse {build_file}: {exc}")
        return definitions

    for statement in tree.body:
        if not (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Call)
            and isinstance(statement.value.func, ast.Name)
            and statement.value.func.id in _CRATE_RULES
        ):
            continue

        call = statement.value
        name_node = next((kw.value for kw in call.keywords if kw.arg == "name"), None)
        if not isinstance(name_node, ast.Constant) or not isinstance(name_node.value, str):
            errors.append(f"{build_file}: {call.func.id} requires a literal name")
            continue
        name = name_node.value
        try:
            label = _canonical_label(f":{name}", package)
        except ValueError as exc:
            errors.append(f"{build_file}: {exc}")
            continue
        assert label is not None

        raw_deps: list[str] = []
        for keyword in call.keywords:
            if keyword.arg == "deps":
                try:
                    raw_deps.extend(_dependency_strings(keyword.value))
                except ValueError as exc:
                    errors.append(
                        f"unsupported deps expression for //{label} in {build_file}: {exc}"
                    )
        deps: list[str] = []
        if label != CORE:
            deps.append(CORE)
        for raw in raw_deps:
            try:
                dep = _canonical_label(raw, package)
            except ValueError as exc:
                errors.append(f"unsupported dependency {raw!r} for //{label} in {build_file}: {exc}")
                continue
            if dep is None:
                errors.append(
                    f"unsupported dependency {raw!r} for //{label} in {build_file}: "
                    "expected an internal //package:target or :target label"
                )
            elif dep not in deps:
                deps.append(dep)

        definition = _Definition(
            label,
            name,
            package,
            tuple(deps),
            build_file,
            generated=call.func.id == "printed_crate"
            or any(
                keyword.arg == "root"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value == "source"
                for keyword in call.keywords
            ),
        )
        previous = definitions.get(label)
        if previous is not None:
            errors.append(
                f"duplicate crate label {label!r} in {previous.build_file} and {build_file}"
            )
            continue
        definitions[label] = definition
    return definitions


def _root_for(
    repo: Path,
    generated: Path,
    definition: _Definition,
    errors: list[str],
) -> Path:
    package = Path(*definition.package.split("/")) if definition.package else Path()
    ordinary = [repo / package / "src" / "lib.rt", repo / package / "src" / "main.rt"]
    generated_root = generated / package / "src" / "lib.rt"
    if definition.generated:
        candidates = [generated_root]
    else:
        candidates = [*ordinary, generated_root]
    existing = [path for path in candidates if path.is_file()]

    if len(existing) > 1:
        paths = ", ".join(str(path) for path in existing)
        errors.append(f"ambiguous source roots for {definition.label}: {paths}")
    elif not existing:
        expected = ", ".join(str(path) for path in candidates)
        errors.append(f"missing source root for {definition.label}: expected one of {expected}")

    # Generated targets keep their generated path before their producer runs.
    # Ordinary targets default to the repository's lib root if none is present.
    fallback = candidates[0] if candidates else ordinary[0]
    # Hash sources under the logical package path even when lib.rt is a symlink.
    return (existing[0] if existing else fallback).absolute()


def inspect(repo: Path, generated: Path) -> tuple[dict[str, Crate], list[str]]:
    """Build the compiler crate closure, returning partial results and errors.

    ``generated`` stands in for the upstream repository's ``build`` directory.
    Missing dependency targets remain placeholder nodes so a dry run can show
    their expected generated root while reporting the missing BUILD metadata.
    """
    repo = Path(repo).resolve()
    generated = Path(generated).resolve()
    errors: list[str] = []
    package_cache: dict[str, dict[str, _Definition]] = {}
    crates: dict[str, Crate] = {}
    state: dict[str, int] = {}
    stack: list[str] = []
    collision_names: dict[str, str] = {}

    def package_for(label: str) -> str:
        return label.rsplit(":", 1)[0] if ":" in label else label

    def definition_for(label: str) -> _Definition | None:
        package = package_for(label)
        if package not in package_cache:
            package_cache[package] = _package_definitions(repo, package, errors)
        return package_cache[package].get(label)

    def placeholder(label: str) -> Crate:
        package = package_for(label)
        target = label.split(":", 1)[1] if ":" in label else package.rsplit("/", 1)[-1]
        package_path = Path(*package.split("/")) if package else Path()
        root = repo / package_path / "src" / "lib.rt"
        deps = () if label == CORE else (CORE,)
        return Crate(label=label, name=target, root=root.resolve(), deps=deps)

    def visit(label: str, parent: str | None = None) -> None:
        status = state.get(label, 0)
        if status == 2:
            return
        if status == 1:
            cycle_start = stack.index(label)
            cycle = stack[cycle_start:] + [label]
            errors.append("dependency cycle: " + " -> ".join(cycle))
            return

        definition = definition_for(label)
        if definition is None:
            if label not in crates:
                crates[label] = placeholder(label)
                package = package_for(label)
                build_file = repo / Path(*package.split("/")) / "BUILD.bazel" if package else repo / "BUILD.bazel"
                if build_file.is_file():
                    errors.append(
                        f"missing crate target //{label} referenced by {parent or COMPILER}; "
                        f"target is not declared in {build_file}"
                    )
                else:
                    errors.append(
                        f"missing BUILD.bazel for //{label}: expected {build_file}"
                    )
            state[label] = 2
            return

        state[label] = 1
        stack.append(label)
        root = _root_for(repo, generated, definition, errors)
        crate = Crate(definition.label, definition.name, root, definition.deps)
        crates[label] = crate

        folded_name = definition.name.casefold()
        previous = collision_names.get(folded_name)
        if previous is not None and previous != label:
            errors.append(
                f"crate output-name collision {definition.name!r}: {previous} and {label}"
            )
        else:
            collision_names[folded_name] = label

        for dependency in definition.deps:
            visit(dependency, label)
        stack.pop()
        state[label] = 2

    visit(COMPILER)

    # DFS adds each real crate before descending so placeholders can be shown
    # immediately; reorder the map to the same dependency-first postorder used
    # by the upstream shell driver.
    postorder: list[str] = []
    emitted: set[str] = set()

    def emit(label: str) -> None:
        if label in emitted or label not in crates:
            return
        emitted.add(label)
        for dependency in crates[label].deps:
            emit(dependency)
        postorder.append(label)

    emit(COMPILER)
    ordered = {label: crates[label] for label in postorder}
    return ordered, list(dict.fromkeys(errors))


def load(repo: Path, generated: Path) -> dict[str, Crate]:
    """Load a valid compiler graph or raise with every detected graph error."""
    crates, errors = inspect(repo, generated)
    if errors:
        raise ValueError("invalid crate graph:\n" + "\n".join(f"- {error}" for error in errors))
    return crates


def order(crates: dict[str, Crate], label: str) -> list[str]:
    """Return ``label`` and its dependencies in deterministic DFS postorder."""
    label = label.removeprefix("//")
    if label not in crates:
        raise ValueError(f"unknown crate label //{label}")

    ordered: list[str] = []
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(current: str) -> None:
        status = state.get(current, 0)
        if status == 2:
            return
        if status == 1:
            start = stack.index(current)
            raise ValueError("dependency cycle: " + " -> ".join(stack[start:] + [current]))
        crate = crates.get(current)
        if crate is None:
            raise ValueError(f"missing crate //{current} required by //{stack[-1] if stack else label}")

        state[current] = 1
        stack.append(current)
        for dependency in crate.deps:
            visit(dependency)
        stack.pop()
        state[current] = 2
        ordered.append(current)

    visit(label)
    return ordered
