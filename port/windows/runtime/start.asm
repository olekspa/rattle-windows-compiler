; PE entry for a freestanding stage-zero program. rt_main uses the private
; RattleMini ABI and returns a u8 in AL. No foreign frame is resumed.
EXTERN rt_main:PROC
EXTERN ExitProcess:PROC
EXTERN rt_input:BYTE
EXTERN rt_pages:DWORD
EXTERN rt_prepare_pages:PROC
EXTERN rt_prepare_inputs:PROC
PUBLIC rt_none
.const
rt_none BYTE 0
.code
rt_start PROC FRAME
    sub rsp, 40
    .allocstack 40
    .endprolog
    lea rcx, rt_main
    lea rdx, rt_pages
    call rt_prepare_pages
    test eax, eax
    jz failed
    lea rcx, rt_input
    lea rax, rt_none
    cmp rcx, rax
    je ready
    call rt_prepare_inputs
    test eax, eax
    jnz ready
failed:
    mov ecx, 1114
    call ExitProcess
ready:
    mov r15, gs:[10h]          ; NT_TIB.StackLimit, fully committed by /STACK
    add r15, 65536
    xor r14d, r14d             ; main thread uses the image TLS pages directly
    xor r10d, r10d
    lea r11, [rsp+32]
    call rt_main
    movzx ecx, al
    call ExitProcess
    int 3
rt_start ENDP
END
