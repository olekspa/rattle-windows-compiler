"""Generate Win64 bridges and COFF names from the same upstream runtime IDs."""
from pathlib import Path
from runtime_ids import runtime_ids
root=Path(__file__).resolve().parents[1]
calls=['exit_group','read','write','open','openat','close','lseek','pread64','pwrite64',
       'renameat2','unlinkat','clock_gettime','gettimeofday','getrandom','report','statx','newfstatat','fstat','getdents64']
def generate():
    ids={v:k for k,v in runtime_ids().items()}
    assembly=['EXTERN ExitProcess:PROC']+['EXTERN rt_'+name+':PROC' for name in calls if name not in ('exit_group','open','report')]+['.code']
    header=[]
    for i,name in enumerate(calls):
        symbol=f'rtx{i:03d}'
        header.append(f'case {ids[name]}ull: return "{symbol}"; // {name}')
        assembly.extend([f'{symbol} PROC FRAME','push rbp','.pushreg rbp','mov rbp,rsp','.setframe rbp,0','.endprolog',
                         'and rsp,-16','sub rsp,48','mov [rsp+32],r8','mov [rsp+40],r9','mov r9,rcx','mov r8,rdx','mov rdx,rsi','mov rcx,rdi'])
        if name=='exit_group':
            assembly+=['movzx ecx,cl','call ExitProcess','int 3']
        else:
            if name=='open':
                assembly+=['mov r9,r8','mov r8,rdx','mov rdx,rcx','mov ecx,-100']
            if name=='report':
                assembly+=['mov r8,rdx','mov rdx,rcx','mov ecx,2']
            assembly+=['call rt_'+{'open':'openat','report':'write'}.get(name,name)]
            if name in ('clock_gettime','gettimeofday'):assembly+=['movsxd rax,eax']
            assembly+=['mov rsp,rbp','pop rbp','ret']
        assembly.append(f'{symbol} ENDP')
    assembly.append('END')
    (root/'out/syscalls.asm').write_text('\n'.join(assembly)+'\n',encoding='ascii')
    (root/'out/syscalls.inc').write_text('\n'.join(header)+'\n',encoding='ascii')
if __name__=='__main__':generate()
