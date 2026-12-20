"""Compare MIR omissions with upstream stage0.sh's path and multiplicity rule."""
import re,collections,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
def audit(folder):
    seen=collections.Counter()
    files=list(folder.glob('Mir[0-9]*.antt'))
    if not files:raise ValueError('no MIR output')
    total=0
    for f in files:
        s=f.read_text(encoding='utf8').split('skipped = ',1)[1].split('; definitions =',1)[0]
        if s=='[]':continue
        for row in re.split(r'\(\d+, ',s)[1:]:
            raw,reason=row.split('[],',1)
            path=bytes(map(int,re.findall('[0-9]+',raw))).decode()
            message=reason.split('"')[1] if '"' in reason else 'out of fuel'
            total+=1
            if message=='its header is refused' or not re.search(r'::_*[a-z][A-Za-z0-9_]*$',path):
                seen[path+': '+message]+=1
    expected=collections.Counter((root/'upstream/rattle/bootstrap/skipped').read_text(encoding='utf8').splitlines())
    print(len(files),'batches,',total,'skips,',seen.total(),'subject to upstream allowlist')
    if seen-expected:raise ValueError((seen-expected).most_common(8))
if __name__=='__main__':audit(root/'out/mir/src')
