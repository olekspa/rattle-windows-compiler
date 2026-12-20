"""Windows black-box gate for the original CLI. A pass covers only these cases."""
from pathlib import Path
import sys,struct,subprocess as sp,tempfile,time,json,hashlib,os
ROOT=Path(__file__).resolve().parents[1]
PIN='5fa89525730790f750a35d12d31ed1d976df5bcf'
def pe(path):
    data=path.read_bytes()
    if data[:2]!=b'MZ':raise ValueError(f'{path}: missing DOS header')
    p=struct.unpack_from('<I',data,60)[0]
    if data[p:p+6]!=b'PE\0\0\x64\x86' or data[p+24:p+26]!=b'\x0b\x02':
        raise ValueError(f'{path}: expected PE32+ AMD64')
    return hashlib.sha256(data).hexdigest()
def run(args,cwd,stdin=b'',timeout=180):
    t=time.perf_counter()
    result=sp.run(args,input=stdin,cwd=cwd,capture_output=True,timeout=timeout,
                  env=dict(os.environ,ANTT_NO_PROJECT_YAML='1'))
    return result,(time.perf_counter()-t)*1000
def gate(exe,library):
    print('Host SHA256',pe(exe))
    libs='core,os,access,heap,global,alloc,std'
    deps=[f'{c}={library/c/(c+".rti")}' for c in libs.split(',')]
    with tempfile.TemporaryDirectory(prefix='Rattle check Ω ') as d:
        wd=Path(d)
        for i,flags in enumerate([[],['--baseline'],['-O3']]):
            for case in ('hello','cat'):
                tree='rattle/tests/programs/'+case
                root=wd/case
                if not root.exists():
                    def git(*cmd):return sp.check_output(['git','-C',ROOT/'community',*cmd])
                    for f in git('ls-tree','-r','--name-only',PIN,tree).decode().splitlines():
                        if not f.endswith(('.rt','.antt')): continue
                        dst=root/Path(f).relative_to(tree)
                        dst.parent.mkdir(exist_ok=True,parents=True)
                        dst.write_bytes(git('show',PIN+':'+f))
                target=wd/f'{case}{i}.exe'
                args=[exe,'build','--unproved',*flags,'--crate-name',case,'--output',target,
                      '--library-crates',libs,*deps,f'{case}={root/"src/main.rt"},core,std']
                r,ms=run(args,wd)
                if r.returncode:raise RuntimeError(r.stderr.decode(errors='replace')[-1500:])
                digest=pe(target)
                for data in (b'',os.urandom(65539)) if case=='cat' else (b'',):
                    app,elapsed=run([target],wd,data,15)
                    if app.returncode or app.stdout!=(data if case=='cat' else b'hello\n'):
                        raise RuntimeError((case,app.returncode,app.stderr[:200]))
                print(json.dumps(dict(case=case,flags=flags,sha256=digest,build_ms=ms,last_run_ms=elapsed)))
                if case=='hello':
                    src=root/'src/main.rt'
                    original=src.read_bytes()
                    src.write_bytes(original.replace(b'let text =',b'let text: u32 ='))
                    target.unlink()
                    bad,_=run(args,wd)
                    src.write_bytes(original)
                    if bad.returncode<=0 or target.exists() or b'type' not in bad.stderr.lower():
                        raise RuntimeError('Invalid source must produce a type diagnostic and no binary')
if __name__=='__main__':
    if len(sys.argv)!=3:sys.exit('usage: python acceptance/native.py RATTLE.EXE LIBRARY_DIR')
    gate(*(Path(a).resolve() for a in sys.argv[1:]))
