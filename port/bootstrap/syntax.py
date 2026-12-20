"""Native Windows stage-zero syntax batches for the real bootstrap dependency graph."""
from pathlib import Path
import subprocess as sp, re,json,os,hashlib,argparse,concurrent.futures as cf
root=Path(__file__).resolve().parents[1]
repo=root/'upstream/rattle'
work=root/'out/syntax'
antt=root/'out/target/release/antt.exe'
ref=repo/'reference/stage0'
def graph(target='compiler/cli/bootstrap'):
    seen={}
    def visit(label):
        if label in seen:return
        base=repo/label.split(':')[0]
        deps=[] if label=='library/core' else ['library/core']
        deps+=re.findall(r'^ *(?:deps = \[)?"//([^"]+)"',(base/'BUILD.bazel').read_text(encoding='utf8'),re.M)
        for dep in deps: visit(dep)
        roots=[p for p in (base/'src/lib.rt',base/'src/main.rt',repo/'build'/base.relative_to(repo)/'src/lib.rt') if p.is_file()]
        seen[label]=(roots,[re.split('[/:]',d)[-1] for d in deps])
    visit(target)
    return seen
def pieces(folder):
    for f in sorted(folder.rglob('*.rt'),key=lambda f:f.as_posix()):
        parts=[] if f.name in ('lib.rt','main.rt') and f.parent==folder else f.relative_to(folder).with_suffix('').parts
        if any(not re.fullmatch(r'[a-zA-Z0-9_]+',p) for p in parts):raise ValueError(f)
        buf=bytearray()
        for line in f.read_bytes().split(b'\n'):
            while len(line)>40000 and b'; pub const ' in line:
                idx=line.index(b'; pub const ')+1
                buf.extend(line[:idx]+b'\n')
                yield parts,bytes(buf)
                buf.clear()
                line=line[idx+1:]
            buf.extend(line+b'\n')
        yield parts,bytes(buf)
def batches(folder):
    batch=[];n=0
    for parts,b in pieces(folder):
        if n>=30000:yield batch;batch=[];n=0
        batch.append((parts,b));n+=len(b)
    if batch:yield batch
def encode(pair):
    parts,data=pair
    names=''.join('text "' + p + '" ∷ ' for p in parts)+'[]'
    block=', '.join('[ '+', '.join(map(str,data[i:i+64]))+' ]' for i in range(0,len(data),64))
    return '('+names+', joined [ '+block+' ])'
def parse(task):
    name,group=task
    d=work/name
    (d/'src').mkdir(parents=True,exist_ok=True)
    config=json.loads((root/'out/bootstrap/antt-project.json').read_text())
    config['name']='Build'
    config['mounts']['RattleStage0']=ref.as_posix()
    (d/'antt-project.json').write_text(json.dumps(config))
    source=(ref/'imports').read_text(encoding='utf8')+'\nabbrev pub value : Parsed\nvalue = parse_pieces [ '+', '.join(map(encode,group))+' ]\n'
    (d/'src/Lib.antt').write_text(source,encoding='utf8',newline='\n')
    out=d/'parsed.txt'
    with (d/'temp.txt').open('wb') as dst,(d/'error.log').open('wb') as log:
        r=sp.run([antt,'nf','--whole','--step-limit','400000000000','--process-memory','4GiB','src/Lib.antt','value'],stdout=dst,stderr=log,cwd=d,env=dict(os.environ,ANTT_NO_PROJECT_YAML='1',ANTT_CACHE_DIR=str(root/'out/dev-cache')))
    b=(d/'temp.txt').read_bytes()
    if r.returncode or not b.startswith(b'record {failures = [];'):
        raise RuntimeError((name,(d/'error.log').read_text(encoding='utf8')[:500],b[:200]))
    (d/'temp.txt').replace(out)
    return name,len(group),len(b)
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--crate',default='core')
    ap.add_argument('--limit',type=int)
    ap.add_argument('--jobs',type=int,default=2)
    args=ap.parse_args()
    g=graph()
    work.mkdir(exist_ok=True,parents=True)
    rows={re.split('[/:]',k)[-1]:([str(p) for p in ps],deps) for k,(ps,deps) in g.items()}
    (work/'graph.json').write_text(json.dumps(rows,indent=2))
    print(len(g),'crates. Missing roots:',[k for k,(ps,_) in rows.items() if not ps],flush=True)
    tasks=[(f'Syntax{i}_{k}',group) for k,(paths,_) in rows.items() if args.crate in ('all',k) and paths for i,group in enumerate(batches(Path(paths[0]).parent),100)]
    if not tasks:raise ValueError(args.crate)
    print(len(tasks),'batches',flush=True)
    with cf.ThreadPoolExecutor(args.jobs) as ex:
        for result in ex.map(parse,tasks[:args.limit]):print(*result,flush=True)


