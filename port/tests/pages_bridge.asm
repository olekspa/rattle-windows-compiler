EXTERN rt_map_pages:PROC
EXTERN rt_unmap_pages:PROC
EXTERN rt_remap_pages:PROC
EXTERN rt_wait:PROC
EXTERN rt_wake:PROC
.code
bridge MACRO labelname,target
labelname PROC FRAME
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
    mov rcx, r9
    call target
    add rsp, 40
    pop rsi
    pop rdi
    ret
labelname ENDP
ENDM
bridge test_wait, rt_wait
bridge test_wake, rt_wake
bridge test_map, rt_map_pages
bridge test_unmap, rt_unmap_pages
bridge test_remap, rt_remap_pages
END
