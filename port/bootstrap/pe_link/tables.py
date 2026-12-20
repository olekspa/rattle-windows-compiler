"""Upstream table runtime, encoded for the x64 Windows PE linker.

The procedures and built-in bytes are the generated table listing from
``port/out/table.txt``. That file is an upstream generated build output, so
its digest is pinned below and absence or drift is an explicit error. The tag
reader/writer are assembled from upstream ``abi/tables/src/stubs.rt``.

All entries use Rattle's private x64 ABI (RDI, RSI, RDX, RCX arguments; RAX
result), which is also the ABI used by baseline object code on Windows.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from functools import lru_cache
import hashlib
from pathlib import Path
import re
from struct import pack

from ..rt_object import (
    Contents,
    Declaration,
    Definition,
    Field,
    Relocation,
    Run,
    Runtime,
    Symbol,
    SymbolKind as K,
)


_PORT = Path(__file__).resolve().parents[2]
_UPSTREAM = _PORT / "upstream" / "rattle" / "compiler" / "backend" / "abi" / "tables"
_LISTING = _PORT / "out" / "table.txt"
_LISTING_SHA256 = "7e1d80a8f81df37a115e7073b3aaad33313637699d1f87d0a51c01389a0a69d8"
_STUBS_SHA256 = "0d6a05889f982295fd40744ab93d53c5f1fd9e42714d14754606722458e5a48e"
_FORMAT_SHA256 = "66f508a319abd4cdb9169d3c1d16e00d1f617ae7a4f06974648e3ae159ed8499"
_COUNT = 120
_BUILT_IN = 253
_READ_VARIANT = 254
_WRITE_TAG = 255

TABLE_INDICES = frozenset((*range(_COUNT), _BUILT_IN, _READ_VARIANT, _WRITE_TAG))

_HW_REG = {
    "Rax": 0, "Rcx": 1, "Rdx": 2, "Rbx": 3,
    "Rsp": 4, "Rbp": 5, "Rsi": 6, "Rdi": 7,
    "R8": 8, "R9": 9, "R10": 10, "R11": 11,
    "R12": 12, "R13": 13, "R14": 14, "R15": 15,
}

_CONDITION = {
    "Below": 0x2,
    "AboveOrEqual": 0x3,
    "Equal": 0x4,
    "NotEqual": 0x5,
    "BelowOrEqual": 0x6,
    "Above": 0x7,
}
# ext is the immediate group number; opcode is the reg-destination form.
_ALU = {
    "Add": (0, 0x03),
    "And": (4, 0x23),
    "Sub": (5, 0x2B),
    "Cmp": (7, 0x3B),
}
_WIDTH = {"Bits8": 8, "Bits16": 16, "Bits32": 32, "Bits64": 64}


class TableSourceError(ValueError):
    """The generated table listing is absent, stale or unsupported."""


def _verified_bytes(path: Path, expected: str, label: str) -> bytes:
    if not path.is_file():
        raise TableSourceError(
            f"missing {label}: {path}; generate the upstream table listing before linking"
        )
    raw = path.read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    if actual != expected:
        raise TableSourceError(
            f"unsupported {label} digest {actual}; expected {expected} for this table ABI"
        )
    return raw


def _array_at(source: str, declaration: str) -> str:
    try:
        marker = source.index(declaration)
        start = source.index("= &[", marker) + 3
    except ValueError as exc:
        raise TableSourceError(f"missing generated array {declaration}") from exc
    depth = 0
    for end in range(start, len(source)):
        char = source[end]
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return source[start:end + 1]
    raise TableSourceError(f"unterminated generated array {declaration}")


def _python_array(source: str, declaration: str) -> ast.List:
    block = _array_at(source, declaration).replace("&", "")
    block = re.sub(r"\s+as\s+\w+", "", block)
    block = re.sub(
        r"Address\s*\{\s*base:\s*(\w+)\s*,\s*offset:\s*(-?\d+)\s*\}",
        r"Address(\1, \2)",
        block,
    )
    try:
        result = ast.parse(block, mode="eval").body
    except SyntaxError as exc:
        raise TableSourceError(f"cannot parse generated table array {declaration}") from exc
    if not isinstance(result, ast.List):
        raise TableSourceError(f"generated array {declaration} is not a list")
    return result


def _call(node: ast.AST, expected: str | None = None) -> ast.Call:
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
        raise TableSourceError(f"expected generated call {expected or ''}: {ast.dump(node)}")
    if expected is not None and node.func.id != expected:
        raise TableSourceError(f"expected {expected}, found {node.func.id}")
    return node


def _name(node: ast.AST) -> str:
    if not isinstance(node, ast.Name):
        raise TableSourceError(f"expected generated name: {ast.dump(node)}")
    return node.id


def _int_expr(node: ast.AST, names: dict[str, int] | None = None) -> int:
    names = names or {}
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    if isinstance(node, ast.Name) and node.id in names:
        return names[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_int_expr(node.operand, names)
    if isinstance(node, ast.BinOp):
        left, right = _int_expr(node.left, names), _int_expr(node.right, names)
        if isinstance(node.op, ast.Add): return left + right
        if isinstance(node.op, ast.Sub): return left - right
        if isinstance(node.op, ast.Mult): return left * right
        if isinstance(node.op, ast.BitAnd): return left & right
        if isinstance(node.op, ast.BitOr): return left | right
        if isinstance(node.op, ast.BitXor): return left ^ right
        if isinstance(node.op, ast.LShift): return left << right
        if isinstance(node.op, ast.RShift): return left >> right
    raise TableSourceError(f"unsupported generated integer expression: {ast.dump(node)}")


def _parse_format_constants(source: str) -> dict[str, int]:
    raw: dict[str, str] = {}
    for match in re.finditer(r"pub const\s+(\w+)\s*:\s*[^=;]+?=\s*([^;]+);", source):
        raw[match.group(1)] = match.group(2).strip()
    values: dict[str, int] = {}
    pending = dict(raw)
    while pending:
        progressed = False
        for name, expression in tuple(pending.items()):
            try:
                node = ast.parse(expression, mode="eval").body
                values[name] = _int_expr(node, values)
            except (SyntaxError, TableSourceError):
                continue
            del pending[name]
            progressed = True
        if not progressed:
            break
    needed = {"HEAD", "TAG_SIZE", "FLAGS", "FIELD_COUNT", "NICHE_OFFSET",
              "FIRST_OFFSET", "ENUM", "EXPLICIT"}
    missing = needed - values.keys()
    if missing:
        raise TableSourceError(f"upstream table format constants unavailable: {sorted(missing)}")
    return values


def _parse_stub_addresses(source: str, formats: dict[str, int]) -> dict[str, tuple[str, int]]:
    addresses = {}
    pattern = re.compile(
        r"const\s+(\w+)\s*:\s*Address\s*=\s*Address\s*\{\s*"
        r"base:\s*(\w+)\s*,\s*offset:\s*([^,}]+),?\s*\};",
        re.S,
    )
    for match in pattern.finditer(source):
        name, base, expression = match.groups()
        try:
            offset = _int_expr(ast.parse(expression.strip(), mode="eval").body, formats)
        except (SyntaxError, TableSourceError) as exc:
            raise TableSourceError(f"cannot evaluate upstream table address {name}") from exc
        addresses[name] = (base, offset)
    expected = {
        "OWN_FLAGS", "OWN_TAG_SIZE", "TAG_OFFSET", "OWN_FIELD_COUNT", "FIRST_TAG",
        "LOWEST", "TAGGED_COUNT", "UNTAGGED", "TAG", "OWN_HEAD", "DISTANCE_BACK",
        "REPR_FLAGS", "POSITION", "ROW_LENGTH", "DISCRIMINANT",
    }
    if expected - addresses.keys():
        raise TableSourceError(f"upstream table stub addresses missing: {sorted(expected - addresses.keys())}")
    return addresses


def _stub_array(source: str, declaration: str) -> ast.List:
    # Source comments contain bracketed prose (for example ``[rsi]``); strip them
    # before scanning for the array terminator.
    source = re.sub(r"//[^\n]*", "", source)
    return _python_array(source, declaration)


def _runtime_table(index: int) -> Symbol:
    if index not in TABLE_INDICES:
        raise TableSourceError(f"upstream table routine references unsupported index {index}")
    return Symbol(K.RUNTIME, runtime=Runtime.TABLE, argument=index)


def _decl(index: int, name: str) -> Declaration:
    return Declaration(_runtime_table(index), name, b"", 0, 0)


def _relocation(offset: int, field: Field, target: Symbol,
                register: str | None = None) -> Relocation:
    return Relocation(offset, field, target, 0,
                      None if register is None else _HW_REG[register])


@dataclass
class _Encoder:
    max_type_depth: int
    names: dict[str, int] | None = None

    def __post_init__(self) -> None:
        self.code = bytearray()
        self.relocations: list[Relocation] = []
        self.labels: dict[int, int] = {}
        self.local_fixups: list[tuple[int, int, int]] = []

    def _int(self, node: ast.AST) -> int:
        return _int_expr(node, self.names or {})

    def _reg(self, name: str) -> int:
        try:
            return _HW_REG[name]
        except KeyError as exc:
            raise TableSourceError(f"unsupported upstream register {name}") from exc

    def _rex(self, *, w: bool = False, r: int = 0, x: int = 0, b: int = 0,
             force: bool = False) -> None:
        value = 0x40 | (int(w) << 3) | ((r >> 3) << 2) | ((x >> 3) << 1) | (b >> 3)
        if value != 0x40 or force:
            self.code.append(value)

    def _mem(self, reg_field: int, base: str, displacement: int) -> tuple[bytes, int]:
        base_code = self._reg(base)
        low = base_code & 7
        if displacement == 0 and low != 5:
            mod, disp = 0, b""
        elif -128 <= displacement <= 127:
            mod, disp = 1, pack("b", displacement)
        else:
            if not -(1 << 31) <= displacement < (1 << 31):
                raise TableSourceError(f"address displacement is out of range: {displacement}")
            mod, disp = 2, pack("<i", displacement)
        rm = 4 if low == 4 else low
        modrm = bytes([(mod << 6) | ((reg_field & 7) << 3) | rm])
        sib = bytes([0x24 | low]) if low == 4 else b""
        return modrm + sib + disp, base_code

    def _modrm(self, opcode: int | bytes, reg: int, source: tuple[str, object], *,
               w: bool = True, width: int = 64, lock: bool = False) -> None:
        mode, value = source
        if mode == "reg":
            rm = int(value)
            if lock: self.code.append(0xF0)
            if width == 16: self.code.append(0x66)
            self._rex(w=(width == 64 and w), r=reg, b=rm,
                      force=width == 8 and ((reg & 7) >= 4 or (rm & 7) >= 4))
            self.code.extend(opcode if isinstance(opcode, bytes) else (opcode,))
            self.code.append(0xC0 | ((reg & 7) << 3) | (rm & 7))
            return
        if mode != "mem":
            raise TableSourceError("internal encoder expected a register or memory operand")
        base, displacement = value
        mem, base_code = self._mem(reg, base, displacement)
        if lock: self.code.append(0xF0)
        if width == 16: self.code.append(0x66)
        self._rex(w=(width == 64 and w), r=reg, b=base_code,
                  force=width == 8 and ((reg & 7) >= 4 or (base_code & 7) >= 4))
        self.code.extend(opcode if isinstance(opcode, bytes) else (opcode,))
        self.code.extend(mem)

    def _movabs(self, reg_name: str, value: int) -> None:
        reg = self._reg(reg_name)
        self._rex(w=True, b=reg)
        self.code.append(0xB8 + (reg & 7))
        self.code.extend(pack("<Q", value & 0xFFFFFFFFFFFFFFFF))

    def _lea(self, reg_name: str, target: Symbol) -> None:
        reg = self._reg(reg_name)
        start = len(self.code)
        self._rex(w=True, r=reg)
        self.code.extend((0x8D, 0x05 | ((reg & 7) << 3)))
        self.code.extend(bytes(4))
        self.relocations.append(_relocation(start, Field.ADDRESS, target, reg_name))

    def _lea_mem(self, reg_name: str, address: tuple[str, int]) -> None:
        reg = self._reg(reg_name)
        base, displacement = address
        mem, base_code = self._mem(reg, base, displacement)
        self._rex(w=True, r=reg, b=base_code)
        self.code.append(0x8D)
        self.code.extend(mem)

    def _src(self, node: ast.AST, addresses: dict[str, tuple[str, int]]) -> tuple[str, object]:
        if isinstance(node, ast.Name) and node.id in _HW_REG:
            return "reg", self._reg(node.id)
        call = _call(node)
        if call.func.id not in ("Reg", "Imm", "Mem") or len(call.args) != 1:
            raise TableSourceError(f"unsupported upstream source {ast.dump(node)}")
        name = call.func.id
        if name == "Reg": return "reg", self._reg(_name(call.args[0]))
        if name == "Imm": return "imm", self._int(call.args[0])
        return "mem", self._address(call.args[0], addresses)

    def _address(self, node: ast.AST, addresses: dict[str, tuple[str, int]]) -> tuple[str, int]:
        if isinstance(node, ast.Name) and node.id in addresses:
            return addresses[node.id]
        call = _call(node, "Address")
        if len(call.args) != 2:
            raise TableSourceError("upstream Address must have base and offset")
        return _name(call.args[0]), self._int(call.args[1])

    def _alu(self, node: ast.Call, addresses: dict[str, tuple[str, int]]) -> None:
        if len(node.args) != 3:
            raise TableSourceError("upstream Alu needs operation, destination and source")
        op, dest_name = _name(node.args[0]), _name(node.args[1])
        try:
            immediate_extension, register_destination_opcode = _ALU[op]
        except KeyError as exc:
            raise TableSourceError(f"unsupported upstream ALU operation {op}") from exc
        dest = self._reg(dest_name)
        mode, source = self._src(node.args[2], addresses)
        if mode == "imm":
            value = int(source)
            if not -(1 << 31) <= value < (1 << 31):
                raise TableSourceError(f"upstream ALU immediate is out of signed 32-bit range: {value}")
            self._rex(w=True, b=dest)
            self.code.extend((0x81, 0xC0 | (immediate_extension << 3) | (dest & 7)))
            self.code.extend(pack("<i", value))
        else:
            self._modrm(register_destination_opcode, dest, (mode, source))

    def _mov(self, node: ast.Call, addresses: dict[str, tuple[str, int]]) -> None:
        if len(node.args) != 2:
            raise TableSourceError("upstream Mov needs destination and source")
        dest_name = _name(node.args[0])
        dest = self._reg(dest_name)
        mode, source = self._src(node.args[1], addresses)
        if mode == "imm": self._movabs(dest_name, int(source))
        else: self._modrm(0x8B, dest, (mode, source))

    def _load(self, node: ast.Call, addresses: dict[str, tuple[str, int]]) -> None:
        if len(node.args) != 3:
            raise TableSourceError("upstream Load needs destination, width and address")
        dest = self._reg(_name(node.args[0]))
        width = _WIDTH.get(_name(node.args[1]))
        if width is None: raise TableSourceError("unsupported upstream load width")
        address = self._address(node.args[2], addresses)
        if width in (64, 32):
            self._modrm(0x8B, dest, ("mem", address), width=width)
        else:
            opcode = bytes((0x0F, 0xB6 if width == 8 else 0xB7))
            self._modrm(opcode, dest, ("mem", address), width=64)

    def _store(self, node: ast.Call, addresses: dict[str, tuple[str, int]]) -> None:
        if len(node.args) != 3:
            raise TableSourceError("upstream Store needs width, address and source register")
        width = _WIDTH.get(_name(node.args[0]))
        if width is None: raise TableSourceError("unsupported upstream store width")
        address = self._address(node.args[1], addresses)
        source_reg = self._reg(_name(node.args[2]))
        opcode = 0x88 if width == 8 else 0x89
        self._modrm(opcode, source_reg, ("mem", address), width=width, w=width == 64)

    def _imul(self, node: ast.Call, addresses: dict[str, tuple[str, int]]) -> None:
        if len(node.args) != 2:
            raise TableSourceError("upstream Imul needs destination and source")
        dest = self._reg(_name(node.args[0]))
        mode, source = self._src(node.args[1], addresses)
        if mode == "imm":
            value = int(source)
            if not -(1 << 31) <= value < (1 << 31):
                raise TableSourceError(f"upstream multiply immediate is out of range: {value}")
            self._rex(w=True, r=dest, b=dest)
            self.code.append(0x69)
            self.code.append(0xC0 | ((dest & 7) << 3) | (dest & 7))
            self.code.extend(pack("<i", value))
        else:
            self._modrm(bytes((0x0F, 0xAF)), dest, (mode, source))

    def _emit_instruction(self, node: ast.AST, addresses: dict[str, tuple[str, int]]) -> None:
        if isinstance(node, ast.Name) and node.id == "Ret":
            self.code.append(0xC3)
            return
        call = _call(node)
        name = call.func.id
        if name == "Alu": self._alu(call, addresses)
        elif name == "Mov": self._mov(call, addresses)
        elif name == "MovAbs": self._movabs(_name(call.args[0]), self._int(call.args[1]))
        elif name == "Store": self._store(call, addresses)
        elif name == "Load": self._load(call, addresses)
        elif name == "Lea": self._lea_mem(_name(call.args[0]), self._address(call.args[1], addresses))
        elif name == "Imul": self._imul(call, addresses)
        elif name == "ShiftImm":
            if _name(call.args[0]) != "Shr": raise TableSourceError("unsupported upstream shift operation")
            reg = self._reg(_name(call.args[1]))
            bits = self._int(call.args[2])
            if not 0 <= bits <= 63: raise TableSourceError(f"unsupported upstream shift width {bits}")
            self._rex(w=True, b=reg)
            self.code.extend((0xC1, 0xE8 | (reg & 7), bits))
        elif name == "Locked":
            if len(call.args) != 4 or _name(call.args[0]) != "CompareSwap" or _name(call.args[1]) != "Bits64":
                raise TableSourceError("unsupported upstream locked operation")
            address = self._address(call.args[2], addresses)
            source_reg = self._reg(_name(call.args[3]))
            self._modrm(bytes((0x0F, 0xB1)), source_reg, ("mem", address), lock=True)
        elif name == "Div":
            reg = self._reg(_name(call.args[0]))
            self._rex(w=True, b=reg)
            self.code.extend((0xF7, 0xF0 | (reg & 7)))
        elif name == "Cmov":
            condition = _CONDITION.get(_name(call.args[0]))
            if condition is None: raise TableSourceError(f"unsupported upstream cmov condition {_name(call.args[0])}")
            dest = self._reg(_name(call.args[1]))
            mode, source = self._src(call.args[2], addresses)
            self._modrm(bytes((0x0F, 0x40 + condition)), dest, (mode, source))
        else:
            raise TableSourceError(f"unsupported upstream instruction {name}")

    def _branch(self, conditional: str | None, label: int) -> None:
        start = len(self.code)
        if conditional is None:
            self.code.append(0xE9)
            self.code.extend(bytes(4))
            origin = start + 5
        else:
            condition = _CONDITION.get(conditional)
            if condition is None: raise TableSourceError(f"unsupported upstream jump condition {conditional}")
            self.code.extend((0x0F, 0x80 + condition))
            self.code.extend(bytes(4))
            origin = start + 6
        self.local_fixups.append((start + (1 if conditional is None else 2), label, origin))

    def _external_call(self, index: int) -> None:
        if index not in TABLE_INDICES:
            raise TableSourceError(f"unsupported upstream procedure call {index}")
        offset = len(self.code) + 1
        self.code.append(0xE8)
        self.code.extend(bytes(4))
        self.relocations.append(_relocation(offset, Field.NEAR, _runtime_table(index)))

    def _external_jump(self, index: int) -> None:
        if index not in TABLE_INDICES:
            raise TableSourceError(f"unsupported upstream procedure jump {index}")
        offset = len(self.code) + 1
        self.code.append(0xE9)
        self.code.extend(bytes(4))
        self.relocations.append(_relocation(offset, Field.NEAR, _runtime_table(index)))

    def _line(self, node: ast.AST, addresses: dict[str, tuple[str, int]]) -> None:
        if isinstance(node, ast.Name) and node.id == "Fail":
            offset = len(self.code) + 1
            self.code.append(0xE9)
            self.code.extend(bytes(4))
            self.relocations.append(_relocation(offset, Field.NEAR,
                                                Symbol(K.RUNTIME, runtime=Runtime.OVERFLOW)))
            return
        call = _call(node)
        name = call.func.id
        if name == "Emit": self._emit_instruction(call.args[0], addresses)
        elif name == "Bind":
            label = self._int(call.args[0])
            if label in self.labels: raise TableSourceError(f"duplicate generated table label {label}")
            self.labels[label] = len(self.code)
        elif name == "Goto":
            relop = call.args[0]
            if isinstance(relop, ast.Call) and _name(relop.func) == "JumpIf":
                self._branch(_name(relop.args[0]), self._int(call.args[1]))
            elif _name(relop) == "Jump":
                self._branch(None, self._int(call.args[1]))
            else:
                raise TableSourceError(f"unsupported generated branch {ast.dump(relop)}")
        elif name == "Refer":
            relop, target_node = call.args
            if isinstance(relop, ast.Call) and _name(relop.func) == "LoadAddress":
                if _name(target_node) != "BUILT_IN":
                    raise TableSourceError(f"unsupported generated address target {_name(target_node)}")
                self._lea(_name(relop.args[0]), _runtime_table(_BUILT_IN))
            elif _name(relop) == "Call":
                self._external_call(_int_expr(target_node))
            elif _name(relop) == "Jump":
                self._external_jump(_int_expr(target_node, {"FIND_VARIANT": 4}))
            else:
                raise TableSourceError(f"unsupported generated reference {ast.dump(relop)}")
        elif name == "FindSettings":
            self._lea(_name(call.args[0]), Symbol(K.RUNTIME, runtime=Runtime.SETTINGS))
        elif name == "FindOverflow":
            self._lea(_name(call.args[0]), Symbol(K.RUNTIME, runtime=Runtime.OVERFLOW))
        elif name == "LoadLimit":
            if _name(call.args[1]) != "TypeDepth":
                raise TableSourceError(f"unsupported generated table limit {_name(call.args[1])}")
            self._movabs(_name(call.args[0]), self.max_type_depth)
        else:
            raise TableSourceError(f"unsupported generated table line {name}")

    def finish(self) -> tuple[bytes, tuple[Relocation, ...]]:
        for field_offset, label, origin in self.local_fixups:
            if label not in self.labels:
                raise TableSourceError(f"generated table branch targets missing label {label}")
            self.code[field_offset:field_offset + 4] = pack("<i", self.labels[label] - origin)
        return bytes(self.code), tuple(self.relocations)


def _definition(index: int, name: str, lines: ast.List, max_type_depth: int,
                addresses: dict[str, tuple[str, int]] | None = None) -> Definition:
    encoder = _Encoder(max_type_depth)
    for line in lines.elts:
        encoder._line(line, addresses or {})
    code, relocations = encoder.finish()
    if not code: raise TableSourceError(f"upstream table definition {name} is empty")
    return Definition(_decl(index, name), Contents.CODE, len(code), 1, code, 0, relocations)


def _listing_source() -> tuple[int, bytes, tuple[ast.List, ...]]:
    raw = _verified_bytes(_LISTING, _LISTING_SHA256, "upstream generated table listing")
    try:
        text = raw.decode("utf-8").strip()
    except UnicodeDecodeError as exc:
        raise TableSourceError("upstream generated table listing is not UTF-8") from exc
    if not text.startswith('"') or '"' not in text[1:]:
        raise TableSourceError("upstream generated table listing has an unexpected wrapper")
    text = text[1:text.rfind('"')]
    count_match = re.search(r"pub const COUNT:\s*u8\s*=\s*(\d+)\s*;", text)
    if count_match is None or int(count_match.group(1)) != _COUNT:
        raise TableSourceError("upstream generated table routine count changed")
    try:
        built_in = bytes(_int_expr(node) for node in _python_array(text, "pub const BUILT_IN_BYTES").elts)
    except (ValueError, OverflowError) as exc:
        raise TableSourceError("upstream built-in table bytes are malformed") from exc
    groups = tuple(_python_array(text, f"pub const GROUP_{number}:") for number in range(4))
    procedures = tuple(line for group in groups for line in group.elts)
    if len(procedures) != _COUNT:
        raise TableSourceError(f"upstream generated {len(procedures)} procedures, expected {_COUNT}")
    return _COUNT, built_in, procedures


@lru_cache(maxsize=1)
def _stub_sources() -> tuple[dict[str, tuple[str, int]], dict[str, int], ast.List, ast.List]:
    stub_path = _UPSTREAM / "src" / "stubs.rt"
    format_path = _UPSTREAM / "recipes" / "src" / "format.rt"
    stub_raw = _verified_bytes(stub_path, _STUBS_SHA256, "upstream table tag stubs")
    format_raw = _verified_bytes(format_path, _FORMAT_SHA256, "upstream table format")
    stubs = stub_raw.decode("utf-8")
    formats = _parse_format_constants(format_raw.decode("utf-8"))
    addresses = _parse_stub_addresses(stubs, formats)
    return addresses, formats, _stub_array(stubs, "pub const READ_VARIANT:"), _stub_array(stubs, "pub const WRITE_TAG:")


@lru_cache(maxsize=8)
def table_definitions(max_type_depth: int = 128) -> tuple[Definition, ...]:
    """Return upstream table procedures, built-ins and tag helpers.

    ``max_type_depth`` is compiled into the six ``LoadLimit`` sites, exactly as
    ``CompilationConfig`` does in the upstream table linker. References stay
    explicit ``Relocation`` records for the parent PE linker to resolve.
    """
    if isinstance(max_type_depth, bool) or not isinstance(max_type_depth, int):
        raise TypeError("max_type_depth must be an integer")
    if not 0 <= max_type_depth <= 0xFFFFFFFF:
        raise ValueError("max_type_depth must fit the upstream u32 configuration")

    count, built_in, procedures = _listing_source()
    addresses, formats, read_lines, write_lines = _stub_sources()
    result = [
        _definition(index, f"_table_{index}", lines, max_type_depth)
        for index, lines in enumerate(procedures)
    ]
    if not built_in: raise TableSourceError("upstream built-in table definition is empty")
    result.append(Definition(
        _decl(_BUILT_IN, "_table_built_in"), Contents.CONSTANT, len(built_in), 8,
        runs=(Run(built_in, 0, 0),),
    ))
    read_encoder = _Encoder(max_type_depth, formats)
    for line in read_lines.elts: read_encoder._line(line, addresses)
    read_code, read_relocations = read_encoder.finish()
    result.append(Definition(_decl(_READ_VARIANT, "_table_read_variant"), Contents.CODE,
                             len(read_code), 1, read_code, 0, read_relocations))
    write_encoder = _Encoder(max_type_depth, formats)
    for line in write_lines.elts: write_encoder._line(line, addresses)
    write_code, write_relocations = write_encoder.finish()
    result.append(Definition(_decl(_WRITE_TAG, "_table_write_tag"), Contents.CODE,
                             len(write_code), 1, write_code, 0, write_relocations))
    if len(result) != count + 3:
        raise TableSourceError("upstream table definitions did not match the declared count")
    return tuple(result)


__all__ = ["TABLE_INDICES", "TableSourceError", "table_definitions"]
