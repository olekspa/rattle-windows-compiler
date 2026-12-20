"""Exercise Windows RattleMini instruction fragments via temporary x64 DLL."""
import ctypes as c
import math, random, struct, subprocess, tempfile
from pathlib import Path
from win_float import ops,out

def test():
    linker=Path((out/'linker.txt').read_text().strip())
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        folder=Path(tmp)
        for name,body in ops.items():
            wide=name.startswith('wide')
            prefix='mov rax,rcx\n' if wide else ''
            src=folder/(name+'.asm')
            src.write_text('.code\nprobe PROC\n'+prefix+body+'\nret\nprobe ENDP\nEND\n')
            subprocess.run([linker.with_name('ml64.exe'),'/nologo','/c',src.name],cwd=tmp,check=True,stdout=subprocess.PIPE)
            dll=src.with_suffix('.dll')
            subprocess.run([linker,'/nologo','/dll','/noentry','/export:probe','/out:'+dll.name,src.with_suffix('.obj').name],cwd=tmp,check=True,stdout=subprocess.PIPE)
            lib=c.WinDLL(str(dll))
            f=lib.probe
            f.restype=c.c_uint64
            single=name in ('widess','fma32')
            def bits(v):
                return int.from_bytes(struct.pack('<f' if single else '<d',v),'little')
            if wide:
                f.argtypes=[c.c_void_p]
                rng=random.Random(117)
                for x in [0,1,2**63,2**64+1,2**127,2**128-1]+[rng.getrandbits(128) for _ in range(300)]:
                    shift=max(0,x.bit_length()-(24 if single else 53))
                    q,r=divmod(x,1<<shift)
                    rounded=(q+int(2*r>1<<shift or (2*r==1<<shift and q%2)))<<shift
                    expected=bits(math.inf if single and rounded==2**128 else rounded)
                    assert f(c.create_string_buffer(x.to_bytes(16,'little')))==expected,(name,x)
            else:
                f.argtypes=[c.c_float if single else c.c_double]*3
                for x in [0.0,-0.0,0.25,-0.5,1.5,-2.5,3.75,2.0**63,2.0**64]:
                    if name=='sat64':
                        assert f(x,0,0)==min(max(0,int(x)),2**64-1)
                        continue
                    if name=='sqrt64' and x<0:continue
                    expected={'sqrt64':lambda:math.sqrt(x),'neg64':lambda:-x,'rem64':lambda:math.fmod(x,3),
                        'away':lambda:math.copysign(math.floor(abs(x)+0.5),x),
                        'ties_even':lambda:round(x),'toward_zero':lambda:math.trunc(x),
                        'toward_positive':lambda:math.ceil(x),'toward_negative':lambda:math.floor(x),
                        'fma32':lambda:x*3+1,'fma64':lambda:x*3+1}[name]()
                    if expected==0 and name.startswith(('toward','ties')):expected=math.copysign(0,x)
                    assert f(x,3,1)==bits(expected),(name,x)
            import _ctypes
            _ctypes.FreeLibrary(lib._handle)
            print(name,'passed')
if __name__=='__main__':test()
