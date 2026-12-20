.code
EXTERN rt_readv:PROC
bridge_readv PROC FRAME
push rbp
.pushreg rbp
mov rbp,rsp
.setframe rbp,0
.endprolog
and rsp,-16
sub rsp,32
mov r8,rdx
mov rdx,rsi
mov rcx,rdi
call rt_readv
mov rsp,rbp
pop rbp
ret
bridge_readv ENDP
EXTERN rt_lstat:PROC
bridge_lstat PROC FRAME
push rbp
.pushreg rbp
mov rbp,rsp
.setframe rbp,0
.endprolog
and rsp,-16
sub rsp,32
mov r8,rdx
mov rdx,rsi
mov rcx,rdi
call rt_lstat
mov rsp,rbp
pop rbp
ret
bridge_lstat ENDP
EXTERN rt_mkdir:PROC
bridge_mkdir PROC FRAME
push rbp
.pushreg rbp
mov rbp,rsp
.setframe rbp,0
.endprolog
and rsp,-16
sub rsp,32
mov r8,rdx
mov rdx,rsi
mov rcx,rdi
call rt_mkdir
mov rsp,rbp
pop rbp
ret
bridge_mkdir ENDP
EXTERN rt_sched_getaffinity:PROC
bridge_sched_getaffinity PROC FRAME
push rbp
.pushreg rbp
mov rbp,rsp
.setframe rbp,0
.endprolog
and rsp,-16
sub rsp,32
mov r8,rdx
mov rdx,rsi
mov rcx,rdi
call rt_sched_getaffinity
mov rsp,rbp
pop rbp
ret
bridge_sched_getaffinity ENDP
EXTERN rt_nanosleep:PROC
bridge_nanosleep PROC FRAME
push rbp
.pushreg rbp
mov rbp,rsp
.setframe rbp,0
.endprolog
and rsp,-16
sub rsp,32
mov r8,rdx
mov rdx,rsi
mov rcx,rdi
call rt_nanosleep
mov rsp,rbp
pop rbp
ret
bridge_nanosleep ENDP
END
