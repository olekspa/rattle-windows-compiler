"""Windows startup and the private x64 ABI subset used by baseline code."""

from struct import pack

from ..rt_object import Runtime, Symbol, SymbolKind as K
from ..rt_object.model import child_id

INPUT_BOUNDS = Symbol(K.STATIC, 2001)
SETTINGS = Symbol(K.RUNTIME, runtime=Runtime.SETTINGS)
TABLE_START = Symbol(K.RUNTIME, runtime=Runtime.TABLE, argument=0)
TABLE_BYTES = 256 << 20  # limits/src/lib.rt::DEFAULT_TABLE_SPACE_BYTES
THREAD_STACK = 8 << 20
PAGES = {Runtime.MAP_PAGES: "rt_map", Runtime.UNMAP_PAGES: "rt_unmap",
         Runtime.REMAP_PAGES: "rt_remap"}

# bridges.py uses these positions for syscalls.obj. ItemId::root includes
# the trailing ff. The special report(text, size) writes to stderr.
CALL_NAMES = ("exit_group", "read", "write", "open", "openat", "close", "lseek",
              "pread64", "pwrite64", "renameat2", "unlinkat", "clock_gettime",
              "gettimeofday", "getrandom", "report", "statx", "newfstatat", "fstat",
              "getdents64")
SYSTEM_CALLS = {child_id(0xCBF29CE484222325, name.encode()): f"rtx{i:03d}"
                for i, name in enumerate(CALL_NAMES)}


EXTRA_CALLS = {child_id(0xCBF29CE484222325, name.encode()): 'bridge_'+name
               for name in ('readv','lstat','mkdir','sched_getaffinity','nanosleep')}

def native_service(symbol):
    return (symbol == INPUT_BOUNDS or symbol.runtime in PAGES
            or symbol.runtime in (Runtime.SPAWN, Runtime.WAIT, Runtime.WAKE)
            or symbol.runtime == Runtime.SYSTEM_CALL
            and (symbol.argument in SYSTEM_CALLS or symbol.argument in EXTRA_CALLS))


def _divide(wide):
    """baseline/src/number/remainder.rt::divide, using scalar SSE2."""
    sign = 1 << (63 if wide else 31)
    infinity = 0x7ff0000000000000 if wide else 0x7f800000
    nan = 0x7ff8000000000000 if wide else 0x7fc00000
    half = 0x3fe0000000000000 if wide else 0x3f000000
    prefix = "f2" if wide else "f3"
    code = bytearray()
    labels, jumps = {}, []

    def emit(text):
        code.extend(bytes.fromhex(text))

    def jump(op, label):
        emit(op)
        jumps.append((len(code), label))
        code.append(0)

    # Keep dividend sign in r8. Integer ordering works on absolute values.
    emit("4989f8 48ba")
    code.extend(pack("<Q", sign))
    emit("4921d0 48ffca 4821d7 4821d6 48b8")
    code.extend(pack("<Q", nan))
    emit("48ba")
    code.extend(pack("<Q", infinity))
    emit("4839d7")
    jump("73", "return")  # nonfinite dividend
    emit("4839d6")
    jump("77", "return")  # NaN divisor
    emit("4885f6")
    jump("74", "return")  # signed zero divisor
    emit("4889f8 4889f1 48ba")
    code.extend(pack("<Q", half))
    # rcx is the last multiple <= dividend, or the original divisor.
    labels["double"] = len(code)
    emit(f"66480f6ec1 {prefix}0f58c0 66480f7ec7 4839c7")
    jump("77", "subtract")
    emit("4889f9")
    jump("eb", "double")
    labels["subtract"] = len(code)
    emit("4839c8")
    jump("72", "halve")
    emit(f"66480f6ec0 66480f6ec9 {prefix}0f5cc1 66480f7ec0")
    labels["halve"] = len(code)
    emit("4839f1")
    jump("74", "return")
    emit(f"66480f6ec1 66480f6eca {prefix}0f59c1 66480f7ec1")
    jump("eb", "subtract")
    labels["return"] = len(code)
    emit("4c09c0 c3")
    for pos, label in jumps:
        code[pos:pos+1] = pack("<b", labels[label] - pos - 1)
    return bytes(code)


