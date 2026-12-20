"""Verify and assemble the native compiler's partitioned stage-zero MIR."""
from pathlib import Path
import argparse, json, re, hashlib, shutil
import names
from names import root, write, define, evaluate
from whole import tree
out=root/'out'
library=out/'bob/mir-deps'
stage=out/'compiler-whole'
graph=json.loads((out/'syntax/graph.json').read_text())
order=list(graph)
lanes=['std_lemmas','x64_backend','resolve','typeck','engine']

def verify(folder,a,b,key=None):
    n=f'Mir{a}'
    step=(folder/'src'/('Step'+n+'.antt')).read_text(encoding='utf8')
    match=re.fullmatch(r'translate_batch Seen_(\w+) (\d+) (\d+)',step.split('\nvalue = ')[1].strip())
    if not match or (key and match[1]!=key) or (int(match[2]),int(match[3]))!=(a,b):
        raise ValueError(f'wrong translation range {n}')
    f=folder/'src'/(n+'.antt')
    data=f.read_bytes()
    if not data.endswith(b'}\n') or b'value = record {failures = []; skipped = ' not in data:
        raise ValueError(f'incomplete translation {n}')
    if key:
        receipt=json.loads((folder/(n+'.json')).read_text())
        if receipt[:2]!=[a,b] or receipt[3]!=hashlib.sha256(data).hexdigest():raise ValueError(f'stale {n}')
    return f

def collect(partial):
    ranges={}
    for folder in [library]+[out/'compiler-mir'/n for n in lanes]:
        for f in (folder/'src').glob('Crate_*.antt'):
            if f.read_bytes()!=(out/'names/src'/f.name).read_bytes():raise ValueError(f'stale {f}')
        files=[folder/'cuts.json'] if folder==library else sorted(folder.glob('*.cuts.json'))
        for path in files:
            key=None if folder==library else path.name.split('.')[0]
            cuts=json.loads(path.read_text())
            if len(cuts)<2 or cuts!=sorted(set(cuts)):raise ValueError(path)
            for a,b in zip(cuts,cuts[1:]):
                if partial and not (folder/'src'/f'Mir{a}.antt').exists():continue
                if a in ranges:raise ValueError(f'duplicate batch {a}')
                ranges[a]=(b,verify(folder,a,b,key))
    cursor=0
    for a,(b,f) in sorted(ranges.items()):
        if a<cursor or (not partial and a!=cursor):raise ValueError(f'range mismatch {cursor} to {a}')
        cursor=b
    if not partial:
        for i,key in enumerate(order[7:],7):
            lane=next(n for n in reversed(lanes) if order.index(n)<=i)
            if not (out/'compiler-mir'/lane/(key+'.cuts.json')).exists():raise ValueError('missing '+key)
    print(len(ranges),'verified batches covering',sum(b-a for a,(b,_) in ranges.items()),'items',flush=True)
    return ranges

def assemble(ranges):
    src=stage/'src'
    src.mkdir(parents=True,exist_ok=True)
    names.stage,names.src=stage,src
    shutil.copyfile(out/'names/antt-project.json',stage/'antt-project.json')
    modules=['Crate_'+k for k in order]+['Every']
    for n in modules:shutil.copyfile(out/'names/src'/(n+'.antt'),src/(n+'.antt'))
    def expose(extra):
        write(src/'Lib.antt',''.join(f'pub mod {n}\n' for n in modules+extra))
    cuts=sorted(ranges)+[ranges[max(ranges)][0]]
    for n,t,expr in [('Main','ℕ','main_id'),('BuiltIn','List (List ℕ × ℕ)','built_in_traits'),('Definers','List (ℕ × ℕ)','definers')]:
        expose(['Step'+n])
        value=evaluate(n,t,expr+' Every',['Every'])
        if n=='Main':
            main=int(value)
            last=json.loads((out/'compiler-mir/engine/bootstrap.cuts.json').read_text())
            if not last[0]<=main<last[-1]:raise ValueError(f'invalid bootstrap main {main}')
    uses=['BuiltIn','Definers']
    statics=[]
    for a in cuts[:-1]:
        _,f=ranges[a]
        shutil.copyfile(f,src/f.name)
        uses.append(f.stem)
        statics.extend(re.findall(rb'of_static record \{id = (\d+)',f.read_bytes()))
    write(stage/'statics',''.join(s.decode()+'\n' for _,s in sorted(enumerate(statics,1),key=lambda pair:pair[0]*7919%10007)))
    define('Whole','Source',f'program_of (record {{ max_type_depth = DEFAULT_TYPE_DEPTH }}) BuiltIn Definers {main} (λ id. {tree(cuts,0,len(cuts)-1)})',uses)
    expose(uses+['Whole'])
    write(stage/'cuts.json',json.dumps(cuts))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--partial',action='store_true')
    args=parser.parse_args()
    ranges=collect(args.partial)
    if not args.partial:assemble(ranges)
