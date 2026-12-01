# LZ4 1.8.3 (vendored)

LZ4's own C library, unchanged, compiled into gitfurl's native module by `build.rs` (the `cc` crate) and called by `src/lz4.rs`. The precomp stage rebuilds LZ4 pieces exactly, so it needs the library version the pieces were made with; the real precomp stream gitfurl was tested with came with 1.8.3 (`docs/testing.md`). Licence: BSD 2-Clause (`LICENSE`, the `lib/` licence of the release).

- Upstream: https://github.com/lz4/lz4, tag `v1.8.3` (a lightweight tag), commit `641b453d9db536ee020851bfcb1dc39f61006f0a`.
- Fetched on 2026-12-01 with `git fetch --depth 1 origin refs/tags/v1.8.3`; the files below are `lib/` of that commit, copied unchanged.
- `lz4frame.c` and `xxhash.c` are built for `LZ4F_compressFrameBound` (the capacity XTool passes); `build.rs` defines `XXH_NAMESPACE=gitfurl_lz4_` so xxhash's symbols carry a prefix. Nothing else is configured.

| File | SHA-256 |
|---|---|
| LICENSE | d15d99c8dc6b0ec22174c0e563a95bc40f9363ca7f9d9d793bb5c5a8e8d0af71 |
| lz4.c | d6d9f35a344cb121c129cac06e7935688ffc70ec9a82b655939daa641f8e62b4 |
| lz4.h | 98313b10f73a9fbf15c7d9b71fa64b6bfbd45532e47e8f6a45eb65e123fd97e6 |
| lz4hc.c | 48e625f79c69ddae1090d0a531546053d1da7f8477bf8745b865b6fbe777cb4c |
| lz4hc.h | db898708f2c65e0549e46cabbf37d0e86133fc195eb321ae8cd5b8157eeca486 |
| lz4frame.c | dc1908cfcbad6dcbae75575605338f3cd06a3e86b8364da6363e95792f01f77e |
| lz4frame.h | 0d3507f89510e245a1a8a46183fb58c590fbccd5ae0ca2b88b48a5f8d5fcc146 |
| lz4frame_static.h | 1662c6453229a8d65bfa349b9cd3c01d1fee440ada16a8e99a7083d6cb08a4c0 |
| xxhash.c | 41fb0cba701f5df8589901b80c3d7f0ba60744299ae6e7d9e7247ca3dc7332bc |
| xxhash.h | 501ac960899ee4a91cfa28a11608a90990663b8f882a65f058d31f520482898c |

Check: `sha256sum -c` against this table, or compare with `git show v1.8.3:lib/<file>` in a clone of the upstream repository.
