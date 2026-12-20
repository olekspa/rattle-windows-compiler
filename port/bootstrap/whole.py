"""Assemble a checked rattle-blender MIR graph using the upstream stage0 program_of tree."""
import argparse,json,re,shutil
import names
from names import root,define,evaluate,write
base=root/'out/blender'
app=base/'mir'
lib=root/'out/bob/mir-deps'
stage=base/'whole'
src=stage/'src'

def tree(cuts,lo,hi):
    if hi==lo+1:return f'Mir{cuts[lo]}'
    mid=(lo+hi)//2
    return f'(elim (id < {cuts[mid]}) [ true ↦ {tree(cuts,lo,mid)} | false ↦ {tree(cuts,mid,hi)} ])'

def assemble(prepare):
    cuts,dep=[json.loads((d/'cuts.json').read_text()) for d in (app,lib)]
    if cuts[:len(dep)]!=dep or cuts!=sorted(set(cuts)):raise ValueError('incompatible MIR ranges')
    src.mkdir(parents=True,exist_ok=True)
    names.stage,names.src=stage,src
    shutil.copyfile(app/'antt-project.json',stage/'antt-project.json')
    modules=['Every']+['Crate_'+k for k in json.loads((base/'graph.json').read_text())]
    for n in modules:
        f=n+'.antt'
        data=(app/'src'/f).read_bytes()
        if n.startswith('Crate_'):
            if data!=(base/'names/src'/f).read_bytes():raise ValueError(n)
            if (lib/'src'/f).exists() and data!=(lib/'src'/f).read_bytes():raise ValueError(n)
        (src/f).write_bytes(data)
    def expose(extra):
        write(src/'Lib.antt',''.join('pub mod '+m+'\n' for m in modules+extra))
    expose(['StepMain'])
    main=evaluate('Main','ℕ','main_id Every',['Every'])
    if not main.isdecimal() or not dep[-1]<=int(main)<cuts[-1]:raise ValueError(main)
    print('main item',main,flush=True)
    for n,t,fn in [('BuiltIn','List (List ℕ × ℕ)','built_in_traits'),('Definers','List (ℕ × ℕ)','definers')]:
        expose(['Step'+n])
        evaluate(n,t,fn+' Every',['Every'])
    if prepare:return
    statics=[]
    batches=[]
    for a,b in zip(cuts,cuts[1:]):
        folder=(lib if a<dep[-1] else app)/'src'
        n=f'Mir{a}'
        step=(folder/('Step'+n+'.antt')).read_text(encoding='utf8')
        if not step.endswith(f' {a} {b}\n'):raise ValueError(n)
        f=n+'.antt'
        data=(folder/f).read_text(encoding='utf8')
        if not data.startswith(names.header) or not data.endswith('}\n'):raise ValueError(n)
        write(src/f,data)
        statics.extend(re.findall(r'of_static record \{id = (\d+)',data))
        batches.append(n)
    write(stage/'statics',''.join(s+'\n' for _,s in sorted(enumerate(statics,1),key=lambda pair:pair[0]*7919%10007)))
    uses=['BuiltIn','Definers']+batches
    define('Whole','Source',f'program_of (record {{ max_type_depth = DEFAULT_TYPE_DEPTH }}) BuiltIn Definers {main} (λ id. {tree(cuts,0,len(cuts)-1)})',uses)
    expose(uses+['Whole'])
    print(len(batches),'MIR modules joined')
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--prepare',action='store_true')
    assemble(parser.parse_args().prepare)
