import ctypes
import os
from struct import pack, pack_into
from unittest import TestCase, skipUnless

from .adapters import (
    AdapterError,
    _load_rbp,
    _load_rsp,
    _mov_reg,
    _store_rsp,
    build_adapter,
)


def word_signature(count, returned="usize"):
    arguments = ", ".join(f"a{i}: usize" for i in range(count))
    return f"({arguments}) -> {returned}"


def _rip_store(code, instruction, allocation_offset, target_offset):
    start = len(code)
    code.extend(instruction)
    code.extend(pack("<i", target_offset - (allocation_offset + start + len(instruction) + 4)))


class AdapterTests(TestCase):
    def check_stack_word(self, adapter, incoming_index, outgoing_index):
        incoming_offset = 16 + 8 * (incoming_index - 6)
        outgoing_offset = 32 + 8 * (outgoing_index - 4)
        sequence = _load_rbp(0, incoming_offset) + _store_rsp(0, outgoing_offset)
        self.assertIn(sequence, adapter.code)

    def test_seven_word_arguments_use_baseline_stack_and_win64_slots(self):
        adapter = build_adapter(
            "antt::seven_words",
            "rattle_shim_seven_words",
            b"header",
            (False,) * 7,
            word_signature(7),
        )

        # Rattle word seven is caller rsp+0, seen after push rbp at rbp+16.
        # Win64 word seven is at outgoing rsp+48 after its 32-byte home area.
        self.check_stack_word(adapter, 6, 6)
        self.assertEqual(adapter.code[adapter.call_offset - 1], 0xE8)
        self.assertEqual(adapter.code[adapter.call_offset:adapter.call_offset + 4], bytes(4))

    def test_eleven_word_arguments_keep_stack_order(self):
        adapter = build_adapter(
            "antt::eleven_words",
            "rattle_shim_eleven_words",
            b"header",
            (False,) * 11,
            word_signature(11),
        )

        for index in range(6, 11):
            self.check_stack_word(adapter, index, index)
        self.assertEqual(adapter.code[adapter.call_offset - 1], 0xE8)

    def test_slice_inputs_expand_pointer_and_length_and_slice_result_uses_sret(self):
        adapter = build_adapter(
            "antt::slice_round_trip",
            "rattle_shim_slice_round_trip",
            b"header",
            (True,),
            "(a0: *mut u8, a0_len: usize) -> Slice<u8>",
        )

        # The hidden result pointer occupies RCX, shifting the data to RDX/R8.
        self.assertIn(bytes.fromhex("48 8d 8c 24"), adapter.code)
        self.assertIn(_mov_reg(2, 0), adapter.code)
        self.assertIn(_mov_reg(8, 0), adapter.code)
        self.assertEqual(adapter.code[adapter.call_offset - 1], 0xE8)
        result_buffer = 144
        result_loads = _load_rsp(0, result_buffer) + _load_rsp(2, result_buffer + 8)
        self.assertIn(result_loads, adapter.code[adapter.call_offset + 4:])

    def test_generated_facade_signature_and_slice_metadata_must_agree(self):
        with self.assertRaisesRegex(AdapterError, "generated shim parameters"):
            build_adapter(
                "antt::broken_slice",
                "rattle_shim_broken_slice",
                b"header",
                (True,),
                "(a0: *mut u8) -> ()",
            )

    def test_unknown_aggregate_argument_is_rejected(self):
        with self.assertRaisesRegex(AdapterError, "Slice must be represented"):
            build_adapter(
                "antt::bad_input",
                "rattle_shim_bad_input",
                b"header",
                (False,),
                "(a0: Slice<u8>) -> ()",
            )

    @skipUnless(os.name == "nt" and ctypes.sizeof(ctypes.c_void_p) == 8,
                "executes emitted x64 Windows machine code")
    def test_emitted_eleven_word_adapter_executes_with_misaligned_private_caller(self):
        count = 11
        values = tuple(0x101 + 0x11 * index for index in range(count))
        adapter = build_adapter(
            "antt::eleven_words",
            "test_target",
            b"header",
            (False,) * count,
            word_signature(count),
        )

        adapter_offset = 256
        shim_offset = (adapter_offset + len(adapter.code) + 15) & -16
        shim_size = 7 * min(count, 4) + 12 * max(count - 4, 0) + 6
        data_offset = (shim_offset + shim_size + 15) & -16

        target = bytearray()
        stores = (b"\x48\x89\x0d", b"\x48\x89\x15", b"\x4c\x89\x05", b"\x4c\x89\x0d")
        for index in range(count):
            slot = data_offset + 8 * index
            if index < 4:
                _rip_store(target, stores[index], shim_offset, slot)
            else:
                stack_offset = 40 + 8 * (index - 4)
                target.extend(bytes.fromhex("48 8b 44 24") + bytes((stack_offset,)))
                _rip_store(target, b"\x48\x89\x05", shim_offset, slot)
        target.extend(bytes.fromhex("b8 01 00 00 00 c3"))
        self.assertEqual(len(target), shim_size)

        # This harness enters as a Windows function, preserves its nonvolatile
        # registers, then calls the Rattle thunk with rsp == 8 mod 16. The
        # adapter must re-align before its Windows x64 call.
        caller = bytearray(bytes.fromhex("57 56"))
        stack_bytes = 48
        caller.extend(bytes((0x48, 0x83, 0xEC, stack_bytes)))
        load_registers = (
            b"\x48\xbf", b"\x48\xbe", b"\x48\xba",
            b"\x48\xb9", b"\x49\xb8", b"\x49\xb9",
        )
        for opcode, value in zip(load_registers, values[:6]):
            caller.extend(opcode + pack("<Q", value))
        for index, value in enumerate(values[6:]):
            caller.extend(bytes.fromhex("48 c7 44 24") + bytes((8 * index,))
                          + pack("<I", value))
        call_at = len(caller)
        caller.extend(b"\xe8\0\0\0\0")
        pack_into("<i", caller, call_at + 1, adapter_offset - (call_at + 5))
        caller.extend(bytes((0x48, 0x83, 0xC4, stack_bytes)))
        caller.extend(bytes.fromhex("5e 5f c3"))

        adapter_code = bytearray(adapter.code)
        pack_into(
            "<i",
            adapter_code,
            adapter.call_offset,
            shim_offset - (adapter_offset + adapter.call_offset + 4),
        )
        image = bytearray(data_offset + 8 * count)
        image[:len(caller)] = caller
        image[adapter_offset:adapter_offset + len(adapter_code)] = adapter_code
        image[shim_offset:shim_offset + len(target)] = target

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        allocate = kernel.VirtualAlloc
        allocate.argtypes = (ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong, ctypes.c_ulong)
        allocate.restype = ctypes.c_void_p
        release = kernel.VirtualFree
        release.argtypes = (ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong)
        release.restype = ctypes.c_int

        base = allocate(None, len(image), 0x3000, 0x40)  # reserve+commit, execute/read/write
        self.assertTrue(base, f"VirtualAlloc failed with {ctypes.get_last_error()}")
        base_value = ctypes.cast(base, ctypes.c_void_p).value
        try:
            ctypes.memmove(base_value, bytes(image), len(image))
            entry = ctypes.CFUNCTYPE(ctypes.c_uint64)(base_value)
            self.assertEqual(entry(), 1)
            received = ctypes.cast(
                base_value + data_offset,
                ctypes.POINTER(ctypes.c_uint64),
            )
            self.assertEqual(tuple(received[index] for index in range(count)), values)
        finally:
            self.assertTrue(release(base, 0, 0x8000))  # MEM_RELEASE

    @skipUnless(os.name == "nt" and ctypes.sizeof(ctypes.c_void_p) == 8,
                "executes emitted x64 Windows machine code")
    def test_emitted_slice_sret_returns_rattle_pair_in_rax_rdx(self):
        first = 0x1122334455667788
        second = 0x99AABBCCDDEEFF00
        input_word = 0x123456789ABCDEF0
        adapter = build_adapter(
            "antt::name_at",
            "test_slice_sret_target",
            b"header",
            (False,),
            "(a0: *const Box<::antt_facade::Names>) -> Slice<u8>",
        )

        adapter_offset = 256
        shim_offset = (adapter_offset + len(adapter.code) + 15) & -16
        target = bytearray(b"\x48\xb8" + pack("<Q", first))
        target.extend(bytes.fromhex("48 89 01"))  # [rcx] = first
        target.extend(b"\x48\xb8" + pack("<Q", second))
        target.extend(bytes.fromhex("48 89 41 08"))  # [rcx+8] = second
        result_offset = (shim_offset + len(target) + 15) & -16
        _rip_store(target, b"\x48\x89\x15", shim_offset, result_offset + 16)
        target.extend(bytes.fromhex("48 89 c8 c3"))  # rax = sret pointer; ret

        caller = bytearray(bytes.fromhex("57 56 48 83 ec 10"))
        caller.extend(b"\x48\xbf" + pack("<Q", input_word))
        call_at = len(caller)
        caller.extend(b"\xe8\0\0\0\0")
        pack_into("<i", caller, call_at + 1, adapter_offset - (call_at + 5))
        _rip_store(caller, b"\x48\x89\x05", 0, result_offset)
        _rip_store(caller, b"\x48\x89\x15", 0, result_offset + 8)
        caller.extend(bytes.fromhex("b8 01 00 00 00 48 83 c4 10 5e 5f c3"))

        adapter_code = bytearray(adapter.code)
        pack_into(
            "<i",
            adapter_code,
            adapter.call_offset,
            shim_offset - (adapter_offset + adapter.call_offset + 4),
        )
        image = bytearray(result_offset + 24)
        image[:len(caller)] = caller
        image[adapter_offset:adapter_offset + len(adapter_code)] = adapter_code
        image[shim_offset:shim_offset + len(target)] = target

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        allocate = kernel.VirtualAlloc
        allocate.argtypes = (ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong, ctypes.c_ulong)
        allocate.restype = ctypes.c_void_p
        release = kernel.VirtualFree
        release.argtypes = (ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong)
        release.restype = ctypes.c_int
        base = allocate(None, len(image), 0x3000, 0x40)
        self.assertTrue(base, f"VirtualAlloc failed with {ctypes.get_last_error()}")
        base_value = ctypes.cast(base, ctypes.c_void_p).value
        try:
            ctypes.memmove(base_value, bytes(image), len(image))
            entry = ctypes.CFUNCTYPE(ctypes.c_uint64)(base_value)
            self.assertEqual(entry(), 1)
            received = ctypes.cast(
                base_value + result_offset,
                ctypes.POINTER(ctypes.c_uint64),
            )
            self.assertEqual(tuple(received[index] for index in range(3)),
                             (first, second, input_word))
        finally:
            self.assertTrue(release(base, 0, 0x8000))
