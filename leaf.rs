// Win64 bridge for a restricted two-u64 Rattle O3 leaf. No Linux runtime.
use std::{env,fs};
fn adapt(mut code:&[u8])->Result<Vec<u8>, &'static str>{
    // Windows volatile r10/r11 substitute for nonvolatile RDI/RSI.
    // No pushes, calls, memory, branches, relocations or unwind state.
    let mut out=vec![0x49,0x89,0xca, 0x49,0x89,0xd3];
    let mut have_rcx=false;
    while !code.is_empty(){
        match code {
            [0x48,0x33,0xf7,rest @ ..]=>{out.extend([0x4d,0x33,0xda]);code=rest;}
            [0x48,0x6b,0xce,k,rest @ ..]=>{out.extend([0x49,0x6b,0xcb,*k]);code=rest;have_rcx=true;}
            [0x48,0x03,0xf9,rest @ ..] if have_rcx=>{out.extend([0x49,0x01,0xca]);code=rest;}
            [0x48,0x8b,0xc7,0xc3]=>{out.extend([0x4c,0x89,0xd0,0xc3]);return Ok(out);}
            _=>return Err("unsupported instruction or incomplete return")
        }
    }
    Err("missing return")
}
fn object(code:&[u8])->Vec<u8>{
    let mut b=Vec::new();
    // AMD64 COFF header followed by a single aligned .text section.
    b.extend([0x64,0x86,1,0,0,0,0,0]);
    b.extend((60+code.len() as u32).to_le_bytes());
    b.extend([1,0,0,0,0,0,0,0]);
    b.extend(b".text\0\0\0");b.extend([0;8]);
    b.extend((code.len() as u32).to_le_bytes());b.extend(60u32.to_le_bytes());
    b.extend([0;12]);b.extend(0x60500020u32.to_le_bytes());
    b.extend(code);
    b.extend(b"blend\0\0\0");b.extend([0,0,0,0,1,0,0x20,0,2,0]);
    b.extend(4u32.to_le_bytes()); b
}
fn main()->Result<(),String>{
    let args:Vec<_>=env::args().collect();
    if args.len()!=3{return Err("usage: leaf-coff INPUT.bin OUTPUT.obj".into())}
    let raw=fs::read(&args[1]).map_err(|e|e.to_string())?;
    if raw.len()>4096{return Err("oversized leaf".into())}
    let body=adapt(&raw)?;
    fs::write(&args[2],object(&body)).map_err(|e|e.to_string())
}
#[test]
fn rejects_unknown_or_unsafe(){
    for v in [&[][..],&[0xe8,0,0,0,0],&[0x48,3,0xf9],&[0x48,0x8b,0xc7,0xc3,0x90],&[0x48,0x6b,0xce]]{
        assert!(adapt(v).is_err());
    }
}
