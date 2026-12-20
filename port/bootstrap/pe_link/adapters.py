"""Windows x64 thunks for reachable AnTT foreign imports.

Rattle's baseline convention has six integer word registers and a separate
eight-register floating-point bank. Windows x64 assigns the first four
arguments by position, uses a 32-byte home area, and returns 16-byte structs
through a hidden first argument. This module translates the supported facade
signatures at that boundary and rejects unknown shapes.
"""

from dataclasses import dataclass
import re
from struct import pack


class AdapterError(ValueError):
    """The crossing has a Windows x64 ABI shape this emitter cannot adapt."""


@dataclass(frozen=True, slots=True)
class AdapterCode:
    code: bytes
    # Offset of the rel32 displacement after the emitted E8 opcode.
    call_offset: int


@dataclass(frozen=True, slots=True)
class _Parameter:
    name: str
    type: str
    kind: str
    width: int = 8
    signed: bool = False


@dataclass(frozen=True, slots=True)
class _Signature:
    parameters: tuple[_Parameter, ...]
    returned: _Parameter


_INTEGER = re.compile(r"([ui])(8|16|32|64|size|128)$")


def _split_top_level(text: str, separator: str) -> list[str]:
    parts = []
    start = 0
    angle = paren = bracket = 0
    for index, char in enumerate(text):
        if char == "<":
            angle += 1
        elif char == ">":
            angle -= 1
        elif char == "(":
            paren += 1
        elif char == ")":
            paren -= 1
        elif char == "[":
            bracket += 1
        elif char == "]":
            bracket -= 1
        elif char == separator and angle == paren == bracket == 0:
            part = text[start:index].strip()
            if part:
                parts.append(part)
            start = index + 1
        if min(angle, paren, bracket) < 0:
            raise AdapterError("unbalanced Rust signature")
    if angle or paren or bracket:
        raise AdapterError("unbalanced Rust signature")
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _matching_close(text: str, start: int) -> int:
    depth = 0
    angle = bracket = 0
    for index in range(start, len(text)):
        char = text[index]
        if char == "<":
            angle += 1
        elif char == ">":
            angle -= 1
        elif char == "[":
            bracket += 1
        elif char == "]":
            bracket -= 1
        elif char == "(" and angle == bracket == 0:
            depth += 1
        elif char == ")" and angle == bracket == 0:
            depth -= 1
            if depth == 0:
                return index
        if min(angle, bracket) < 0:
            break
    raise AdapterError("unterminated parameter list in Rust signature")


def _field_colon(text: str) -> int:
    angle = paren = bracket = 0
    for index, char in enumerate(text):
        if char == "<":
            angle += 1
        elif char == ">":
            angle -= 1
        elif char == "(":
            paren += 1
        elif char == ")":
            paren -= 1
        elif char == "[":
            bracket += 1
        elif char == "]":
            bracket -= 1
        elif (char == ":" and angle == paren == bracket == 0
              and (index == 0 or text[index - 1] != ":")
              and (index + 1 == len(text) or text[index + 1] != ":")):
            return index
    return -1


def _type(name: str, raw: str, *, result: bool = False) -> _Parameter:
    type_ = " ".join(raw.strip().split())
    if type_ == "()":
        return _Parameter(name, type_, "void")
    if type_ in ("f32", "f64"):
        return _Parameter(name, type_, "float", 4 if type_ == "f32" else 8)
    if type_.startswith(("*const ", "*mut ")) or type_.startswith("Box<"):
        return _Parameter(name, type_, "word")
    if type_.startswith("Slice<") and type_.endswith(">"):
        if result:
            return _Parameter(name, type_, "sret", 16)
        raise AdapterError(f"{name}: Slice must be represented by pointer and length parameters")
    if type_ == "bool":
        return _Parameter(name, type_, "word", 1)
    if type_ == "char":
        return _Parameter(name, type_, "word", 4)
    integer = _INTEGER.fullmatch(type_)
    if integer:
        sign, bits = integer.groups()
        if bits == "128":
            raise AdapterError(f"{name}: 128-bit integers are not supported by this adapter")
        width = 8 if bits == "size" else int(bits) // 8
        return _Parameter(name, type_, "word", width, sign == "i")
    raise AdapterError(f"{name}: unsupported Windows x64 ABI type {type_!r}")


def _signature(source: str) -> _Signature:
    if not isinstance(source, str):
        raise AdapterError("expected a generated Rust shim signature string")
    text = source.strip()
    opening = text.find("(")
    if opening < 0:
        raise AdapterError("missing parameter list in Rust shim signature")
    close = _matching_close(text, opening)
    tail = text[close + 1:].strip()
    if tail.startswith("->"):
        returned_text = tail[2:].strip()
    elif not tail:
        returned_text = "()"
    else:
        raise AdapterError(f"unsupported trailing signature text {tail!r}")

    parameters = []
    for index, field in enumerate(_split_top_level(text[opening + 1:close], ",")):
        colon = _field_colon(field)
        if colon < 0:
            raise AdapterError(f"parameter {index} is missing its generated name")
        name, raw_type = field[:colon].strip(), field[colon + 1:].strip()
        if not name:
            raise AdapterError(f"parameter {index} has an empty name")
        parameters.append(_type(name, raw_type))
    returned = _type("return", returned_text, result=True)
    return _Signature(tuple(parameters), returned)