def _remainder():
    # RDI, RSI hold raw float bits. RDX == 0 selects binary32.
    wide = _divide(True)
    return bytes.fromhex("4885d2 0f84") + pack("<i", len(wide)) + wide + _divide(False)


# runtime/src/lib.rt and codegen/baseline/src/memory/routines.rt. These
# routines may clobber rax, rcx, rdx, rdi, rsi. Never return with DF set.
ROUTINES = {
    Runtime.OVERFLOW: bytes.fromhex("cc 0f0b"),
    Runtime.REMAINDER: _remainder(),  # also clobbers r8, xmm0, xmm1
    Runtime.PANIC: bytes.fromhex("0f0b"),
    # memmove(rdi, rsi, rdx). Copy backwards if unsigned dst-src < count.
    Runtime.COPY: bytes.fromhex(
        "4889d1 4889f8 4829f0 4839d0 730f "
        "488d7c17ff 488d7416ff fd f3a4 fc c3 "
        "fc f3a4 c3"
    ),
    Runtime.FILL: bytes.fromhex("4889d1 4889f0 fc f3aa c3"),
    # cmpsb compares [rsi] to [rdi]. Return sign([rdi] - [rsi]).
    # xor sets ZF for a zero count. setb - seta yields +1, 0 or -1.
    Runtime.COMPARE: bytes.fromhex(
        "4889d1 31c0 31d2 fc f3a6 0f92c0 0f97c2 4829d0 c3"
    ),
}


def startup(program, rva=0, rvas=None, imports=None):
    """Emit once for size and again when section and bridge RVAs are final."""
    code = bytearray()

    def relative(op, target):
        code.extend(bytes.fromhex(op))
        if rvas is None:
            code.extend(bytes(4))
        else:
            dest = imports[target] if isinstance(target, str) else rvas[target]
            code.extend(pack("<i", dest - (rva + len(code) + 4)))

    code.extend(bytes.fromhex("4883ec28"))  # align and reserve Win64 home space
    if INPUT_BOUNDS in program.runtime:
        relative("488d0d", INPUT_BOUNDS)
        relative("e8", "rt_prepare_inputs")
        code.extend(bytes.fromhex("85c0 750c b95a040000"))  # failed: ExitProcess(1114)
        relative("ff15", "__imp_ExitProcess")
        code.append(0xcc)
    # Fully committed stack, NT_TIB.StackLimit + reserve, frame sentinel, TLS.
    code.extend(bytes.fromhex("654c8b3c2510000000 4981c700000100 31ed 4531f6"))
    if SETTINGS in program.runtime:
        # runtime/src/{thread,slots}.rt: arena follows 112 bytes and two slots.
        relative("488d3d", SETTINGS)
        code.extend(bytes.fromhex("488d8780000000 488907 48c74708"))
        code.extend(pack("<I", TABLE_BYTES))
        code.extend(bytes.fromhex("48c74710") + pack("<I", THREAD_STACK))
    for item in program.starts:
        relative("488d35", Symbol(K.SHORTCUT, item))
        relative("488d3d", Symbol(K.RECIPE, item))
        relative("e8", TABLE_START)
    for item, offset, slot in program.holes:
        relative("488d35", Symbol(K.SHORTCUT, item))
        code.extend(bytes.fromhex("488b8e") + pack("<I", slot))
        relative("488d3d", Symbol(K.STATIC, item))
        code.extend(bytes.fromhex("48898f") + pack("<I", offset))
    code.extend(bytes.fromhex("4531d2"))
    relative("e8", program.main)
    code.extend(bytes.fromhex("0fb6c8"))
    relative("ff15", "__imp_ExitProcess")
    code.append(0xcc)
    return code
