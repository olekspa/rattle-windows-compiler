"""Translate named Rattle items to MIR via upstream RattleStage0 in Windows AnTT."""
from names import *
import bisect, names, shutil
import sys
bob='--blender' in sys.argv
if bob:
    work=root/'out/blender'
    src=work/'names/src'
oldsrc=src
stage=names.stage=root/'out/bob/mir-deps' if '--dependencies' in sys.argv else (work if bob else root/'out')/'mir'
src=names.src=stage/'src'
src.mkdir(parents=True,exist_ok=True)
shutil.copyfile(oldsrc.parent/'antt-project.json',stage/'antt-project.json')
def call(name,ty,expr,uses):
    write(src/'Lib.antt',''.join('pub mod '+m+'\n' for m in sorted({f.stem for f in src.glob('*.antt') if f.stem.startswith(('Seen_','Crate_'))} | set(uses+['Step'+name]))))
    return evaluate(name,ty,expr,uses)
def run(limit,number,size,first):
    rows=list(json.loads((work/'graph.json').read_text()).items())[:limit]
    order=['Crate_'+k for k,_ in rows]
    starts=[]; deps={}
    for k,(_,direct) in rows:
        n='Crate_'+k
        shutil.copyfile(oldsrc/(n+'.antt'),src/(n+'.antt'))
        with open(src/(n+'.antt'),encoding='utf8') as f:
            f.seek(0)
            head=f.read(4000)
        found=re.search(r'value = record \{failures = \[\]; count = (\d+)',head)
        if not found:raise ValueError(n)
        starts.append(int(found[1]))
        deps[k]={'Crate_core',n}.union(*(deps[x] for x in direct))
        uses=[d for d in order if d in deps[k]]
        every='(λ _. no_item)'
        for u in uses:every=f'(then_named {every} {u})'
        define('Seen_'+k,'Items',f'items_of {every} {n}',uses)
    if starts!=sorted(starts):raise ValueError('unordered crates')
    every='(λ _. no_item)'
    for n in order: every=f'(then_named {every} {n})'
    define('Every','Items',f'items_of {every} {order[-1]}',order)
    last='Every'
    cuts=[0]+[int(x) for x in re.findall('[0-9]+',call('Ends','List ℕ',f'batch_ends {size} {last}',[last]))]
    if cuts!=sorted(set(cuts)) or len(cuts)<2:raise ValueError('invalid MIR boundaries')
    print(len(cuts)-1,'MIR batches',flush=True)
    offset=starts[order.index('Crate_'+first)] if first else 0
    if offset not in cuts:raise ValueError('missing crate boundary')
    write(stage/'cuts.json',json.dumps(cuts))
    for a,b in list(zip(cuts,cuts[1:]))[cuts.index(offset):][:number]:
        k=rows[bisect.bisect_right(starts,a)-1][0]
        name='Seen_'+k
        result=call(f'Mir{a}','Translated',f'translate_batch {name} {a} {b}',[name])
        if 'skipped = []' not in result:print('Review skipped entries',a,flush=True)
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--crates',type=int,default=9 if bob else 1)
    ap.add_argument('--batches',type=int,default=1)
    ap.add_argument('--dependencies',action='store_true',help='Build the standard library in an isolated directory')
    ap.add_argument('--blender',action='store_true')
    ap.add_argument('--size',type=int,default=6000)
    ap.add_argument('--first')
    args=ap.parse_args()
    run(7 if args.dependencies else args.crates,args.batches,args.size,args.first)

