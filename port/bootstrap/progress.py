"""Read-only native bootstrap progress. Counts only complete, parseable chunks."""
from collections import Counter
from pathlib import Path
import hashlib,json,re
from monitor import status,out
from runtime_ids import runtime_ids
from bridges import calls

def inventory(stage,checked):
    ids=runtime_ids()
    counts=Counter()
    required=set()
    entries={}
    requests=set()
    for file in stage.glob('Survey[0-9]*.lines'):
        data=file.read_bytes()
        if not data.endswith(b'\n'):continue
        if checked:
            receipt=file.with_suffix('.receipt')
            if not receipt.exists() or not receipt.read_text().endswith(hashlib.sha256(data).hexdigest()):continue
        counts['batches']+=1
        for row in data.decode().splitlines():
            if row.startswith('needs '):
                requests.add(row[6:])
            elif row.startswith('runtime '):
                label=row[8:]
                match=re.fullmatch(r'routine_item \(R.SystemCall (\d+)\)',label)
                if match:label=ids.get(int(match[1]),label)
                required.add(label)
            elif row:
                kind,key,size,align,refs,item=row.split(' ',5)
                if entries.setdefault(key,item)!=item:raise ValueError('item hash collision '+key)
                counts[kind]+=1
    counts['distinct']=len(entries)
    counts['known_pending']=len(requests-set(entries.values()))
    counts['runtime']=sorted(required)
    standard={'static_item 2001'}|{'routine_item R.'+s for s in ('Overflow','Panic','MapPages','RemapPages','UnmapPages','Wait','Wake','Spawn')}
    counts['unbound']=sorted(required-standard-set(calls))
    return dict(counts)

def native_status():
    stage=out/'compiler-native'
    # Only count complete outputs with matching receipts. A cached encoding
    # may be reused only after emit_compiler also validates its input hash.
    complete=0
    for receipt in stage.glob('Code[0-9]*.sha256'):
        result=receipt.with_suffix('.nf')
        if result.is_file() and receipt.read_text().endswith(hashlib.sha256(result.read_bytes()).hexdigest()):
            complete+=1
    result={'cached_batches':complete}
    for name in ('image.blocks.partial','image.blocks','program.obj','rattle-bootstrap.exe'):
        path=stage/name
        if path.is_file():result[name]=path.stat().st_size
    for name in ('reachable2.err','join.err','native.err','native.log'):
        path=out/name
        if path.is_file() and path.stat().st_size:
            with path.open('rb') as stream:
                stream.seek(max(0,path.stat().st_size-1024))
                result[name]=stream.read().decode('utf8','replace').strip().rsplit('\n',1)[-1][:180]
    return result

if __name__=='__main__':
    named,translated,batches=status()
    print(json.dumps(dict(named=named,translated=translated,compiler_batches=batches,
        reachable=inventory(out/'compiler-reachable',True),full=inventory(out/'compiler-whole',False),native=native_status()),indent=2))
