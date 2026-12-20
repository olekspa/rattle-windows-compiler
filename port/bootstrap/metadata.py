"""Preflight the compiler entry and stage-zero metadata before full MIR linking."""
from compiler_whole import out,order,shutil,write,evaluate,names,re,json
stage=names.stage=out/'compiler-metadata'
src=names.src=stage/'src'
src.mkdir(parents=True,exist_ok=True)
shutil.copyfile(out/'names/antt-project.json',stage/'antt-project.json')
modules=['Crate_'+k for k in order]+['Every']
for n in modules:shutil.copyfile(out/'names/src'/(n+'.antt'),src/(n+'.antt'))
with (src/'Crate_bootstrap.antt').open(encoding='utf8') as f:
    start=int(re.search(r'failures = \[\]; count = (\d+)',f.read(4000))[1])
print('bootstrap starts at',start,flush=True)
for n,t,expr in [('Main','ℕ','main_id'),('BuiltIn','List (List ℕ × ℕ)','built_in_traits'),('Definers','List (ℕ × ℕ)','definers')]:
    write(src/'Lib.antt',''.join(f'pub mod {m}\n' for m in modules+['Step'+n]))
    result=evaluate(n,t,expr+' Every',['Every'])
    if n=='Main':
        if int(result)<start:raise ValueError(result)
        print('bootstrap entry',result,flush=True)
