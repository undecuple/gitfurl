//! Compiles the vendored C sources into static libraries linked into the crate: LZ4 1.8.3
//! (vendor/lz4-1.8.3) and bzip3 1.5.5's library (vendor/bzip3-1.5.5); see each folder's
//! README.md. Only the C compiler runs here; nothing is fetched.

fn main() {
    println!("cargo:rerun-if-changed=build.rs");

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
    cc::Build::new()
        .files(["lz4.c", "lz4hc.c", "lz4frame.c", "xxhash.c"].map(|f| format!("{dir}/{f}")))
        .include(dir)
        // xxhash's symbols get a prefix, so they cannot meet another copy in the process.
        .define("XXH_NAMESPACE", "gitfurl_lz4_")
        .warnings(false)
        .compile("gitfurl_lz4");

    let dir = "vendor/bzip3-1.5.5";
    for f in ["libbz3.c", "libbz3.h", "common.h", "libsais.h"] {
        println!("cargo:rerun-if-changed={dir}/{f}");
    }
    cc::Build::new()
        .file(format!("{dir}/libbz3.c"))
        .include(dir)
        // bz3_version()'s text; the release's build system defines it the same way. No
        // PTHREAD: the threaded calls are left out (gitfurl decodes one block at a time).
        .define("VERSION", "\"1.5.5\"")
        .warnings(false)
        .compile("gitfurl_bzip3");
}
