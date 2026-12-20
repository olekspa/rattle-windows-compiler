"""Exercise release code generation without fallback, including a crate boundary."""
from pathlib import Path
import argparse
import subprocess
import tempfile

from .pe_link import link_files

PORT = Path(__file__).resolve().parents[1]

def check(compiler):
    compiler = compiler.resolve()
    with tempfile.TemporaryDirectory(dir=PORT/'out') as tmp:
        folder = Path(tmp)
        def run(action, crate, *args):
            subprocess.run([compiler, action, '--crate-name', crate, '--output',
                            f'{crate}.{action}', *args], cwd=folder, check=True, timeout=90)

        def release(name, expected, *inputs):
            run('object', name, '-O3', '--whole-program', '--no-fallback', *inputs)
            exe = folder / (name+'.exe')
            exe.write_bytes(link_files([folder/(name+'.object')], name).data)
            result = subprocess.run([exe], cwd=folder, timeout=30)
            if result.returncode != expected:
                raise ValueError((name, result.returncode, expected))
            print(name, 'returned', expected)

        run('bodies', 'calls', '../../tests/calls.rt')
        release('calls', 42, 'calls.bodies')
        for action in ('bodies', 'interface', 'codegen-interface'):
            run(action, 'helper', '../../tests/multi/helper/lib.rt')
        run('bodies', 'app', '--interface', 'helper.interface',
            '--codegen-interface', 'helper.codegen-interface', '../../tests/multi/app/main.rt')
        release('app', 73, 'app.bodies', 'helper.bodies')

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('compiler',type=Path)
    check(parser.parse_args().compiler)
