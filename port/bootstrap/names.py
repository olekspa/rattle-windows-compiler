"""Feed the Windows syntax batches through upstream AnTT name resolution."""
from syntax import root,work,ref,antt,batches,Path,json,re,os,sp,argparse
stage=root/'out/names'
src=stage/'src'
header=(ref/'imports').read_text(encoding='utf8')+'\n'
def write(f,s):
    b=s.encode()
    if not f.exists() or f.read_bytes()!=b:f.write_bytes(b)
def define(name,ty,body,deps=()):
    uses=''.join(f'from Build.{d} use value as {d}\n' for d in deps)
    write(src/(name+'.antt'),header+uses+f'abbrev pub value : {ty}\nvalue = '+body+'\n')
def evaluate(name,ty,body,deps):
    define('Step'+name,ty,body,deps)
    r=sp.run([antt,'nf','--whole','--step-limit','400000000000','--process-memory','9GiB',f'src/Step{name}.antt','value'],cwd=stage,capture_output=True,env=dict(os.environ,ANTT_NO_PROJECT_YAML='1',ANTT_CACHE_DIR=str(root/'out/dev-cache')))
    (stage/(name+'.log')).write_bytes(r.stderr)
    text=r.stdout.decode().strip()
    if r.returncode or not text or (text.startswith('record {failures =') and not text.startswith('record {failures = [];')):
        raise RuntimeError((name,r.returncode,r.stderr[:500],text[:500]))
    define(name,ty,clean(text))
    print(name,len(text),flush=True)
    return text
def clean(text):
    return re.sub(r' \{s = [^{}]*\}','',text)
def seq(ls):
    return '('+''.join(f'{s} ∷ ' for s in ls)+'[])'
def resolve(limit,resume=False):
    src.mkdir(parents=True,exist_ok=True)
    write(stage/'antt-project.json',(work/'Syntax100_core/antt-project.json').read_text())
    rows=json.loads((work/'graph.json').read_text())
    modules=[]
    for k,(paths,_) in list(rows.items())[:limit]:
        modules.extend(f'Syntax{i}_{k}' for i,_ in enumerate(batches(Path(paths[0]).parent),100))
        modules.extend(['Crate_'+k,'Imported_'+k])
    earlier=[]
    every='(λ _. no_item)'
    items='(no_items (record { max_type_depth = DEFAULT_TYPE_DEPTH }) (record { search_depth = DEFAULT_SEARCH_DEPTH; max_macro_depth = DEFAULT_MACRO_DEPTH }))'
    for k,(paths,deps) in list(rows.items())[:limit]:
        syntax=[m for m in modules if m.startswith('Syntax') and m.split('_',1)[1]==k]
        for n in syntax:define(n,'Parsed',clean((work/n/'parsed.txt').read_text(encoding='utf8').strip()))
        names=seq([f'text "{d}"' for d in deps])
        crate=f'{items} (record {{ name = text "{k}"; dependencies = {names}; files = [] }}) (files_of {seq(syntax)})'
        files=list(Path(paths[0]).parent.rglob('*.rt'))
        parts=[]
        def step(name,t,expr,uses):
            write(src/'Lib.antt',''.join('pub mod '+m+'\n' for m in sorted(set(uses+['Step'+name]))))
            if resume and (src/(name+'.antt')).exists():
                expected=src/('Step'+name+'.antt')
                old=expected.read_bytes()
                define('Step'+name,t,expr,uses)
                if old!=expected.read_bytes():
                    write(expected,old.decode())
                    raise ValueError('changed bootstrap input: run without --resume')
                result=(src/(name+'.antt')).read_text(encoding='utf8').split('\nvalue = ',1)[1]
                if not result.startswith('record {failures = [];'):raise ValueError(name)
                print('resuming',name,flush=True)
                return result
            return evaluate(name,t,expr,uses)
        if any(b'macro_rules!' in f.read_bytes() for f in files):
            while True:
                n=f'Part{len(parts)+1}_{k}'
                result=step(n,'Part',f'read_part 600 {crate} {seq(parts)}',syntax+parts+earlier)
                parts.append(n)
                if result.startswith('record {failures = []; unread = none'):break
        n='Crate_'+k
        if sum(f.stat().st_size for f in files)<400000:
            step(n,'Named',f'name_crate {crate} {seq(parts)}',syntax+parts+earlier)
        else:
            step('Imported_'+k,'Named',f'import_crate {crate} {seq(parts)}',syntax+parts+earlier)
            step(n,'Named',f'finish_crate {items} Imported_{k}',['Imported_'+k]+earlier)
        earlier.append(n)
        every=f'(then_named {every} {n})'
        items=f'(items_of {every} {n})'
    define('Every','Items',items,earlier)
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--limit',type=int,default=1)
    ap.add_argument('--resume', action='store_true',help='Only for unchanged source trees and inputs')
    args=ap.parse_args()
    resolve(args.limit,args.resume)
