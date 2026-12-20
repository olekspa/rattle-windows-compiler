"""Resume verified batches, audit every runtime edge, then encode and test the native CLI."""
from pathlib import Path
import subprocess
import sys

def run():
    root = Path(__file__).resolve().parents[1]
    for step in ('reachable', 'join_survey', 'emit_compiler', 'link_native'):
        print('Starting', step, flush=True)
        subprocess.run([sys.executable, '-B', '-u', '-X', 'utf8',
                        root/'bootstrap'/(step+'.py')], cwd=root, check=True)
    print('Stage 1 startup passed', flush=True)

if __name__ == '__main__':
    run()
