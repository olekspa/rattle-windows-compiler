from pathlib import Path
import subprocess as sp,struct,tempfile
root=Path(__file__).resolve().parents[1]/'out'
with tempfile.TemporaryDirectory(dir=root) as folder:
    cwd=Path(folder)
    def emit(data):
        text='std.Option.some ('+''.join(f'{n} ∷ ' for n in data)+'[])'
        (cwd/'image.txt').write_bytes(text.encode())
        return sp.run([root/'coff.exe'],cwd=cwd,capture_output=True)
    # mov byte ptr [rip+disp32],93 / movzx eax,byte ptr [rip+disp32] / ret
    code=[0xc6,5,*struct.pack('<i',4096-39),93,15,182,5,*struct.pack('<i',4096-46),195]
    entry=[1,32,len(code),0,*code]
    assert emit([3,4095,1,0,0,*entry]).returncode!=0
    assert emit([2,4100,1,0,0,3,4096,1,0,0,*entry]).returncode!=0
    assert emit([3,4096,1,0,0,*entry]).returncode==0
    kernel=Path((root/'kernel.txt').read_text().strip())
    linker=(root/'linker.txt').read_text().strip()
    sp.run([linker,'/nologo','/nodefaultlib','/entry:rt_start','/subsystem:console',
        '/alternatename:rt_input=rt_none','/out:test.exe','program.obj',
        *(root/(n+'.obj') for n in ['start','pages','wait','inputs']),kernel,
        kernel.with_name('shell32.lib'),kernel.with_name('synchronization.lib')],cwd=cwd,check=True)
    result=sp.run([cwd/'test.exe'],cwd=cwd,timeout=10)
    if result.returncode!=93:raise RuntimeError(result.returncode)
    assert emit([6,4096,1,0,1,*entry]).returncode!=0
    assert emit([6,12288,1,0,0,2,8192,1,0,0,6,4096,1,0,0,*entry]).returncode!=0
    assert emit([6,8192,1,0,0,6,4096,1,0,0,*entry]).returncode==0
    sp.run([linker,'/nologo','/nodefaultlib','/entry:rt_start','/subsystem:console',
        '/alternatename:rt_input=rt_none','/out:tls.exe','program.obj',
        *(root/(n+'.obj') for n in ['start','pages','wait','inputs']),kernel,
        kernel.with_name('shell32.lib'),kernel.with_name('synchronization.lib')],cwd=cwd,check=True)
    assert sp.run([cwd/'tls.exe'],cwd=cwd,timeout=10).returncode==93
    print('PASS main-thread TLS pages and invalid template rejection')
    print('PASS writable static PE, misalignment and overlapping pages')
