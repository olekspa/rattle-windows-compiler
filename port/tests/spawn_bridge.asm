OPTION CASEMAP:NONE
EXTERN rt_spawn:PROC
EXTERN rt_spawn_dispatch:PROC
PUBLIC test_spawn
PUBLIC test_dispatch_preserves
PUBLIC spawn_test_entry
PUBLIC spawn_tls_slot
PUBLIC rt_none

.data
ALIGN 8
spawn_test_code QWORD OFFSET spawn_test_worker
spawn_test_entry LABEL BYTE

IFDEF RATTLE_SPAWN_TEST_TLS
ALIGN 16
PUBLIC rt_tlslo
rt_tlslo LABEL BYTE
spawn_tls_slot BYTE 0
DB 15 DUP (0)
PUBLIC rt_tlshi
rt_tlshi LABEL BYTE
ELSE
ALIGN 8
spawn_tls_slot BYTE 0
ENDIF

.const
rt_none BYTE 0

.code
test_spawn PROC FRAME
    push rdi
    .pushreg rdi
    push rsi
    .pushreg rsi
    sub rsp, 40
    .allocstack 40
    .endprolog
    mov rdi, rcx
    mov rsi, rdx
    mov rdx, r8
    call rt_spawn
    add rsp, 40
    pop rsi
    pop rdi
    ret
test_spawn ENDP

test_dispatch_preserves PROC FRAME
    push rsi
    .pushreg rsi
    push rdi
    .pushreg rdi
    push rbp
    .pushreg rbp
    push r14
    .pushreg r14
    push r15
    .pushreg r15
    sub rsp, 224
    .allocstack 224
    movdqa XMMWORD PTR [rsp+32], xmm6
    .savexmm128 xmm6, 32
    movdqa XMMWORD PTR [rsp+48], xmm7
    .savexmm128 xmm7, 48
    movdqa XMMWORD PTR [rsp+64], xmm8
    .savexmm128 xmm8, 64
    movdqa XMMWORD PTR [rsp+80], xmm9
    .savexmm128 xmm9, 80
    movdqa XMMWORD PTR [rsp+96], xmm10
    .savexmm128 xmm10, 96
    movdqa XMMWORD PTR [rsp+112], xmm11
    .savexmm128 xmm11, 112
    movdqa XMMWORD PTR [rsp+128], xmm12
    .savexmm128 xmm12, 128
    movdqa XMMWORD PTR [rsp+144], xmm13
    .savexmm128 xmm13, 144
    movdqa XMMWORD PTR [rsp+160], xmm14
    .savexmm128 xmm14, 160
    movdqa XMMWORD PTR [rsp+176], xmm15
    .savexmm128 xmm15, 176
    .endprolog
    ; The fixture worker destroys these Win64 nonvolatiles as permitted by Rattle.
    movdqa xmm6, XMMWORD PTR test_pattern
    movdqa xmm7, XMMWORD PTR test_pattern
    movdqa xmm8, XMMWORD PTR test_pattern
    movdqa xmm9, XMMWORD PTR test_pattern
    movdqa xmm10, XMMWORD PTR test_pattern
    movdqa xmm11, XMMWORD PTR test_pattern
    movdqa xmm12, XMMWORD PTR test_pattern
    movdqa xmm13, XMMWORD PTR test_pattern
    movdqa xmm14, XMMWORD PTR test_pattern
    movdqa xmm15, XMMWORD PTR test_pattern
    mov r10, rcx
    mov rdi, rdx
    ; The third Win64 argument is the TLS base in R8.
    ; Save inputs beyond the 32-byte home area and XMM save slots.
    mov QWORD PTR [rsp+192], r10
    mov QWORD PTR [rsp+200], rdi
    mov QWORD PTR [rsp+208], r8
    ; Use known distinct values in every nonvolatile GPR that the Rattle worker may clobber.
    mov rsi, 01234567h
    mov rdi, 02345678h
    mov rbp, 03456789h
    mov r14, 05555555h
    mov r15, 06666666h
    mov rcx, QWORD PTR [rsp+192]
    mov rdx, QWORD PTR [rsp+200]
    mov r8, QWORD PTR [rsp+208]
    call rt_spawn_dispatch
    xor eax, eax
    cmp rsi, 01234567h
    jne dispatch_restore
    cmp rdi, 02345678h
    jne dispatch_restore
    cmp rbp, 03456789h
    jne dispatch_restore
    cmp r14, 05555555h
    jne dispatch_restore
    cmp r15, 06666666h
    jne dispatch_restore
    movdqa xmm0, XMMWORD PTR test_pattern
    pcmpeqb xmm0, xmm6
    pmovmskb ecx, xmm0
    cmp ecx, 0ffffh
    jne dispatch_restore
    movdqa xmm0, XMMWORD PTR test_pattern
    pcmpeqb xmm0, xmm7
    pmovmskb ecx, xmm0
    cmp ecx, 0ffffh
    jne dispatch_restore
    movdqa xmm0, XMMWORD PTR test_pattern
    pcmpeqb xmm0, xmm8
    pmovmskb ecx, xmm0
    cmp ecx, 0ffffh
    jne dispatch_restore
    movdqa xmm0, XMMWORD PTR test_pattern
    pcmpeqb xmm0, xmm9
    pmovmskb ecx, xmm0
    cmp ecx, 0ffffh
    jne dispatch_restore
    movdqa xmm0, XMMWORD PTR test_pattern
    pcmpeqb xmm0, xmm10
    pmovmskb ecx, xmm0
    cmp ecx, 0ffffh
    jne dispatch_restore
    movdqa xmm0, XMMWORD PTR test_pattern
    pcmpeqb xmm0, xmm11
    pmovmskb ecx, xmm0
    cmp ecx, 0ffffh
    jne dispatch_restore
    movdqa xmm0, XMMWORD PTR test_pattern
    pcmpeqb xmm0, xmm12
    pmovmskb ecx, xmm0
    cmp ecx, 0ffffh
    jne dispatch_restore
    movdqa xmm0, XMMWORD PTR test_pattern
    pcmpeqb xmm0, xmm13
    pmovmskb ecx, xmm0
    cmp ecx, 0ffffh
    jne dispatch_restore
    movdqa xmm0, XMMWORD PTR test_pattern
    pcmpeqb xmm0, xmm14
    pmovmskb ecx, xmm0
    cmp ecx, 0ffffh
    jne dispatch_restore
    movdqa xmm0, XMMWORD PTR test_pattern
    pcmpeqb xmm0, xmm15
    pmovmskb ecx, xmm0
    cmp ecx, 0ffffh
    jne dispatch_restore
    mov eax, 1
