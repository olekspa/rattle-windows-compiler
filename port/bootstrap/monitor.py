"""Monitor the current Windows bootstrap and start the next verified stages."""
import time
from pathlib import Path
from compiler_whole import out,order,lanes,collect,assemble


def status():
    resolved=sum((out/'names/src'/('Crate_'+k+'.antt')).exists() for k in order)
    complete=sum(len(list((out/'compiler-mir'/lane).glob('*.cuts.json'))) for lane in lanes)
    translated=sum(len(list((out/'compiler-mir'/lane).glob('Mir[0-9]*.json'))) for lane in lanes)
    return resolved,complete,translated

def monitor():
    previous=None
    logs=[out/f'{name}.log' for name in ['compiler-names2','compiler-mir-a','compiler-mir-b','compiler-mir-c','compiler-mir-d','compiler-mir-e']]
    while True:
        for log in logs:
            if 'Traceback (most recent call last)' in log.read_text(encoding='utf8',errors='replace'):
                raise RuntimeError(f'bootstrap worker failed: {log}')
        current=status()
        if current!=previous:
            print(time.strftime('%Y-%m-%d %H:%M:%S'), 'named %d/76, translated %d/69, compiler batches %d'%current,flush=True)
            previous=current
        if current[:2]==(len(order),len(order)-7) and (out/'names/src/Every.antt').exists():break
        time.sleep(30)
    from survey import run
    assemble(collect(False))
    run(False)

if __name__=='__main__':monitor()
