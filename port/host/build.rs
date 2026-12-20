fn main() {
    // The AnTT cache refuses records if the image lacks a linker build ID.
    if std::env::var("CARGO_CFG_TARGET_ENV").as_deref() == Ok("msvc") {
        println!("cargo:rustc-link-arg-tests=/Brepro");
    }
}
