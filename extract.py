import struct,sys,pathlib
b=pathlib.Path(sys.argv[1]).read_bytes()
assert b[:6]==b'\x7fELF\x02\x01' and struct.unpack_from('<H',b,18)[0]==62
off=struct.unpack_from('<Q',b,40)[0]
stride,n=struct.unpack_from('<HH',b,58)
sections=[struct.unpack_from('<IIQQQQIIQQ',b,off+i*stride) for i in range(n)]
matches=[]
for sec in sections:
    if sec[1]!=2:continue
    names=sections[sec[6]][4]
    for i in range(sec[4],sec[4]+sec[5],sec[9]):
        name,info,_,idx,addr,size=struct.unpack_from('<IBBHQQ',b,i)
        if b[names+name:].split(b'\0',1)[0]!=b'probe::blend':continue
        s=sections[idx]
        assert s[2]&4 and 0<size<=4096 and 0<=addr-s[3]<=s[5]-size
        start=s[4]+addr-s[3]
        matches.append(b[start:start+size])
if len(matches)!=1:raise ValueError('expected one probe::blend symbol')
pathlib.Path('leaf.bin').write_bytes(matches[0])
