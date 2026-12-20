"""Join the complete static scan to the entry-point closure without rescanning it."""
from pathlib import Path
import hashlib,time
from names import root,write
from bridges import calls
from runtime_ids import runtime_ids
out=root/'out'
full=out/'compiler-whole'
reach=out/'compiler-reachable'

def read(stage,checked=False):
    rows={}
    needs=set()
    runtime=set()
    for f in stage.glob('Survey[0-9]*.lines'):
        data=f.read_bytes()
        if checked:
            r=f.with_suffix('.receipt')
            if not r.exists() or not r.read_text().endswith(hashlib.sha256(data).hexdigest()):continue
        if not data.endswith(b'\n'):continue
        for s in data.decode().splitlines():
            if s.startswith('needs '):needs.add(s[6:])
            elif s.startswith('runtime '):runtime.add(s[8:])
            elif s:
                item=s.split(' ',5)[5]
                if rows.setdefault(item,s)!=s:raise ValueError('conflicting rows')
    return rows,needs,runtime

def join(check_only=False):
    for f in ['cuts.json','src/Whole.antt','src/Definers.antt','src/BuiltIn.antt']:
        if (full/f).read_bytes()!=(reach/f).read_bytes():raise ValueError(f)
    rows,needs,runtime=read(full)
    needs.add((full/'SurveyMain.lines').read_text().strip().removeprefix('needs '))
    needs.update('static_item '+s for s in (full/'statics').read_text().splitlines())
    reachable,more,calls_found=read(reach,True)
    for item,line in reachable.items():
        if rows.setdefault(item,line)!=line:raise ValueError(item[:90])
    if needs-rows.keys():raise ValueError(('uncovered static dependencies',len(needs-rows.keys())))
    print(len(rows),'combined entries;',len(more-rows.keys()),'remaining reachable requests',flush=True)
    if check_only:return
    if more-rows.keys():raise ValueError('incomplete reachability')
    runtime.update(calls_found)
    ordered=sorted(rows.values(),key=lambda s:int(s.split()[1]))
    if len({s.split()[1] for s in ordered})!=len(ordered):raise ValueError('hash collision')
    invalid=[s for s in ordered if s.startswith(('stub ','missing '))]
    write(full/'items',''.join(s+'\n' for s in ordered))
    write(full/'unavailable',''.join(s+'\n' for s in invalid))
    write(full/'runtime-required',''.join(s+'\n' for s in sorted(runtime)))
    supported={'static_item 2001'}|{'routine_item R.'+n for n in ('Overflow','Panic','MapPages','UnmapPages','RemapPages','Wait','Wake','Spawn')}
    supported.update(f'routine_item (R.SystemCall {i})' for i,n in runtime_ids().items() if n in calls)
    missing=runtime-supported
    write(full/'runtime-unbound',''.join(s+'\n' for s in sorted(missing)))
    if missing or invalid:raise ValueError((sorted(missing),len(invalid)))
    print('Complete runtime and static dependency closure verified')
if __name__=='__main__':
    import sys
    if '--wait' in sys.argv:
        while not (reach/'runtime-unbound').exists():
            if (out/'reachable2.err').stat().st_size:raise RuntimeError('check reachable2.err')
            time.sleep(20)
    join('--check' in sys.argv)
