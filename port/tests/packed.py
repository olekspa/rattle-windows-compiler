from pathlib import Path
import sys,tempfile,subprocess,struct
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bootstrap'))
from emit_compiler import pack,out
from runtime_ids import runtime_ids
from link_native import link,objects
with tempfile.TemporaryDirectory(dir=out) as d:
    cwd=Path(d)
    syscall=next(i for i,name in runtime_ids().items() if name=='write')
    blocks=[[3,4096,8,3,*([0]*8),0,32,0],[5,48,5,0,syscall,0,0,0,0],[1,32,3,0,176,42,195]]
    (cwd/'image.txt').write_bytes(('std.Option.some ('+''.join(f'{i} ∷ ' for b in blocks for i in b)+'[])').encode())
    subprocess.run([out/'coff.exe'],cwd=cwd,check=True)
    expected=(cwd/'program.obj').read_bytes()
    f=cwd/'image.blocks'
    with f.open('wb') as s:
        s.write(struct.pack('<2Q',0x314b4c4257545252,len(blocks)))
        for block in blocks:pack(s,block)
    subprocess.run([out/'coff.exe','--blocks'],cwd=cwd,check=True)
    assert (cwd/'program.obj').read_bytes()==expected
    exe=link(cwd,objects,'packed.exe')
    result=subprocess.run([exe],cwd=cwd,timeout=10)
    if result.returncode!=42:raise RuntimeError(('packed native execution',result.returncode))
    print('PASS packed AMD64 executable returned 42')
    data=f.read_bytes()
    for bad in [data[:-1],data+b'!',bytes(8)+data[8:]]:
        f.write_bytes(bad)
        assert subprocess.run([out/'coff.exe','--blocks'],cwd=cwd,capture_output=True).returncode!=0
    print('PASS identical COFF output, corrupt packed input rejected')
