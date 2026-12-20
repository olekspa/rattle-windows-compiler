; Rattle wait(word, expected, timed, nanoseconds) and wake(word, count).
EXTERN WaitOnAddress:PROC
EXTERN WakeByAddressSingle:PROC
EXTERN WakeByAddressAll:PROC
EXTERN SwitchToThread:PROC
.code
rt_wait PROC FRAME
    push rbp
    .pushreg rbp
    mov rbp, rsp
    .setframe rbp, 0
    .endprolog
    and rsp, -16
    sub rsp, 48
    mov [rsp+32], esi
    mov r9d, -1
    test dl, dl
    jz sleep_word
    test rcx, rcx
    jnz timed_wait
    call SwitchToThread
    jmp wait_done
timed_wait:
    ; Round up without overflowing and reserve INFINITE for untimed waits.
    lea rax, [rcx-1]
    xor edx, edx
    mov r8d, 1000000
    div r8
    inc rax
    mov r9d, 0fffffffeh
    cmp rax, r9
    cmovb r9, rax
sleep_word:
    mov rcx, rdi
    lea rdx, [rsp+32]
    mov r8d, 4
    call WaitOnAddress
wait_done:
    mov rsp, rbp
    pop rbp
    ret
rt_wait ENDP

rt_wake PROC FRAME
    push rbp
    .pushreg rbp
    mov rbp, rsp
    .setframe rbp, 0
    .endprolog
    and rsp, -16
    sub rsp, 48
    test esi, esi
    jz wake_done
    mov rcx, rdi
    cmp esi, 7fffffffh
    jb wake_count
    call WakeByAddressAll
    jmp wake_done
wake_count:
    mov [rsp+32], esi
wake_loop:
    mov rcx, rdi
    call WakeByAddressSingle
    dec DWORD PTR [rsp+32]
    jnz wake_loop
wake_done:
    mov rsp, rbp
    pop rbp
    ret
rt_wake ENDP
END
