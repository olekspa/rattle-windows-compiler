"""Build the Windows-only RattleMini floating-point lowering overlay."""
from pathlib import Path
import json, shutil, struct, subprocess
root=Path(__file__).resolve().parents[1]
out=root/'out'
backend=root/'upstream/rattle/bootstrap/backend'
def assemble(stage,name,body):
    src=stage/(name+'.asm')
    src.write_text('.code\n'+body+'\nEND\n')
    ml=Path((out/'linker.txt').read_text().strip()).with_name('ml64.exe')
    subprocess.run([ml,'/nologo','/c',src.name],cwd=stage,check=True,stdout=subprocess.PIPE)
    obj=src.with_suffix('.obj').read_bytes()
    assert obj[20:25]==b'.text'
    size,start,_,_,relocs=struct.unpack_from('<IIIIH',obj,36)
    if relocs or not 0<size<200:raise ValueError(name)
    b=obj[start:start+size]
    return ' ++ '.join(f'piece {len(b[i:i+8])} {int.from_bytes(b[i:i+8],"little")}' for i in range(0,size,8))

# RattleMini passes scalar operands as raw bits. Keep temporaries volatile.
ops={
'sqrt64':'sqrtsd xmm0,xmm0\nmovq rax,xmm0',
'fma64':'vfmadd213sd xmm0,xmm1,xmm2\nmovq rax,xmm0',
'fma32':'vfmadd213ss xmm0,xmm1,xmm2\nmovd eax,xmm0',
'neg64':'movq rax,xmm0\nbtc rax,63',
'rem64':'''sub rsp,16
movsd qword ptr [rsp],xmm1
fld qword ptr [rsp]
movsd qword ptr [rsp],xmm0
fld qword ptr [rsp]
again:
fprem
fstsw ax
test ah,4
jnz again
fstp qword ptr [rsp]
fstp st(0)
mov rax,[rsp]
add rsp,16''',
'sat64':'''xor eax,eax
pxor xmm1,xmm1
ucomisd xmm0,xmm1
jbe done
mov rax,43f0000000000000h
movq xmm1,rax
ucomisd xmm0,xmm1
jb below64
mov rax,-1
jmp done
below64:
mov rax,43e0000000000000h
movq xmm1,rax
ucomisd xmm0,xmm1
jb smallval
subsd xmm0,xmm1
cvttsd2si rax,xmm0
bts rax,63
jmp done
smallval:
cvttsd2si rax,xmm0
done:''',
'away':'''roundsd xmm1,xmm0,3
movapd xmm2,xmm0
subsd xmm2,xmm1
movq rax,xmm2
btr rax,63
mov rcx,3fe0000000000000h
cmp rax,rcx
jb finished
movq rax,xmm0
shr rax,63
shl rax,63
mov rcx,3ff0000000000000h
or rax,rcx
movq xmm2,rax
addsd xmm1,xmm2
finished:
movq rax,xmm1'''}
for i,n in enumerate(['ties_even','toward_negative','toward_positive','toward_zero']):
    ops[n]=f'roundsd xmm0,xmm0,{i}\nmovq rax,xmm0'
# Shift to a positive signed word, preserving the sticky bit below the
# rounding position. Scaling by a power of two introduces no second rounding.
for p in ('sd','ss'):
    ops['wide'+p]=f'''mov rdx,[rax+8]
mov rax,[rax]
xor ecx,ecx
xor r8d,r8d
shiftloop:
test rdx,rdx
jnz shiftone
test rax,rax
jns convertval
shiftone:
shr rdx,1
rcr rax,1
adc r8d,0
inc ecx
jmp shiftloop
convertval:
test r8d,r8d
jz exactval
or rax,1
exactval:
cvtsi2{p} xmm0,rax
test ecx,ecx
jz endscale
scaleagain:
add{p} xmm0,xmm0
dec ecx
jnz scaleagain
endscale:
''' + ('movd eax,xmm0' if p=='ss' else 'movq rax,xmm0')

def install(stage):
    project=stage/'antt-project.json'
    config=json.loads(project.read_text())
    for key,v in json.loads((backend/'antt-project.json').read_text())['mounts'].items():
        if any(k.startswith(key+'.') for k in config['mounts']):continue
        config['mounts'].setdefault(key,(backend/v).resolve().as_posix())
    project.write_text(json.dumps(config))
    parts={k:assemble(stage,k,v) for k,v in ops.items()}
    path=backend/'src/Statements/Floats.antt'
    s=path.read_text(encoding='utf8')
    s=s.replace('from Rattle.assembler.specs.Instructions use','''from RattleIeee.Arithmetic use ties_away, ties_even, toward_negative, toward_positive, toward_zero
from RattleLanguage.Syntax use choose_bits, copy, mul_add, neg, rem, saturating_cast, sqrt, to_whole, u64, u128, unary
from Rattle.assembler.specs.Instructions use Xmm2, Lea, Rbp
from RattleMini.Code use piece, below
from Rattle.assembler.specs.Instructions use''',1)
    cases=''
    def case(pattern,loads,name):
        return f'  float_code ({pattern}) result = do\n'+''.join(f'    x{i} ← {load}\n' for i,load in enumerate(loads))+ '    some ('+''.join(f'x{i} ++ ' for i in range(len(loads)))+parts[name]+' ++ keep_result result)\n'
    a=['in_xmm Xmm0 a']
    for mode in ('ties_away','ties_even','toward_negative','toward_positive','toward_zero'):
        cases+=case(f'unary (to_whole _ {mode}) (Ty.maybe_nan binary64) a',a,'away' if mode=='ties_away' else mode)
    cases+=case('unary (sqrt _) (Ty.maybe_nan binary64) a',a,'sqrt64')
    cases+=case('unary neg (Ty.float binary64) a',a,'neg64')
    cases+=case('binary (rem _) (Ty.float binary64) a b',a+['in_xmm Xmm1 b'],'rem64')
    cases+=case('saturating_cast (Ty.float binary64) (Ty.int u64) a',a,'sat64')
    cases+='  float_code (choose_bits binary64 a) result = bind (as_word context plan a) λ it. some (put Rax it ++ keep_result result)\n'
    for width,p in [(32,'ss'),(64,'sd')]:
        cases+=case(f'mul_add _ (Ty.maybe_nan binary{width}) a b c',a+['in_xmm Xmm1 b','in_xmm Xmm2 c'],'fma'+str(width))
        cases+=case(f'rounding_cast _ (Ty.int u128) (Ty.float binary{width}) (copy index)',['bind (plan.home index) λ h. some (emit (Lea Rax (below Rbp h.depth)))'],'wide'+p)
    s=s.replace('  float_code (binary op',cases+'  float_code (binary op')
    src=stage/'src'
    (src/'WinFloats.antt').write_text(s,encoding='utf8',newline='\n')
    control=(backend/'src/Control.antt').read_text(encoding='utf8')
    (src/'WinControl.antt').write_text(control.replace('RattleMini.Statements.Floats','Build.WinFloats'),encoding='utf8',newline='\n')
    path=src/'WinPiece.antt'
    path.write_text(path.read_text(encoding='utf8').replace('RattleMini.Control','Build.WinControl'),encoding='utf8',newline='\n')
    return ['WinFloats','WinControl']
