"""Survey reachable compiler dependencies separately from the all-statics audit."""
from pathlib import Path
import hashlib,json,shutil
import survey
from names import root
source=root/'out/compiler-whole'
stage=root/'out/compiler-reachable'
def prepare():
    (stage/'src').mkdir(exist_ok=True,parents=True)
    cuts=json.loads((source/'cuts.json').read_text())
    fingerprint=hashlib.sha256()
    for rel in ['antt-project.json','cuts.json','src/Whole.antt','src/Definers.antt','src/BuiltIn.antt']+[f'src/Mir{i}.antt' for i in cuts[:-1]]:
        data=(source/rel).read_bytes()
        fingerprint.update(hashlib.sha256(data).digest())
        if not (stage/rel).exists() or (stage/rel).read_bytes()!=data:(stage/rel).write_bytes(data)
    (stage/'statics').write_bytes(b'')
    survey.whole=stage
    return fingerprint.hexdigest()

if __name__=='__main__':
    graph=prepare()
    survey.run(False,graph,jobs=2)