def _check_crossing(name: str, header: bytes, slices, signature: _Signature):
    if not isinstance(header, (bytes, bytearray, memoryview)):
        raise AdapterError(f"{name}: crossing header must be raw bytes")
    if not isinstance(slices, (tuple, list)) or any(type(value) is not bool for value in slices):
        raise AdapterError(f"{name}: slice flags must be a tuple or list of booleans")
    if len(signature.parameters) != len(slices) + sum(slices):
        raise AdapterError(
            f"{name}: {len(slices)} crossing parameters and {sum(slices)} slices "
            f"do not match {len(signature.parameters)} generated shim parameters"
        )

    cursor = 0
    arguments = []
    for index, is_slice in enumerate(slices):
        pointer = signature.parameters[cursor]
        if pointer.name != f"a{index}":
            raise AdapterError(f"{name}: expected parameter a{index}, found {pointer.name}")
        if is_slice:
            if not pointer.type.startswith(("*const ", "*mut ")):
                raise AdapterError(f"{name}: slice a{index} does not start with a pointer")
            length = signature.parameters[cursor + 1]
            if length.name != f"a{index}_len" or length.type != "usize":
                raise AdapterError(f"{name}: expected a{index}_len: usize after the slice pointer")
            arguments.extend((pointer, length))
            cursor += 2
        else:
            if pointer.kind not in ("word", "float"):
                raise AdapterError(f"{name}: parameter a{index} is not a scalar or pointer")
            arguments.append(pointer)
            cursor += 1
    return tuple(arguments)


def _align(value: int, alignment: int) -> int:
    return (value + alignment - 1) & -alignment


def _disp(value: int) -> bytes:
    if not -(1 << 31) <= value < (1 << 31):
        raise AdapterError("adapter frame displacement exceeds signed 32-bit range")
    return pack("<i", value)


def _store_rsp(register: int, offset: int) -> bytes:
    """mov qword ptr [rsp+offset], register"""
    rex = 0x48 | ((register >> 3) << 2)
    return bytes((rex, 0x89, 0x84 | ((register & 7) << 3), 0x24)) + pack("<I", offset)


def _load_rsp(register: int, offset: int) -> bytes:
    """mov register, qword ptr [rsp+offset]"""
    rex = 0x48 | ((register >> 3) << 2)
    return bytes((rex, 0x8B, 0x84 | ((register & 7) << 3), 0x24)) + pack("<I", offset)


def _load_rbp(register: int, offset: int) -> bytes:
    """mov register, qword ptr [rbp+offset]"""
    rex = 0x48 | ((register >> 3) << 2)
    return bytes((rex, 0x8B, 0x85 | ((register & 7) << 3))) + _disp(offset)


def _mov_reg(dst: int, src: int) -> bytes:
    """mov dst, src for 64-bit general registers."""
    rex = 0x48 | ((src >> 3) << 2) | (dst >> 3)
    return bytes((rex, 0x89, 0xC0 | ((src & 7) << 3) | (dst & 7)))


def _movq_xmm_to_rax(index: int) -> bytes:
    return bytes((0x66, 0x48, 0x0F, 0x7E, 0xC0 | ((index & 7) << 3)))


def _movq_rax_to_xmm(index: int) -> bytes:
    return bytes((0x66, 0x48, 0x0F, 0x6E, 0xC0 | ((index & 7) << 3)))


def _movq_rsp_to_xmm(index: int, offset: int) -> bytes:
    # movq xmm, m64: F3 0F 7E /r with a SIB for RSP-relative addressing.
    return bytes((0xF3, 0x0F, 0x7E, 0x84 | ((index & 7) << 3), 0x24)) + pack("<I", offset)


def _extend_rax(parameter: _Parameter) -> bytes:
    if parameter.type == "bool":
        return bytes.fromhex("83 e0 01")  # and eax, 1
    if parameter.width == 1:
        return bytes.fromhex("48 0f be c0" if parameter.signed else "0f b6 c0")
    if parameter.width == 2:
        return bytes.fromhex("48 0f bf c0" if parameter.signed else "0f b7 c0")
    if parameter.width == 4:
        return bytes.fromhex("48 63 c0" if parameter.signed else "89 c0")
    return b""


@dataclass(frozen=True, slots=True)
class _Source:
    kind: str
    index: int


