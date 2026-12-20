"""Translate compiler crates incrementally as the native resolver emits them."""
import argparse, hashlib, json, re, shutil
import names
from names import root, work, define, write, evaluate

def build(first,stop):
    original=root/'out/names/src'
    stage=names.stage=root/'out/compiler-mir'/first
    src=names.src=stage/'src'
    src.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(original.parent/'antt-project.json',stage/'antt-project.json')
    graph=json.loads((work/'graph.json').read_text())
    order=list(graph)
    deps={}
    for key,(_,direct) in graph.items():
        deps[key]={key,'core'}.union(*(deps[d] for d in direct))
    hashes={}
    for key in order[order.index(first):order.index(stop) if stop else None]:
        uses=[]
        for d in order:
            if d not in deps[key]:continue
            n='Crate_'+d
            uses.append(n)
            if n not in hashes:
                data=(original/(n+'.antt')).read_bytes()
                if not data.endswith(b'}\n'):raise ValueError(n)
                hashes[n]=hashlib.sha256(data).hexdigest()
                (src/(n+'.antt')).write_bytes(data)
        every='(λ _. no_item)'
        for n in uses:every=f'(then_named {every} {n})'
        seen='Seen_'+key
        define(seen,'Items',f'items_of {every} Crate_{key}',uses)
        def step(n,t,body):
            write(src/'Lib.antt',''.join('pub mod '+m+'\n' for m in uses+[seen,'Step'+n]))
            return evaluate(n,t,body,[seen])
        with (src/('Crate_'+key+'.antt')).open(encoding='utf8') as f:
            start=int(re.search(r'failures = \[\]; count = (\d+)',f.read(4000))[1])
        ends=step('Ends_'+key,'List ℕ',f'batch_ends 30000 {seen}')
        cuts=[int(x) for x in re.findall(r'\d+',ends) if int(x)>=start]
        if len(cuts)<2 or cuts[0]!=start or cuts!=sorted(set(cuts)):raise ValueError((key,start,cuts[:3]))
        print(key,len(cuts)-1,'batches',flush=True)
        fingerprint=hashlib.sha256((names.header+every+str([hashes[n] for n in uses])).encode()).hexdigest()
        for a,b in zip(cuts,cuts[1:]):
            n=f'Mir{a}'
            receipt=stage/(n+'.json')
            f=src/(n+'.antt')
            if receipt.exists() and f.exists() and json.loads(receipt.read_text())==[a,b,fingerprint,hashlib.sha256(f.read_bytes()).hexdigest()]:continue
            step(n,'Translated',f'translate_batch {seen} {a} {b}')
            write(receipt,json.dumps([a,b,fingerprint,hashlib.sha256(f.read_bytes()).hexdigest()]))
        write(stage/(key+'.cuts.json'),json.dumps(cuts))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('first')
    p.add_argument('--stop')
    args=p.parse_args()
    build(args.first,args.stop)
