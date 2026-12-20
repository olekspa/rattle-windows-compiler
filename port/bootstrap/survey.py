"""Enumerate reachable RattleMini items. Reject missing definitions and overflow stubs."""
import argparse,json,re,shutil,ast,hashlib
from concurrent.futures import ThreadPoolExecutor
import names
from names import root,write,evaluate
from compiler_whole import stage as whole
backend=root/'upstream/rattle/bootstrap'
def parse(value):
    lines=[]
    for part in value.split(' ∷ '):
        if part=='[]':continue
        text=ast.literal_eval(part)
        for line in text.split(';'):
            if not line.strip():continue
            line=line.strip()
            if not re.fullmatch(r'(runtime .+|needs .+|(code|constant|data|zeros|stub|missing|local) \d+ \d+ \d+ \d+ .+)',line):
                raise ValueError(line[:160])
            lines.append(line)
    return lines

def run(runtime_only,graph=None,jobs=1):
    stage=names.stage=root/'out/compiler-runtime' if runtime_only else whole
    src=names.src=stage/'src'
    src.mkdir(parents=True,exist_ok=True)
    names.header=(backend/'imports').read_text(encoding='utf8')+'\n'
    # The Linux survey omits runtime dependencies since it supplies all of them.
    # Retain those edges so Windows can require a binding for each reachable one.
    source=(backend/'backend/src/Survey.antt').read_text(encoding='utf8')
    old='| true ↦ needs rest'
    if source.count(old)!=1:raise ValueError('unexpected runtime selection')
    source=source.replace(old,'| true ↦ "runtime " ++ (item_text first ++ (";" ++ needs rest))')
    source+='\n\npub probe_edges : List String\nprobe_edges = [ needs [ routine_item Runtime.Wait, static_item 2001, static_item 42 ] ]\n'
    write(src/'WindowsSurvey.antt',source)
    names.header=names.header.replace('from RattleMini.Survey use at, callee, first_need, survey, survey_runtime','from Build.WindowsSurvey use at, callee, first_need, survey, survey_runtime, probe_edges')
    if runtime_only:shutil.copyfile(root/'out/names/antt-project.json',stage/'antt-project.json')
    modules=[] if runtime_only else ['Whole','Definers','BuiltIn']+['Mir'+str(a) for a in json.loads((stage/'cuts.json').read_text())[:-1]]
    def expose(steps):
        write(src/'Lib.antt',''.join(f'pub mod {m}\n' for m in modules+['WindowsSurvey']+steps))
    def survey(n,expr,uses,prepared=False):
        if not prepared:expose(['Step'+n])
        receipt=stage/(n+'.receipt')
        output=stage/(n+'.lines')
        key=hashlib.sha256((str(graph)+source+names.header+expr).encode()).hexdigest()
        if graph and receipt.exists() and output.exists():
            if receipt.read_text()==key+hashlib.sha256(output.read_bytes()).hexdigest():
                return output.read_text(encoding='utf8').splitlines()
        rows=parse(evaluate(n,'List String',expr,uses))
        write(stage/(n+'.lines'),'\n'.join(rows)+'\n')
        if graph:write(receipt,key+hashlib.sha256(output.read_bytes()).hexdigest())
        return rows
    rows=survey('SurveyRuntime','survey_runtime',[])
    if not rows:raise ValueError('empty runtime')
    print(len(rows),'runtime entries',flush=True)
    if runtime_only:
        edges=survey('Probe','probe_edges',[])
        if edges!=['runtime routine_item R.Wait','runtime static_item 2001','needs static_item 42']:
            raise ValueError(edges)
        print('Windows runtime edge check passed')
        return
    rows=[]
    rows+=survey('SurveyMain','first_need Whole',['Whole'])
    rows+=['needs static_item '+s for s in (stage/'statics').read_text().splitlines()]
    seen=set()
    items={}
    runtime=set()
    batch=0
    while rows:
        pending=set()
        for line in rows:
            if line.startswith('runtime '):runtime.add(line[8:]);continue
            if line.startswith('needs '):pending.add(line[6:]);continue
            key=int(line.split()[1])
            if items.setdefault(key,line)!=line:raise ValueError('item hash collision')
        write(stage/'runtime-required',''.join(v+'\n' for v in sorted(runtime)))
        rows=[]
        todo=sorted(pending-seen)
        seen.update(todo)
        print(len(items), "surveyed,",len(todo),"pending,",len(runtime),"runtime calls",flush=True)
        work=[]
        for i in range(0,len(todo),100):
            batch+=1
            work.append((f'Survey{batch}','survey Whole [ '+', '.join(todo[i:i+100])+' ]',['Whole']))
        # Keep the module graph immutable while this group is being checked.
        # Each child owns its own Step, log and receipt, with deterministic order.
        for start in range(0,len(work),jobs):
            group=work[start:start+jobs]
            for n,expr,uses in group:names.define('Step'+n,'List String',expr,uses)
            expose(['Step'+n for n,_,_ in group])
            with ThreadPoolExecutor(max_workers=jobs) as pool:
                futures=[pool.submit(survey,n,expr,uses,True) for n,expr,uses in group]
                for future in futures:rows+=future.result()
    write(stage/'items',''.join(items[k]+'\n' for k in sorted(items)))
    errors=[v for v in items.values() if v.startswith(('missing ','stub '))]
    write(stage/'unavailable',''.join(v+'\n' for v in errors))
    provided={'static_item 2001'}|{'routine_item R.'+n for n in ['Overflow','Panic','MapPages','UnmapPages','RemapPages','Wait','Wake','Spawn']}
    from bridges import calls
    from runtime_ids import runtime_ids
    provided.update(f'routine_item (R.SystemCall {key})' for key,name in runtime_ids().items() if name in calls)
    missing=runtime-provided
    write(stage/'runtime-unbound',''.join(v+'\n' for v in sorted(missing)))
    if missing:print(len(missing),'unbound Windows runtime items',flush=True)
    if errors:raise ValueError(f'{len(errors)} missing or stubbed items')
    if missing:raise ValueError('unbound Windows runtime items')
    print(len(items),'reachable items')
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--runtime-only',action='store_true')
    run(parser.parse_args().runtime_only)

