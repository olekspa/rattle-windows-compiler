use std::{
    env,
    fmt::Write,
    fs, io,
    path::{Path, PathBuf},
    process::Command,
};
struct Work(PathBuf);
impl Drop for Work {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn ident(name: &str) -> io::Result<String> {
    if name.is_empty() || !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') {
        return Err(io::Error::other(format!(
            "invalid module or crate name: {name}"
        )));
    }
    Ok(format!("text \"{name}\""))
}
fn unit(name: &str, path: &Path, deps: &[&str], tree: bool) -> io::Result<String> {
    let mut files = vec![path.to_owned()];
    let base = path.parent().ok_or(io::Error::other("invalid root"))?;
    if tree {
        let mut dirs = vec![if base.as_os_str().is_empty() {
            PathBuf::from(".")
        } else {
            base.to_owned()
        }];
        while let Some(dir) = dirs.pop() {
            for ent in fs::read_dir(dir)? {
                let ent = ent?;
                let ty = ent.file_type()?;
                if ty.is_dir() {
                    dirs.push(ent.path())
                } else if ty.is_file()
                    && ent.path() != path
                    && ent.path().extension().is_some_and(|s| s == "rt")
                {
                    files.push(ent.path())
                }
            }
        }
        files[1..].sort();
    }
    let mut entries = Vec::new();
    for f in files {
        let mut parts = Vec::new();
        if f != path {
            for component in f.strip_prefix(base).unwrap().with_extension("").iter() {
                parts.push(ident(
                    component
                        .to_str()
                        .ok_or(io::Error::other("non-Unicode name"))?,
                )?);
            }
        }
        let mut bytes = String::new();
        for (i, x) in fs::read(f)?.iter().enumerate() {
            if i != 0 {
                bytes.push_str(", ")
            }
            write!(bytes, "{x}").unwrap()
        }
        entries.push(format!("([ {} ], [ {bytes} ])", parts.join(", ")));
    }
    let deps = deps
        .iter()
        .map(|s| ident(s))
        .collect::<io::Result<Vec<_>>>()?;
    Ok(format!(
        "record {{ name = {}; dependencies = [ {} ]; files = [ {} ] }}",
        ident(name)?,
        deps.join(", "),
        entries.join(", ")
    ))
}
fn sources(file: &Path) -> io::Result<String> {
    let mut units = Vec::new();
    if file.extension().is_some_and(|s| s == "crates") {
        for line in fs::read_to_string(file)?
            .lines()
            .map(str::trim)
            .filter(|l| !l.is_empty() && !l.starts_with('#'))
        {
            let mut row = line.split_whitespace();
            let name = row.next().unwrap();
            let path = file
                .parent()
                .unwrap()
                .join(row.next().ok_or(io::Error::other("missing crate path"))?);
            if units.is_empty() && name != "core" {
                return Err(io::Error::other("manifest must start with core"));
            }
            units.push(unit(
                name,
                &path.canonicalize()?,
                &row.collect::<Vec<_>>(),
                true,
            )?);
        }
    } else {
        units.push(
            r#"record { name = text "core"; dependencies = []; files = [ ([], []) ] }"#.to_string(),
        );
        units.push(unit("app", file, &[], false)?);
    }
    Ok(format!("[ {} ]", units.join(", ")).replace("[  ]", "[]"))
}
fn run() -> io::Result<()> {
    let root = env::current_exe()?.parent().unwrap().to_owned();
    let mut args = env::args_os().skip(1);
    let action = args.next().unwrap_or_default();
    if action == "--version" || action == "--help" {
        println!(
            "Rattle Windows stage 0 (experimental, unproved, x86_64)\nUsage: rattle-stage0 check FILE | build FILE -o OUTPUT.exe\nFILE is a .rt source or a .crates manifest. Requires a freestanding u8 main."
        );
        return Ok(());
    }
    if action != "build" && action != "check" {
        return Err(io::Error::other(
            "usage: rattle-stage0 check FILE.rt | build FILE.rt -o FILE.exe",
        ));
    }
    let file = PathBuf::from(args.next().ok_or(io::Error::other("missing source"))?);
    let crates = sources(&file)?;
    let mut out = None;
    if action == "build" {
        if args.next().unwrap_or_default() != "-o" {
            return Err(io::Error::other("expected -o"));
        }
        let dst = env::current_dir()?.join(args.next().ok_or(io::Error::other("missing output"))?);
        if dst.extension().is_none_or(|s| s != "exe") {
            return Err(io::Error::other("expected .exe output"));
        }
        out = Some(dst);
    }
    if args.next().is_some() {
        return Err(io::Error::other("unexpected argument"));
    }
    let temp = root.join(format!("job-{}", std::process::id()));
    fs::create_dir(&temp)?;
    let _guard = Work(temp.clone());
    fs::create_dir(temp.join("src"))?;
    fs::copy(
        root.join("bootstrap/antt-project.json"),
        temp.join("antt-project.json"),
    )?;
    for name in ["Check", "Front", "Emit"] {
        let rel = format!("src/{name}.antt");
        fs::copy(root.join("bootstrap").join(&rel), temp.join(rel))?;
    }
    fs::write(
        temp.join("src/Lib.antt"),
        "pub mod Front\npub mod Check\npub mod Emit\npub mod Input\n",
    )?;
    fs::write(
        temp.join("src/Input.antt"),
        include_str!("../bootstrap/Input.antt.in").replace("@CRATES@", &crates),
    )?;
    let eval = |name: &str| -> io::Result<Vec<u8>> {
        let r = Command::new(root.join("target/release/antt.exe"))
            .current_dir(&temp)
            .env("ANTT_CACHE_DIR", root.join("dev-cache"))
            .env("ANTT_NO_PROJECT_YAML", "1")
            .args([
                "nf",
                "--whole",
                "--step-limit",
                "400000000000",
                "--memory-limit",
                "256GiB",
                "src/Input.antt",
                name,
            ])
            .output()?;
        if !r.status.success() {
            return Err(io::Error::other(format!(
                "{} {}",
                String::from_utf8_lossy(&r.stderr),
                String::from_utf8_lossy(&r.stdout)
            )));
        }
        Ok(r.stdout)
    };
    if let Some(dst) = out {
        let image = eval("image")?;
        if !image.starts_with(b"std.Option.some (") {
            return Err(io::Error::other(format!(
                "cannot emit: {}",
                String::from_utf8_lossy(&eval("result")?)
            )));
        }
        fs::write(temp.join("image.txt"), image)?;
        if !Command::new(root.join("coff.exe"))
            .current_dir(&temp)
            .status()?
            .success()
        {
            return Err(io::Error::other("COFF emission failed"));
        }
        let mut linker = Command::new(fs::read_to_string(root.join("linker.txt"))?.trim());
        linker
            .current_dir(&temp)
            .args([
                "/nologo",
                "/nodefaultlib",
                "/subsystem:console",
                "/entry:rt_start",
                "/alternatename:rt_input=rt_none",
                "/alternatename:rt_tlslo=rt_none",
                "/alternatename:rt_tlshi=rt_none",
                "/stack:8388608,8388608",
                "/Brepro",
                "/out:program.exe",
                "program.obj",
            ])
            .arg(root.join("start.obj"))
            .arg(root.join("pages.obj"))
            .arg(root.join("wait.obj"))
            .arg(root.join("inputs.obj"))
            .arg(root.join("syscalls.obj"))
            .arg(root.join("memory.obj"))
            .arg(root.join("spawn.obj"))
            .arg(root.join("spawn_abi.obj"))
            .arg(root.join("fileio.obj"))
            .arg(root.join("paths.obj"))
            .arg(root.join("time_win.obj"))
            .arg(root.join("stat_win.obj"))
            .arg(root.join("dirents.obj"))
            .arg(Path::new(fs::read_to_string(root.join("kernel.txt"))?.trim())
                .with_file_name("bcrypt.lib"))
            .arg(Path::new(fs::read_to_string(root.join("kernel.txt"))?.trim())
                .with_file_name("shell32.lib"))
            .arg(Path::new(fs::read_to_string(root.join("kernel.txt"))?.trim())
                .with_file_name("synchronization.lib"))
            .arg(Path::new(
                fs::read_to_string(root.join("kernel.txt"))?.trim(),
            ));
        if !linker.status()?.success() {
            return Err(io::Error::other("link failed"));
        }
        // Publish only after the linker and copy both succeed. Never truncate
        // an existing output if a compiler or linker stage fails.
        let stage = dst.with_extension(format!("exe.{}.new", std::process::id()));
        let mut output = fs::File::create_new(&stage)?;
        let write_result = (|| -> io::Result<()> {
            io::copy(&mut fs::File::open(temp.join("program.exe"))?, &mut output)?;
            output.sync_all()
        })();
        drop(output);
        if let Err(e) = write_result.and_then(|_| fs::rename(&stage, &dst)) {
            let _ = fs::remove_file(&stage);
            return Err(e);
        }
    } else {
        let status = eval("result")?;
        if String::from_utf8_lossy(&status).trim() != "\"lowered\"" {
            return Err(io::Error::other(
                String::from_utf8_lossy(&status).into_owned(),
            ));
        }
    }
    Ok(())
}
fn main() {
    if let Err(e) = run() {
        eprintln!("{e}");
        std::process::exit(1)
    }
}