def _sources(arguments: tuple[_Parameter, ...]) -> tuple[_Source, ...]:
    word, floating, stack = 0, 0, 0
    slots = []
    for parameter in arguments:
        if parameter.kind == "float" and floating < 8:
            slots.append(_Source("xmm", floating))
            floating += 1
        else:
            if word < 6:
                slots.append(_Source("word", word))
            else:
                slots.append(_Source("stack", stack))
                stack += 1
            word += 1
    return tuple(slots)


def _read_source(code: bytearray, source: _Source, scratch: int) -> None:
    if source.kind == "word":
        code.extend(_load_rsp(0, scratch + 8 * source.index))
    elif source.kind == "xmm":
        code.extend(_load_rsp(0, scratch + 48 + 8 * source.index))
    else:
        # After push rbp; mov rbp,rsp, caller stack word zero is [rbp+16].
        code.extend(_load_rbp(0, 16 + 8 * source.index))


def build_adapter(name: str, shim: str, header: bytes, slices,
                  signature: str) -> AdapterCode:
    """Emit one Rattle-to-Windows-x64 adapter ending in a relocatable CALL.

    Header carries the raw crossing header for association with object
    metadata. Signature is the generated Rust shim signature. Each true slice
    flag requires generated aN pointer and aN_len: usize input parameters.
    Call offset addresses the displacement after the emitted E8 opcode.
    """
    if not isinstance(name, str) or not name:
        raise AdapterError("crossing name must be nonempty")
    if not isinstance(shim, str) or not shim:
        raise AdapterError(f"{name}: native shim name must be nonempty")
    parsed = _signature(signature)
    arguments = _check_crossing(name, header, slices, parsed)
    sources = _sources(arguments)
    sret = parsed.returned.kind == "sret"
    if parsed.returned.kind not in ("void", "word", "float", "sret"):
        raise AdapterError(f"{name}: unsupported return kind {parsed.returned.kind}")

    # Win64 reserves a four-word home area and one qword for every argument
    # beyond ordinal four. Keep register saves above the outgoing argument area.
    win_count = len(arguments) + int(sret)
    stack_count = max(0, win_count - 4)
    outgoing = 32 + 8 * stack_count
    scratch = _align(outgoing, 16)
    sret_buffer = _align(scratch + 48 + 64, 16)
    frame_size = _align(sret_buffer + (16 if sret else 0), 16)
    if frame_size > 4096:
        raise AdapterError(f"{name}: outgoing Win64 frame exceeds the 4 KiB adapter limit")

    code = bytearray(bytes.fromhex("55 48 89 e5 48 83 e4 f0"))  # establish rbp, then align rsp
    if frame_size <= 127:
        code.extend(bytes((0x48, 0x83, 0xEC, frame_size)))
    else:
        code.extend(bytes.fromhex("48 81 ec") + pack("<I", frame_size))

    # Save before moving values into the overlapping Win64 destinations.
    rattle_words = (7, 6, 2, 1, 8, 9)  # RDI, RSI, RDX, RCX, R8, R9
    for index, register in enumerate(rattle_words):
        code.extend(_store_rsp(register, scratch + 8 * index))
    for index in range(8):
        code.extend(_movq_xmm_to_rax(index))
        code.extend(_store_rsp(0, scratch + 48 + 8 * index))

    if sret:
        # Hidden aggregate-result pointer is Win64 ordinal zero.
        code.extend(bytes.fromhex("48 8d 8c 24") + pack("<I", sret_buffer))

    for parameter, source, argument_index in zip(arguments, sources, range(len(arguments))):
        ordinal = argument_index + int(sret)
        if source.kind != "xmm":
            _read_source(code, source, scratch)
            if parameter.kind != "float":
                code.extend(_extend_rax(parameter))

        if ordinal < 4:
            if parameter.kind == "float":
                if source.kind == "xmm":
                    code.extend(_movq_rsp_to_xmm(ordinal, scratch + 48 + 8 * source.index))
                else:
                    code.extend(_movq_rax_to_xmm(ordinal))
            else:
                destination = (1, 2, 8, 9)[ordinal]  # RCX, RDX, R8, R9
                code.extend(_mov_reg(destination, 0))
        else:
            stack_offset = 32 + 8 * (ordinal - 4)
            if parameter.kind == "float" and source.kind == "xmm":
                code.extend(_load_rsp(0, scratch + 48 + 8 * source.index))
            code.extend(_store_rsp(0, stack_offset))

    call_offset = len(code) + 1
    code.extend(b"\xE8\0\0\0\0")

    if sret:
        # Rattle returns a 16-byte value in RAX and RDX.
        code.extend(_load_rsp(0, sret_buffer))
        code.extend(_load_rsp(2, sret_buffer + 8))
    elif parsed.returned.kind == "word":
        code.extend(_extend_rax(parsed.returned))
    # Scalar floating results already occupy XMM0 in both conventions.

    code.extend(bytes.fromhex("48 89 ec 5d c3"))  # mov rsp,rbp; pop rbp; ret
    return AdapterCode(bytes(code), call_offset)
