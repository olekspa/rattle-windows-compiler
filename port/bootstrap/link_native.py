"""Link a freshly encoded Windows bootstrap CLI and verify the real argument parser."""
from pathlib import Path
import subprocess as sp,struct,os,hashlib,json
from win_emit import out

objects=['start','pages','wait','inputs','syscalls','memory','fileio','paths','time_win','stat_win','dirents','spawn','spawn_abi']

def link(stage,objects,filename='rattle-bootstrap.exe'):
    kernel=Path((out/'kernel.txt').read_text().strip())
    linker=(out/'linker.txt').read_text().strip()
    candidate=stage/('pending-'+filename)
    sp.run([linker,'/nologo','/nodefaultlib','/subsystem:console','/entry:rt_start',
            '/alternatename:rt_input=rt_none','/alternatename:rt_tlslo=rt_none','/alternatename:rt_tlshi=rt_none',
            '/stack:33554432,33554432','/Brepro','/out:'+str(candidate),stage/'program.obj',
            *(out/(n+'.obj') for n in objects),kernel,
            *(kernel.with_name(s+'.lib') for s in ('shell32','synchronization','bcrypt'))],
            cwd=stage,check=True)
    data=candidate.read_bytes()
    offset=struct.unpack_from('<I',data,60)[0]
    if data[:2]!=b'MZ' or data[offset:offset+6]!=b'PE\0\0\x64\x86':raise ValueError('expected AMD64 PE')
    return candidate

def check(stage,objects):
    exe=link(stage,objects)
    run=sp.run([exe],cwd=stage,capture_output=True,timeout=90)
    (stage/'startup.stdout').write_bytes(run.stdout)
    (stage/'startup.stderr').write_bytes(run.stderr)
    if run.returncode not in (1,2) or b'usage: rattle STEP' not in run.stderr+run.stdout:
        raise RuntimeError(('bootstrap CLI startup failed',run.returncode,run.stderr[:220]))
    result=stage/'rattle-bootstrap.exe'
    os.replace(exe,result)
    print('Validated Windows bootstrap command parser',result,flush=True)
    return result

if __name__=='__main__':
    stage=out/'compiler-native'
    check(stage,objects)
