//! Compiles the vendored LZ4 1.8.3 C sources (vendor/lz4-1.8.3, see its README.md) into a
//! static library linked into the crate. Only the C compiler runs here; nothing is fetched.

fn main() {
    let dir = "vendor/lz4-1.8.3";
    for f in [
        "lz4.c",
        "lz4.h",
        "lz4hc.c",
        "lz4hc.h",
        "lz4frame.c",
        "lz4frame.h",
        "lz4frame_static.h",
        "xxhash.c",
        "xxhash.h",
    ] {
        println!("cargo:rerun-if-changed={dir}/{f}");
    }
    println!("cargo:rerun-if-changed=build.rs");
    cc::Build::new()
        .files(["lz4.c", "lz4hc.c", "lz4frame.c", "xxhash.c"].map(|f| format!("{dir}/{f}")))
        .include(dir)
        // xxhash's symbols get a prefix, so they cannot meet another copy in the process.
        .define("XXH_NAMESPACE", "gitfurl_lz4_")
        .warnings(false)
        .compile("gitfurl_lz4");
}
