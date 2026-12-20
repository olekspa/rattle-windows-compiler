"""Render native COFF image blocks from the verified RattleMini compiler graph."""
import json,re,shutil,sys
from pathlib import Path
import names
from names import root,write,define,evaluate
from survey import backend
out=root/'out'
graph=out/'compiler-whole'
reach=out/'compiler-reachable'

def project(stage):
    names.stage=stage
    src=names.src=stage/'src'
    src.mkdir(parents=True,exist_ok=True)
    names.header=(backend/'imports').read_text(encoding='utf8')+'''
from RattleMini.Item use Places, Item
from RattleMini.Linker.Directory use same_item
from std.Bool use false, true
from Build.WinPiece use encode
'''
    shutil.copyfile(graph/'antt-project.json',stage/'antt-project.json')
    cuts=json.loads((graph/'cuts.json').read_text())
    modules=['Whole','Definers','BuiltIn']+['Mir'+str(a) for a in cuts[:-1]]
    for m in modules:
        f=m+'.antt'
        write(src/f,(graph/'src'/f).read_text(encoding='utf8'))
    write(src/'WinPiece.antt',(root/'bootstrap/WinPiece.antt').read_text(encoding='utf8'))
    return modules+['WinPiece']

def expose(modules):
    write(names.src/'Lib.antt',''.join('pub mod '+n+'\n' for n in modules))

def probe():
    # Only an encoding check. The next function's planned location is
    # provisional and the incomplete graph must never be run as a program.
    stage=out/'compiler-encode-test'
    modules=project(stage)
    rows=(reach/'Survey1.lines').read_text(encoding='utf8').splitlines()
    code=next(x for x in rows if x.startswith('code '))
    _,_,size,_,_,main=code.split(' ',5)
    deps=[x[6:] for x in rows if x.startswith('needs ')]
    assert len(deps)==1 and 'runtime routine_item R.Overflow' in rows
    target=32+int(size)
    places=f'(λ it. elim (same_item it (routine_item R.Overflow)) [ true ↦ some 0 | false ↦ elim (same_item it ({deps[0]})) [ true ↦ some {target} | false ↦ none ] ])'
    expose(modules+['StepEntry'])
    result=evaluate('Entry','Option (List ℕ)',f'encode Whole {places} ({main}) 32',['Whole'])
    numbers=list(map(int,re.findall(r'\d+',result)))
    if numbers[:4]!=[1,32,int(size),0] or len(numbers)!=4+int(size) or max(numbers[4:])>255:
        raise ValueError(result[:200])
    (stage/'entry.bin').write_bytes(bytes(numbers[4:]))
    print('Compiler entry encoded:',size,'bytes',flush=True)
if __name__=='__main__':probe()
