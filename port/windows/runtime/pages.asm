; RattleMini page routines. Arguments arrive in RDI, RSI, RDX.
; Win64 calls require aligned shadow space even on a private Rattle stack.
EXTERN VirtualAlloc:PROC
EXTERN VirtualFree:PROC
.code
PUBLIC rt_map
rt_map LABEL NEAR
rt_map_pages PROC FRAME
    push rbp
    .pushreg rbp
    mov rbp, rsp
    .setframe rbp, 0
    .endprolog
    and rsp, -16
    sub rsp, 32
    mov rdx, rdi
    test rdx, rdx
    jnz allocate
    inc rdx
allocate:
    xor ecx, ecx
    mov r8d, 3000h
    mov r9d, 4
    call VirtualAlloc
    mov rsp, rbp
    pop rbp
    ret
rt_map_pages ENDP

PUBLIC rt_unmap
rt_unmap LABEL NEAR
rt_unmap_pages PROC FRAME
    push rbp
    .pushreg rbp
    mov rbp, rsp
    .setframe rbp, 0
    .endprolog
    test rsi, rsi
    jz unmap_done
    and rsp, -16
    sub rsp, 32
    mov rcx, rdi
    xor edx, edx
    mov r8d, 8000h
    call VirtualFree
unmap_done:
    mov rsp, rbp
    pop rbp
    ret
rt_unmap_pages ENDP

PUBLIC rt_remap
rt_remap LABEL NEAR
rt_remap_pages PROC FRAME
    push rbp
    .pushreg rbp
    push rbx
    .pushreg rbx
    push rdi
    .pushreg rdi
    push rsi
    .pushreg rsi
    mov rbp, rsp
    .setframe rbp, 0
    .endprolog
    xor eax, eax
    test rsi, rsi
    jz remap_done
    cmp rdx, rsi
    jb remap_done
    mov rcx, 07fffffffe000h
    cmp rdx, rcx
    ja remap_done
    mov rax, rdi
    lea rcx, [rsi+4095]
    and rcx, -4096
    cmp rdx, rcx
    jbe remap_done
    and rsp, -16
    sub rsp, 32
    mov rdi, rdx
    call rt_map_pages
    test rax, rax
    jz remap_done
    mov rbx, rax
    mov rcx, rsi
    mov rsi, [rbp+8]
    mov rdi, rax
    cld
    rep movsb
    mov rdi, [rbp+8]
    mov rsi, [rbp]
    call rt_unmap_pages
    mov rax, rbx
remap_done:
    mov rsp, rbp
    pop rsi
    pop rdi
    pop rbx
    pop rbp
    ret
rt_remap_pages ENDP
END
