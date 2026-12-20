"""Build native stage-two inputs independently of the upstream ELF linker."""
import argparse, shutil, dataclasses
from pathlib import Path
from .stages import artifacts, graph, plan, runner

root=Path(__file__).resolve().parents[1]
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--compiler',type=Path,default=root/'out/compiler-native/rattle-bootstrap.exe')
    parser.add_argument('--folder',type=Path,default=root/'out/stage2-inputs')
    parser.add_argument('--dry-run',action='store_true')
    parser.add_argument('--resume',action='store_true')
    args=parser.parse_args()
    repo=root/'upstream/rattle'
    crates=graph.load(repo,repo/'build')
    folder=args.folder.resolve()
    compiler=args.compiler.resolve()
    # Correct only the two known duplicated attributes in build-local copies.
    for name,rel,attribute,signature in [
        ('types','well_formed/view.rt',b'#[inline]\n',b'pub(super) fn id_in('),
        ('flat','sweep/sets.rt',b'    #[inline(always)]\n',b'    pub fn has('),
    ]:
        label,= [k for k,c in crates.items() if c.name==name]
        crate=crates[label]
        old=(crate.root.parent/rel).read_bytes()
        marker=attribute*2+signature
        if marker in old:
            overlay=folder.parent/(folder.name+'-sources')/name
            if not args.dry_run:
                shutil.copytree(crate.root.parent,overlay,dirs_exist_ok=True)
                (overlay/rel).write_bytes(old.replace(marker,attribute+signature,1))
            crates[label]=dataclasses.replace(crate,root=overlay/crate.root.name)
    steps=plan.commands(crates,2,folder,compiler,folder/'image.exe',folder/'profile')
    if steps[-1].argv[1]!='link':raise ValueError('unexpected stage plan')
    steps=steps[:-1]
    for step in steps:step.check_length()
    print(len(crates),'crates,',len(steps),'commands before linking',flush=True)
    if args.dry_run:
        print(steps[0].argv)
        return
    artifacts.executable(compiler)
    folder.mkdir(parents=True,exist_ok=args.resume)
    prefix=args.resume
    for i,step in enumerate(steps,1):
        if prefix and step.output.exists():
            runner.require_output(step.output)
            if step.output.stat().st_mtime_ns < compiler.stat().st_mtime_ns:
                raise ValueError('output predates compiler')
            continue
        prefix=False
        print(i,step.output.name,flush=True)
        runner.run(step,folder)

if __name__=='__main__':main()
