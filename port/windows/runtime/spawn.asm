; Win64 bridge for Rattle's private x64 ABI.
; rt_spawn(entry descriptor in RDI, argument in RSI, stack bytes in RDX) -> bool in RAX.
OPTION CASEMAP:NONE
EXTERN rt_spawn_create:PROC
EXTERN rt_tlslo:BYTE
PUBLIC rt_spawn
PUBLIC rt_spawn_dispatch

.code
rt_spawn PROC FRAME
    push rsi
    .pushreg rsi
    push rdi
    .pushreg rdi
    sub rsp, 40
    .allocstack 40
    .endprolog
    mov r8, rdx
    mov rdx, rsi
    mov rcx, rdi
    call rt_spawn_create
    add rsp, 40
    pop rdi
    pop rsi
    ret
rt_spawn ENDP

; Win64 ABI: RCX=Rattle descriptor, RDX=argument, R8=zeroed TLS base or null.
; The Rattle call stays on this OS-managed stack. Its call/return preserves the
; exact stack pointer; the bridge does not borrow a Rattle callee-saved register.
rt_spawn_dispatch PROC FRAME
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
    sub rsp, 160
    .allocstack 160
    movdqa XMMWORD PTR [rsp+0], xmm6
    .savexmm128 xmm6, 0
    movdqa XMMWORD PTR [rsp+16], xmm7
    .savexmm128 xmm7, 16
    movdqa XMMWORD PTR [rsp+32], xmm8
    .savexmm128 xmm8, 32
    movdqa XMMWORD PTR [rsp+48], xmm9
    .savexmm128 xmm9, 48
    movdqa XMMWORD PTR [rsp+64], xmm10
    .savexmm128 xmm10, 64
    movdqa XMMWORD PTR [rsp+80], xmm11
    .savexmm128 xmm11, 80
    movdqa XMMWORD PTR [rsp+96], xmm12
    .savexmm128 xmm12, 96
    movdqa XMMWORD PTR [rsp+112], xmm13
    .savexmm128 xmm13, 112
    movdqa XMMWORD PTR [rsp+128], xmm14
    .savexmm128 xmm14, 128
    movdqa XMMWORD PTR [rsp+144], xmm15
    .savexmm128 xmm15, 144
    .endprolog

    mov r10, rcx
    mov rdi, rdx
    test r8, r8
    jz no_tls
    mov r14, r8
    mov rax, OFFSET rt_tlslo
    sub r14, rax
    jmp tls_ready
no_tls:
    xor r14d, r14d
tls_ready:
    mov r15, gs:[10h]             ; NT_TIB.StackLimit
    add r15, 10000h               ; keep Windows callback/runtime reserve
    xor ebp, ebp                  ; terminate Rattle's frame/backtrace chain
    mov rax, QWORD PTR [r10-8]    ; Rattle descriptor's code address
    call rax

    movdqa xmm6, XMMWORD PTR [rsp+0]
    movdqa xmm7, XMMWORD PTR [rsp+16]
    movdqa xmm8, XMMWORD PTR [rsp+32]
    movdqa xmm9, XMMWORD PTR [rsp+48]
    movdqa xmm10, XMMWORD PTR [rsp+64]
    movdqa xmm11, XMMWORD PTR [rsp+80]
    movdqa xmm12, XMMWORD PTR [rsp+96]
    movdqa xmm13, XMMWORD PTR [rsp+112]
    movdqa xmm14, XMMWORD PTR [rsp+128]
    movdqa xmm15, XMMWORD PTR [rsp+144]
    add rsp, 160
    pop r15
    pop r14
    pop rbp
    pop rdi
    pop rsi
    ret
rt_spawn_dispatch ENDP
END
