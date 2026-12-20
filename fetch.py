import tomllib,requests,hashlib,concurrent.futures,pathlib,subprocess
manifest=pathlib.Path('manifest.tmp')
if not manifest.exists():
 manifest.write_bytes(requests.get('https://static.rust-lang.org/dist/2026-08-15/channel-rust-nightly.toml',timeout=60).content)
if hashlib.sha256(manifest.read_bytes()).hexdigest()!='0eee8c54cacbb2a6d8867a9dc9e9cafe936dd45bb6e2f36c8aa3e25b4ddafc38':
 raise RuntimeError('unexpected nightly manifest')
m=tomllib.loads(pathlib.Path('manifest.tmp').read_text())
def get(k):
 a=m['pkg'][k]['target']['x86_64-pc-windows-msvc']
 f=pathlib.Path(k+'.tar.xz')
 if not f.exists():f.write_bytes(requests.get(a['xz_url'],timeout=120).content)
 print(k,f.stat().st_size,flush=True)
 assert hashlib.sha256(f.read_bytes()).hexdigest()==a['xz_hash']
 subprocess.run(['tar','-xf',str(f),'-C','tool','--strip-components','2',k+'-nightly-x86_64-pc-windows-msvc/'+(k+'-x86_64-pc-windows-msvc' if k=='rust-std' else k)],check=True)
pathlib.Path('tool').mkdir(exist_ok=True)
with concurrent.futures.ThreadPoolExecutor(3) as e:list(e.map(get,['rustc','rust-std','cargo']))
