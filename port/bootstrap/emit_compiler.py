"""Encode verified native compiler survey results as Windows COFF blocks."""
import struct,argparse,hashlib,json,re,subprocess
import names,win_emit,win_layout
from names import define,evaluate,write
from win_emit import out,reach,project,expose
from bridges import calls
from runtime_ids import runtime_ids

def special(piece):
    kind=piece.pe_kind
    if kind==5:
        key=int(re.fullmatch(r'routine_item \(R\.SystemCall (\d+)\)',piece.item)[1])
        if runtime_ids().get(key) not in calls:raise ValueError('unbound '+piece.item)
        return [5,piece.offset,5,0,key,0,0,0,0]
    if kind in (4,6,7):
        return [kind,piece.offset,piece.size,0]+[0]*piece.size
    return None

_normal_block=re.compile(r'(?:std\.Option\.)?some \(((?:[0-9]+ ∷ )*)\[\]\) ∷ ')

def decode(text,pieces):
    pos=0
    # Require exactly one normal form per requested item. Never substitute a stub.
    for piece in pieces:
        m=_normal_block.match(text,pos)
        if not m:raise ValueError(('unencodable item',piece.item[:180],text[pos:pos+100]))
        nums=list(map(int,m[1].split(' ∷ ')[:-1]))
        pos=m.end()
        if len(nums)<4:raise ValueError('short block header')
        kind,start,size,count=nums[:4]
        if (start,size,count)!=(piece.offset,piece.size,3*piece.pointer_count) or len(nums)!=4+size+count:
            raise ValueError(('layout mismatch',piece,nums[:4]))
        if kind!=piece.pe_kind and not(kind in (2,3) and piece.pe_kind in (2,3)):
            raise ValueError(('bad kind',kind,piece))
        yield nums
    if len(text)!=pos+2 or not text.startswith('[]',pos):raise ValueError('trailing normal form '+text[pos:pos+60])

def pack(stream,block):
    kind,start,size,count=block[:4]
    if len(block)!=4+size+count:raise ValueError('incorrect block length')
    stream.write(struct.pack('<4Q',kind,start,size,count))
    if kind==5:
        if size!=5 or any(block[5:]):raise ValueError('bad system call')
        stream.write(struct.pack('<Q',block[4]))
    else:
        stream.write(bytes(block[4:4+size]))
        if count:stream.write(struct.pack(f'<{count}Q',*block[4+size:]))

def process(stage,layout,main_only=False,probe_items=None,precompute=None):
    modules=project(stage)
    if not (main_only or probe_items):
        from win_float import install
        modules+=install(stage)
    names.header+='from RattleMini.Linker.Directory use hash, search_entries\n'
    define('Addresses','Places',layout.places_term)
    modules+=['Addresses']
    active=[p for p in layout.items if p.item==layout.main_item] if main_only else list(layout.items)
    if not active:raise ValueError('missing entry')
    fingerprint=hashlib.sha256()
    for f in sorted(names.src.glob('*.antt')):
        if f.stem in modules:fingerprint.update(hashlib.sha256(f.read_bytes()).digest())
    fingerprint.update(hashlib.sha256(names.antt.read_bytes()).digest())
    identity=fingerprint.hexdigest()
    groups=[[active[0]]] if main_only else [b.pieces for b in layout.batches]
    if probe_items:groups=[[p for p in active if p.item in probe_items]]
    blocks=[]
    partial=stage/'image.blocks.partial'
    previous=1<<31
    if not (probe_items or main_only):
        with partial.open('wb') as f:f.write(struct.pack('<2Q',0x314b4c4257545252,len(layout.items)))
    indices=range(len(groups))
    if precompute:
        # Independent AnTT project, same input fingerprint. Stay clear of
        # the forward producer and publish only validated, complete receipts.
        indices=reversed(indices)
    for i in indices:
        if precompute and (i<8 or (precompute/'src'/f'StepCode{i-8}.antt').exists()):
            return
        group=groups[i]
        n=f'Code{i}'
        uses=['Whole','Addresses']
        regular=[p for p in group if p.pe_kind not in (4,5,6,7)]
        fresh=False
        if regular:
            expr='[ '+', '.join(f'encode Whole Addresses ({p.item}) {p.offset}' for p in regular)+' ]'
            expose(modules+['Step'+n])
            result=(precompute or stage)/(n+'.nf')
            receipt=(precompute or stage)/(n+'.sha256')
            key=hashlib.sha256((identity+expr+names.header).encode()).hexdigest()
            if result.exists() and receipt.exists() and receipt.read_text()==key+hashlib.sha256(result.read_bytes()).hexdigest():
                value=result.read_text(encoding='utf8')
            else:
                value=evaluate(n,'List (Option (List ℕ))',expr,uses)
                fresh=True
            normal=iter(decode(value,regular))
        for piece in group:
            data=special(piece)
            if data is None:data=next(normal)
            blocks.append(data)
        if regular and next(normal,None) is not None:raise ValueError('unexpected extra block')
        if fresh:
            if precompute and (precompute/'src'/('Step'+n+'.antt')).exists():
                return
            write(result,value)
            write(receipt,key+hashlib.sha256(result.read_bytes()).hexdigest())
        if precompute:continue
        if not (probe_items or main_only):
            with partial.open('ab') as f:
                for block in blocks:
                    if block[1]>=previous:raise ValueError('unordered blocks')
                    previous=block[1]
                    pack(f,block)
            blocks.clear()
    if precompute:return
    if probe_items:
        if len(blocks)!=len(probe_items):raise ValueError('incomplete probe')
        print('Verified',len(blocks),'reachable blocks,',sum(b[2] for b in blocks),'bytes')
        return blocks
    if main_only:
        print('Directory-based entry',len(blocks[0])-4,'bytes')
        return bytes(blocks[0][4:])
    partial.replace(stage/'image.blocks')
    subprocess.run([out/'coff.exe','--blocks'],cwd=stage,check=True)

def entry_test():
    # Derive both hashes from real survey output. The second address is provisional.
    rows=[(reach/f'Survey{i}.lines').read_text(encoding='utf8').splitlines()[0] for i in (1,2)]
    layout=win_layout.plan(rows,['routine_item R.Overflow'],main_item=(reach/'SurveyMain.lines').read_text().strip().removeprefix('needs '))
    actual=process(out/'compiler-directory-test',layout,True)
    if actual!=(out/'compiler-encode-test/entry.bin').read_bytes():raise ValueError('entry encoding changed')
    print('Both entry encoders agree')
def batch_test():
    # The first three waves call only items already listed by wave four.
    rows=[]
    runtime=set()
    selected=set()
    for i in range(1,5):
        for line in (reach/f'Survey{i}.lines').read_text(encoding='utf8').splitlines():
            if line.startswith('runtime '):runtime.add(line[8:])
            elif not line.startswith('needs '):
                rows.append(line)
                if i<=3:selected.add(line.split(' ',5)[5])
    layout=win_layout.plan(rows,sorted(runtime),main_item=reach/'SurveyMain.lines')
    process(out/'compiler-batch-test',layout,probe_items=selected)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--entry-test',action='store_true')
    p.add_argument('--batch-test',action='store_true')
    args=p.parse_args()
    if args.entry_test:entry_test()
    elif args.batch_test:batch_test()
    else:
        from repair import repair,stage
        repair()
        layout=win_layout.plan(stage/'items',stage/'runtime-required',main_item=reach/'SurveyMain.lines')
        print(len(layout.items),'pieces in',len(layout.batches),'batches',flush=True)
        process(out/'compiler-native',layout)