dispatch_restore:
    movdqa xmm6, XMMWORD PTR [rsp+32]
    movdqa xmm7, XMMWORD PTR [rsp+48]
    movdqa xmm8, XMMWORD PTR [rsp+64]
    movdqa xmm9, XMMWORD PTR [rsp+80]
    movdqa xmm10, XMMWORD PTR [rsp+96]
    movdqa xmm11, XMMWORD PTR [rsp+112]
    movdqa xmm12, XMMWORD PTR [rsp+128]
    movdqa xmm13, XMMWORD PTR [rsp+144]
    movdqa xmm14, XMMWORD PTR [rsp+160]
    movdqa xmm15, XMMWORD PTR [rsp+176]
    add rsp, 224
    pop r15
    pop r14
    pop rbp
    pop rdi
    pop rsi
    ret
test_dispatch_preserves ENDP

spawn_test_worker PROC
    ; Rattle ABI: RDI points to { batch*, marker, use_tls }.
    mov r9, QWORD PTR [rdi]
    movzx r8d, BYTE PTR [rdi+8]
    movzx ecx, BYTE PTR [rdi+9]
    test ecx, ecx
    jz no_tls_check
    mov r10, OFFSET spawn_tls_slot
    add r10, r14
    mov QWORD PTR [rdi+16], r10
    cmp BYTE PTR [r10], 0
    je tls_initial_ok
    lock inc DWORD PTR [r9+8]
tls_initial_ok:
    mov BYTE PTR [r10], r8b
no_tls_check:
    mov rax, rsp
    and eax, 15
    cmp eax, 8
    je stack_alignment_ok
    lock inc DWORD PTR [r9+8]
stack_alignment_ok:
    cmp rsp, r15
    ja stack_limit_ok
    lock inc DWORD PTR [r9+8]
stack_limit_ok:
    sub rsp, 32768
    cmp rsp, r15
    jae stack_room_ok
    lock inc DWORD PTR [r9+8]
stack_room_ok:
    mov BYTE PTR [rsp+0], 0
    mov BYTE PTR [rsp+4096], 0
    mov BYTE PTR [rsp+8192], 0
    mov BYTE PTR [rsp+12288], 0
    mov BYTE PTR [rsp+16384], 0
    mov BYTE PTR [rsp+20480], 0
    mov BYTE PTR [rsp+24576], 0
    mov BYTE PTR [rsp+28672], 0
    add rsp, 32768
    lock inc DWORD PTR [r9+0]
worker_barrier:
    cmp DWORD PTR [r9+0], 2
    jae worker_check_tls
    pause
    jmp worker_barrier
worker_check_tls:
    movzx ecx, BYTE PTR [rdi+9]
    test ecx, ecx
    jz worker_done
    cmp BYTE PTR [r10], r8b
    je worker_done
    lock inc DWORD PTR [r9+8]
worker_done:
    lock inc DWORD PTR [r9+4]
    xor edi, edi
    xor esi, esi
    pxor xmm6, xmm6
    pxor xmm7, xmm7
    pxor xmm8, xmm8
    pxor xmm9, xmm9
    pxor xmm10, xmm10
    pxor xmm11, xmm11
    pxor xmm12, xmm12
    pxor xmm13, xmm13
    pxor xmm14, xmm14
    pxor xmm15, xmm15
    ret
spawn_test_worker ENDP

.const
ALIGN 16
test_pattern BYTE 16 DUP (0a5h)
END
