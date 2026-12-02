# bzip3 1.5.5, the library (vendored)

bzip3's own C library, unchanged, compiled into gitfurl's native module by `build.rs` (the `cc` crate, with `VERSION="1.5.5"` defined as the release's build does) and called by `src/bz3.rs` for the bz3 stage. gitfurl calls only its block decoder (`bz3_new`, `bz3_decode_block`, `bz3_last_error`, `bz3_free`, `bz3_version`); the encoder in the same file is called only by the Rust tests. The format is bzip3's published description, `doc/bzip3_format.md` of the release.

- Licence: GNU LGPL 3.0 (`LICENSE`). The files' headers (Copyright (C) 2022-2024 Kamila Szewczyk) say version 3 or any later version; the release's README says bzip3 as a whole is "LGPLv3 only", and that its LZP code (Ilya Grebnov, 2021-2022) is Apache-2.0 and its BWT post-coder derives from Ilya Muravyov's public-domain coder. `libsais.h` is libsais, Apache License 2.0 (`libsais-LICENSE`; its header: Copyright (c) 2021-2022 Ilya Grebnov, with stability patches Copyright (c) 2022 Kamila Szewczyk under the same licence). It is the copy bundled in the bzip3 1.5.5 release, not a separate libsais release, and names no libsais version.
- Upstream: https://github.com/iczelia/bzip3 (formerly kspalaiologos/bzip3; GitHub redirects), tag `1.5.5`, commit `e905792dc5e2f582120f1fb4206cf43f4bde95cc`.
- Fetched on 2026-12-01 as the tag's source archive from GitHub's API; later that day every file was compared with the release asset `bzip3-1.5.5.tar.gz` (SHA-256 dc3bd8237178e1a2b99d8dcf1f4aeb3593c723788a9863606e121b40784e596d, as GitHub lists it) and with the tag's tree: all six are identical. Files copied unchanged: `src/libbz3.c`, `include/libbz3.h`, `include/common.h`, `include/libsais.h`, `LICENSE`, and `3rdparty/libsais-LICENSE`.

| File | SHA-256 |
|---|---|
| LICENSE | e3a994d82e644b03a792a930f574002658412f62407f5fee083f2555c5f23118 |
| libsais-LICENSE | cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30 |
| libbz3.c | 0318c7b62d55598c4475f3c281043ad68d6f7bd619aec5fa95f928c3c5b0d07a |
| libbz3.h | ccb20f66402f4ca42656471ec401ceaaeac7c729d590dd976856d48967a734df |
| common.h | f87f5b286e4b733e79c32c0cd5ee521a41c843a4e73a85fec161c3f0e79011da |
| libsais.h | 4e9f8ba96412f97960ba4950cd8b8a4d1e0d93157d3c821c88506b951fb787a5 |

Check: `sha256sum -c` against this table, or compare with `git show 1.5.5:src/libbz3.c` (and the other paths above) in a clone of the upstream repository.
