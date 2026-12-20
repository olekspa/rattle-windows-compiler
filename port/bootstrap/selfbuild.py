"""Build a native baseline compiler and require byte-identical self-reproduction."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
from .stages import graph
from .pe_link import emit, resolve
from .rt_object import read_object

PORT = Path(__file__).resolve().parents[1]

def finish(folder, compiler, filename='rattle.exe'):
    repo = PORT / 'upstream/rattle'
    crates = graph.load(repo, repo / 'build')
    # Keep the original Windows link order without relying on OS locale.
    # In these ASCII crate filenames underscore precedes the suffix dot.
    paths = sorted((folder / (c.name + '.object') for c in crates.values()),
                   key=lambda p: p.name.replace('_', '!'))
    # The shim source is itself an output of this generation. Never invoke a
    # previous compiler to generate it while linking the fixed-point build.
    source = (folder / 'antt.shims').read_bytes()
    objects = tuple(read_object(p) for p in paths)
    program = resolve(objects, 'rattle', shim_source=source)
    if not program.foreign:
        raise ValueError('AnTT facade missing')
    print(len(paths), 'objects,', len(program.foreign.shims), 'AnTT imports', flush=True)
    image = emit(program)
    exe = folder / filename
    with exe.open('xb') as f:
        f.write(image.data)
    run = subprocess.run([exe],cwd=folder,capture_output=True,timeout=30)
    if run.returncode not in (1,2) or b'usage: rattle STEP' not in run.stderr+run.stdout:
        raise ValueError(('invalid native CLI',run.returncode,run.stderr[:200]))
    print(exe, hashlib.sha256(image.data).hexdigest(), flush=True)
    if exe.read_bytes() != compiler.read_bytes():
        raise ValueError('compiler executable differs from its parent')
    print('Native baseline compiler reproduced byte for byte')

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('compiler',type=Path)
    parser.add_argument('folder',type=Path)
    args = parser.parse_args()
    compiler,folder = args.compiler.resolve(),args.folder.resolve()
    if folder.exists():
        raise FileExistsError(folder)
    subprocess.run([sys.executable,'-B','-u','-X','utf8','-m','bootstrap.stage2_inputs',
                    '--compiler',compiler,'--folder',folder],cwd=PORT,check=True)
    finish(folder,compiler)

if __name__=='__main__':
    main()
