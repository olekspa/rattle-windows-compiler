"""Generate bootstrap inputs on Windows. Mirrors upstream bootstrap/steps.sh."""
from syntax import repo,root,graph,antt
import hashlib,subprocess,re,os
def write(rel,data):
    f=repo/'build'/rel
    f.parent.mkdir(parents=True,exist_ok=True)
    f.write_bytes(data)
def digest(b):return hashlib.sha256(b).hexdigest()
def logic():
    modules={}
    for row in (repo/'logic/linux/table/model.lock').read_text().splitlines():
        h,path=row.split()
        b=(repo.parent/'x86-model'/path).read_bytes()
        if b.startswith(b'-- Copyright '):
            for line in b.splitlines(True):
                if not line.startswith(b'--'):break
                b=b[len(line):]
                if line.startswith((b'-- SPDX-License-Identifier: ',b'-- Modified by ')):break
        if digest(b)!=h: raise ValueError(path)
        name=path.split('/',3)[3]
        modules[name]=re.sub(rb'\bX86(?:User)?\.([A-Z])',rb'RattleCallTable.\1',b)
    for name in list(modules):
        prefix=''
        for part in name[:-5].split('/'):
            if prefix[:-1]+'.antt' not in modules:
                line=f'pub mod {part}\n'.encode()
                key=prefix+'Lib.antt'
                if line not in modules.get(key,b'').splitlines(True):modules[key]=modules.get(key,b'')+line
            prefix+=part+'/'
    for name,b in modules.items():write('call-table/src/'+name,b)
    build=(repo/'bazel/BUILD.bazel').read_text()
    for block in re.findall(r'name = "(?:compiler|stated)_logic",.*?^\)',build,re.M|re.S):
        for label,name in re.findall(r'"//([^"]+)": "([^"]+)",',block):
            folder={'antt:std':'antt/lib','antt:native':'antt/lib/native','antt:reals':'antt/lib/reals','logic/linux/table':'build/call-table'}.get(label,label.replace('antt:','antt/port/'))
            src=repo/folder/'src'
            files=sorted(p.relative_to(src).as_posix() for p in src.rglob('*.antt'))
            if not files:raise ValueError(src)
            data=b''.join((src/f).read_bytes()+b'\0' for f in files)
            yield ' '.join([name,digest(len(data).to_bytes(8,'little')+data),*files])+'\n'
if __name__=='__main__':
    path='compiler/backend/abi/tables/'
    table=subprocess.check_output([antt,'nf','--whole','--no-cache',repo/path/'assembly/src/Print.antt','text'],env=dict(os.environ,ANTT_NO_PROJECT_YAML='1'))
    if not table.startswith(b'"pub const COUNT:'):raise ValueError('unexpected assembly table')
    write(path+'listings/src/lib.rt',(repo/path/'listings/line.rt').read_bytes()+table.replace(b'"',b'').replace(b'\r\n',b'\n'))
    libraries=list(logic())
    if not libraries:raise ValueError('no logic inputs')
    write('compiler/proving/logic-hashes/src/lib.rt',('#![dialect(Rust)]\npub const HASHES: &str = "'+''.join(libraries)+'";\n').encode())
    rows=[]
    for label,(files,_) in graph('compiler/cli/rattle').items():
        if 'cli/source-hash' in label:continue
        if len(files)!=1:raise ValueError((label,files))
        for p in files[0].parent.rglob('*.rt'):
            rows.append(digest(p.read_bytes())+'  '+p.relative_to(repo).as_posix().removeprefix('build/')+'\n')
    stamp=digest(''.join(sorted(rows)).encode())[:16]
    write('compiler/cli/source-hash/src/lib.rt',f'#![dialect(Rust)]\npub const HASH: &[u8] = b"{stamp}";\n'.encode())
    print(len(libraries),'logic libraries,',len(rows),'sources, stamp',stamp)
