"""Run the native reference front end on the rattle-blender fork."""
import hashlib,json,shutil,subprocess,sys
from pathlib import Path
import syntax,names
root=syntax.root
app=root.parents[1]/'rattle-blender'
work=root/'out/blender'
work.mkdir(exist_ok=True)
original=names.src
stdlib=json.loads((syntax.work/'graph.json').read_text())
deps=list(stdlib)[:7]
assert deps[-1]=='std'
graph={k:stdlib[k] for k in deps}
names.stage=work/'names'
names.src=names.stage/'src'
names.src.mkdir(parents=True,exist_ok=True)
shutil.copyfile(original.parent/'antt-project.json',names.stage/'antt-project.json')
for k in deps:
    n='Crate_'+k
    shutil.copyfile(original/(n+'.antt'),names.src/(n+'.antt'))
syntax.work=work/'syntax'
syntax.work.mkdir(exist_ok=True)
fingerprints={}
for k,f,links in [('kernel','kernel/src/lib.rt',['core','std']),('bob','src/main.rt',['core','kernel','std'])]:
    entry=app/f
    graph[k]=[[str(entry)],links]
    for p in entry.parent.rglob('*.rt'):
        fingerprints[p.relative_to(app).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
    if k=='bob':
        # Stage zero requires a byte status. Keep the project checkout untouched.
        staged=work/'app-src'
        original_main=entry.read_bytes().replace(b'\r\n',b'\n')
        body=b'fn main() {\n    cli::run();\n}'
        if original_main.count(body)!=1:raise ValueError('unexpected Bob main')
        for f in entry.parent.rglob('*.rt'):
            dst=staged/f.relative_to(entry.parent)
            dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(f,dst)
        entry=staged/'main.rt'
        entry.write_bytes(original_main.replace(body,b'fn main() -> u8 {\n    cli::run();\n    0\n}'))
    for i,group in enumerate(syntax.batches(entry.parent),100):
        n=f'Syntax{i}_{k}'
        print(*syntax.parse((n,group)),flush=True)
        names.define(n,'Parsed',names.clean((syntax.work/n/'parsed.txt').read_text(encoding='utf8').strip()))
(work/'sources.json').write_text(json.dumps(fingerprints,indent=2))
(work/'graph.json').write_text(json.dumps(graph,indent=2))
prior=[]
every='(λ _. no_item)'
for k,(files,direct) in graph.items():
    n='Crate_'+k
    if k not in deps:
        syn=sorted(d.name for d in syntax.work.glob('Syntax*_'+k))
        args=names.seq([f'text "{d}"' for d in direct])
        crate=f'{items} (record {{ name = text "{k}"; dependencies = {args}; files = [] }}) (files_of {names.seq(syn)})'
        def step(name,t,body,uses):
            names.write(names.src/'Lib.antt',''.join(f'pub mod {x}\n' for x in uses+['Step'+name]))
            return names.evaluate(name,t,body,uses)
        parts=[]
        while True:
            part=f'Part{len(parts)+1}_{k}'
            result=step(part,'Part',f'read_part 600 {crate} {names.seq(parts)}',syn+parts+prior)
            parts.append(part)
            if result.startswith('record {failures = []; unread = none'):break
        step(n,'Named',f'name_crate {crate} {names.seq(parts)}',syn+parts+prior)
    every=f'(then_named {every} {n})'
    items=f'(items_of {every} {n})'
    prior.append(n)
names.define('Every','Items',items,prior)
print('rattle-blender names complete',flush=True)
