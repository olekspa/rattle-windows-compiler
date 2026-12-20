; Freestanding Win64 helpers for aggregate copies and zero-initialization
; emitted by MSVC. No user-mode CRT startup or system DLL shim required.
.code
memcpy PROC FRAME
    push rdi
    .pushreg rdi
    push rsi
    .pushreg rsi
    .endprolog
    mov rax, rcx
    mov rdi, rcx
    mov rsi, rdx
    mov rcx, r8
    cld
    rep movsb
    pop rsi
    pop rdi
    ret
memcpy ENDP

memset PROC FRAME
    push rdi
    .pushreg rdi
    .endprolog
    mov r9, rcx
    mov rdi, rcx
    mov eax, edx
    mov rcx, r8
    cld
    rep stosb
    mov rax, r9
    pop rdi
    ret
memset ENDP
END
