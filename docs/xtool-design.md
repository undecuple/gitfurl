# Design: the precomp stage (XTool's precompressed streams)

Status: design and phase 1 (a read-only stream reader with synthetic tests), 2026-12-01; the census of the real block (test plan step 4) ran the same day: the 0.7.9 layout reads it exactly (see `docs/testing.md`). The LZ4 rebuild trial (PR 4) ran the same day: with LZ4 1.8.3, every one of the block's 72,366 lz4 pieces rebuilds to its recorded size under 0.7.9's bit order (lz4hc level 12) and only 388 under the older one, so **the bit order is 0.7.9's**, and the rebuild is **byte-exact**: all 585 of the block's files have an MD5 from the installer's own MD5 list (its stored CRC-32s describe no file, even in an archive gitfurl decodes without the precomp stage; see [Test plan](#test-plan), step 5). **The stage (PR 5, 2026-12-01):** `farc.PRECOMP_NAMES`, `PrecompStage` in `farc_codecs.py`, plan rows and refusals, srep's larger cap before it, and the scope change below (applied to `docs/scope.md`); see [The stage in gitfurl](#the-stage-in-gitfurl). Up to [Version drift](#version-drift), the format below is what XTool's 0.7.9 source says; it was not checked by running XTool. The later layouts (0.8.8, 0.9.6, 0.9.8) were found on 2026-12-02 from black-box runs of the closed releases 0.7.9 to 0.9.9 on made-up input, and the stage reads them on main (not yet released): see [Later layouts](#later-layouts-088-096-098). Rules marked *unverified* are open until the steps in [Test plan](#test-plan) have run.

## Contents

- [Why](#why)
- [Sources and what was read](#sources-and-what-was-read)
- [The stream format](#the-stream-format)
- [The lz4 group](#the-lz4-group)
- [Plugins: what XTool defines and what a plugin defines](#plugins-what-xtool-defines-and-what-a-plugin-defines)
- [Threads, block sizes, memory and access order](#threads-block-sizes-memory-and-access-order)
- [Version drift](#version-drift)
- [Later layouts (0.8.8, 0.9.6, 0.9.8)](#later-layouts-088-096-098)
- [What is MIT-portable and what needs the clean room](#what-is-mit-portable-and-what-needs-the-clean-room)
- [Bit-exact LZ4 recompression](#bit-exact-lz4-recompression)
- [The stage in gitfurl](#the-stage-in-gitfurl)
- [Test plan](#test-plan)
- [Proposed pull requests](#proposed-pull-requests)
- [Draft scope change](#draft-scope-change)
- [Questions for the clean room](#questions-for-the-clean-room)

## Why

Some FreeArc archives run their file data through a *precompressor* before the usual compressors. A precompressor finds compressed pieces inside the files (for example LZ4 blocks in a game's asset bundles), stores each piece decompressed, and records how to compress it again so that the original bytes come back exactly. The decompressed form compresses much better with the stronger compressors that follow.

An approved test archive uses this for its main block: the chain, in gitfurl's names, is `precomp+srep+cm` (the first method is nearest the file data). gitfurl already decodes `srep` and `cm`, so the block is refused only because of the first method. Its output is the XTool precompressor's stream; the archive's `arc.ini` runs XTool's `decode` command for it. Beside the program the installer ships an LZ4 library (version 1.8.3, which includes LZ4HC) and one closed plugin library; there is no closed codec library.

gitfurl calls this stage **`precomp`** (proposed): a generic name, like `cm` and `rolz`, that says what the stage undoes and never shows the archive's method text or a program's name. The archive's names for it would be kept only in `farc.PRECOMP_NAMES`, as `farc.CM_NAMES` keeps the cm stage's.

## Sources and what was read

XTool is MIT-licensed (Copyright (c) 2016-2022 Razor12911), archived on GitHub at version 0.7.9 ("ES_R54"). Reading it is source option 1 of `docs/scope.md`. Everything below cites commit `9a1d5faf` (2023-09-18, "0.7.9 hotfix 1"); links use the prefix

`https://github.com/Razor12911/xtool/blob/9a1d5fafcfd93be25967e6e20734ee05fed07b72/`

shortened here to `X/`. For version drift, the same files were compared at 0.6.9 (`552a7332`), 0.7.0 (`50c7c248`) and 0.7.3 (`30ce6f00`). Only Pascal source files were fetched (as text, with `curl`); no binary, release or plugin was downloaded, opened or run. Files read: `xtool.dpr`, `changes.txt`, `precompressor/PrecompMain.pas`, `PrecompUtils.pas`, `PrecompLZ4.pas`, `PrecompDLL.pas`, `imports/LZ4DLL.pas`, `common/Utils.pas` (`GetBits`, `TDataManager`) and, for names only, the other `precompressor/Precomp*.pas` units.

The closed plugin library and the installer's own `xtool.exe` (a Delphi 11 build whose version resource says 0.0.0.0) were not looked at. The person who wrote this document stays on the clean side for the plugin.

## The stream format

All integers are little-endian. `i32`/`i64` are signed, `u32` unsigned, `u8` a byte. Sizes are in bytes.

### Stream header

| Field | Type | Meaning | Source |
|---|---|---|---|
| magic | 4 bytes | `XTL0` (`XTOOL_PRECOMP = $304C5458`); `xtool decode` reads it and picks the precompressor by it | `X/precompressor/PrecompMain.pas#L19`, `#L1691-L1693`; `X/xtool.dpr#L586-L604` |
| depth | i32 | levels of nesting the writer allowed, 1 to 10 (`-d#` is stored plus one) | `PrecompMain.pas#L298`, `#L1823`, `#L2757` |
| method length | u8 | length of the next field (so at most 255) | `#L1880-L1883`, `#L2758-L2761` |
| method | bytes | the codec list: names joined with `+`, parameters after `:`, codecs of deeper levels after `/` (for example `lz4hc:l9+name`). The archive's own text; gitfurl classifies it and never shows it | `#L1826-L1883`; parsing in `X/precompressor/PrecompUtils.pas#L592-L663` |
| resource count, resources | i32, then per resource: u8 name length, name, i32 size, data | files the codecs need when restoring (configuration files, plugin data), carried inside the stream | `PrecompMain.pas#L1884-L1894`, `#L2762-L2773`; `PrecompUtils.pas#L1178-L1226` |
| store mode | i32 | `-2`: no deduplication; `-1`: deduplication list; `0..9`: list and an inner srep pass (`srep -m#`) over the rest | `#L126`, `#L255-L268`, `#L1896`, `#L2842` |
| compressed | u8 | `0`: records follow; `1`: the rest is a fast-lzma2 stream; `2`: the rest went through an external program named on the command line. The deduplication list and the records are inside that data | `X/precompressor/PrecompMain.pas#L3271-L3276`, `#L3378-L3392` |
| deduplication list | if store mode > -2: u32 count, then count × (i32 piece index, i32 copies), then **i64 memory size** (in 0.7.9, not in 0.7.3 or earlier; see [Version drift](#version-drift)) | which pieces are repeated later and how often; the memory the copies need | written `#L2364-L2438`, read `#L2926-L2938` |
| inner srep stream | if store mode > 0 | everything after this point is an srep stream | `#L2952-L2969` |

### Records

After the header (and after the inner srep or decompression, which gitfurl does not handle), the stream is a sequence of records, one per piece of the input the writer scanned (its chunk size `-c`, default 16 MiB per thread, split further so that one record's pieces need at most the decode block size, `-db`, default 512 MiB). Each record:

1. **resources added** (0.7.0 and later, top level only): i32 count and resources as in the header (`#L2896-L2921`, `#L2976`, `#L3083`; written by `SaveResources`, `#L1973-L1997`).
2. **piece count**: i32. The value `-2147483648` (`Integer.MinValue`) ends the stream (`#L2332-L2334`, `#L2978`); other negative values do not occur.
3. **payload size**: i64, the sum of the pieces' `new` sizes (`#L2213`, `#L2983`).
4. **piece headers**: count × 18 bytes, packed: `kind u8, old i32, new i32, resource i32, codec u8, option i32` (`TStreamHeader`, `X/precompressor/PrecompUtils.pas#L81-L87`).
5. **payloads**: the pieces' payloads, `new` bytes each, back to back (`#L2240-L2280`).
6. **plain data and pieces, interleaved**: for each piece, `u32 gap` and `gap` bytes of the input that precede it, unchanged; the restored piece follows in the output (`#L2286-L2300`; read `#L2671-L2673` and `#L3042-L3045`).
7. **tail**: `u32` and that many bytes of the input after the last piece (`#L2301-L2312`; read `#L3080-L3082`).

The output of a record is `gap₁, piece₁, gap₂, piece₂, …, tail`. Piece kinds (bit flags, `PrecompUtils.pas#L24-L28`):

| kind | Meaning | Source |
|---|---|---|
| 0 | the payload is the decompressed piece; the codec gives back `old` bytes | |
| 1 (extended) | the payload ends with extra data and its i32 length: `payload = data, extra, i32 extra_length`; the codec gets both (an LZ4 patch, for example) | written `#L2196-L2210`, `#L2268-L2276`; read `#L2680-L2687` |
| 2 (nested) | the payload is itself a record sequence one level deeper (no resources, no deduplication), whose output is `i32 n, n bytes of data, i32 m, m bytes of extra data`; that data is then restored by the piece's codec | written `#L1459-L1509`; read `#L2688-L2702` |
| 4 (duplicated) | no payload; `old`, `new`, `resource` and `codec` are 0 and `option` is the index of an earlier piece whose output is repeated | written `#L2186-L2194`; read `#L2703-L2711` |

Piece indexes count every top-level piece of the stream from 0, duplicates included (`#L2175`, `#L2665`, `#L3054`). The deduplication list names each repeated piece and how many copies follow; the restored bytes of such a piece are kept (in memory, or in a temporary file when memory runs short) until its last copy (`X/common/Utils.pas#L2952-L3035`).

`codec` is an index into XTool's table of codec groups, in the order `Decode` builds it (`#L3353-L3366`). `option` belongs to the group; for every group, bits 0-2 pick the codec name inside the group (`#L2712-L2716`). Groups in 0.7.9:

| index | group | gitfurl's class |
|---|---|---|
| 0, 1 | configuration-file plugins (`PrecompINI`, `PrecompINIEx`) | plugin |
| 2 | database search (`PrecompSearch`) | other |
| 3 | library plugins (`PrecompDLL`) | plugin |
| 4 | program plugins (`PrecompEXE`) | plugin |
| 5 | `xor`, `aes`, `rc4` (`PrecompCrypto`) | refused: encryption |
| 6 | `zlib`, `reflate`, `preflate`, `png` | zlib (not planned) |
| 7 | `lz4`, `lz4hc`, `lz4f` | **lz4** |
| 8 | `lzo1x`, `lzo2a`, `lzo1c` | lzo (not planned) |
| 9 | `zstd` | zstd (not planned) |
| 10 | a closed codec family | refused: closed codec |
| 11 | `flac`, `packjpg`, `brunsli`, `jojpeg` | other |
| 12 | `gdeflate` | other |
| 13 | `none` (the payload is the output) | **none** |

### How the data is rebuilt

For each record, in order: hold the payloads; for each piece, copy the gap to the output, then give the piece's output: for kind 4, the kept bytes of the piece it names; otherwise the codec's `Restore` with the payload (and extra data) and `old`, which must give exactly `old` bytes or the run fails (`#L2627-L2736`). Then copy the tail. XTool stores **no checksum** of a restored piece: its only check is the size. With threads, pieces are restored in parallel into slots of `max(old, new)` bytes and written out in order (`#L2988-L3076`); the bytes are the same.

The `none` codec copies its payload (`PrecompUtils.pas#L1589-L1593`).

## The lz4 group

Names `lz4`, `lz4hc`, `lz4f` (`X/precompressor/PrecompLZ4.pas#L19-L23`). Restoring (`LZ4Restore`, `#L469-L581`) compresses the payload again with the LZ4 library and compares:

| Variant | Call (LZ4 1.8.3 API) | Settings from the option word (0.7.9 bits) |
|---|---|---|
| lz4 | `LZ4_compress_fast(src, dst, n, bound, acceleration)`; with a block size: `LZ4_resetStream`, then `LZ4_compress_fast_continue` per block of `block × 1024` bytes, capacity `n - written` | acceleration bits 7-13; block size bits 15-27 (KiB, 0 = one call) |
| lz4hc | `LZ4_compress_HC(src, dst, n, bound, level)`; with a block size: `LZ4_resetStreamHC(level)`, then `LZ4_compress_HC_continue` per block | level bits 3-6; block size bits 15-27 |
| lz4f | `LZ4F_compressFrame` with zeroed preferences except `compressionLevel`, `blockSizeID` and `blockMode` | level bits 3-6; block size id = bits 15-27 + 4; linked blocks bit 14 |

`bound` is `LZ4F_compressFrameBound(n, NULL)`. It is **not** always larger than `LZ4_compressBound(n)`: for n = 131,072 it is 131,103 against 131,602, so the one-call forms of larger pieces run in LZ4's limited-output mode, as XTool's do (gitfurl passes the same capacity; `tests/test_lz4.py` checks that for compressible input the block is the same either way). The block forms pass `n - written`. Bit 31 set means *patched*: the payload is extended, and the output is the recompressed bytes with a patch applied (0.7.9: a zstd frame decoded with the recompressed bytes as a raw prefix, `X/precompressor/PrecompUtils.pas#L1115-L1176`; window log `highbit(n)+1`). Otherwise the recompressed size must equal `old`.

When encoding, XTool tries levels 2 to 12 for `lz4hc`/`lz4f` (or the levels given after `l`) and keeps the first whose output equals the original byte for byte (`#L322-L467`); when the level was given or only one was tried, a near miss whose patch is within the threshold (default 5 % of the size) may be kept with a patch. So a piece is restorable only with a compressor that gives the very same bytes as the one used when the archive was made.

The library is loaded from `liblz4.dll` beside the program (or a `-lz4` option); there is no built-in fallback for compression (`X/imports/LZ4DLL.pas#L160-L221`). The test installer ships LZ4 1.8.3.

## Plugins: what XTool defines and what a plugin defines

A library plugin is any `*.dll` in the plugin folder that exports `PrecompInit` and `PrecompCodec`; its other exports are `PrecompFree`, `PrecompScan1`, `PrecompScan2`, `PrecompProcess` and `PrecompRestore` (`X/precompressor/PrecompDLL.pas#L373-L433`). `PrecompCodec(i)` lists its codec names; they are added to the library group. On decode, only libraries whose names appear in the method text (or were added as external methods) are kept, in the order of the folder listing (`#L112-L139`).

For a piece of the library group (index 3), XTool defines: the record and piece header, the sizes, the extended-data split, and the option word's high 16 bits, **the index of the library among those kept** (`#L94-L110`, `#L235-L249`). The plugin defines: the low 16 bits of the option, the meaning of `resource`, and the whole payload and extra data. XTool calls `PrecompRestore(instance, payload, extra, {old, new, extra size, resource, option16}, output, functions)`; the plugin writes the `old` bytes through `output`.

The function table passed to a plugin (`_PrecompFuncs`, `X/precompressor/PrecompUtils.pas#L123-L199`) lets it call XTool's own codecs by name: `Compress` and `Decompress` (`zlib`, `lz4`, `lz4hc`, `lz4f`, the lzo names, `zstd` and the closed family; `#L684-L883`), patches, hashes, encryption, resources, file access and running programs.

**A plugin need not restore its own pieces.** While scanning, a plugin may report a piece under another codec's name (`AddStream` with a codec text such as `lz4hc:l9`); XTool then records the piece in *that* group with that group's option word (`X/precompressor/PrecompMain.pas#L785-L861`, `#L1403-L1434` for the reassign and transfer forms). Such a piece is restored by XTool's lz4 code alone, and the plugin is not called. (The 0.7.9 changelog says the same for program plugins: they "are no longer required when decoding if they were never used". For library plugins, `DLLInit` still keeps every library named in the method text, `#L112-L139` of `PrecompDLL.pas`, so XTool may load the plugin on decode even when none of its pieces needs it.) Which of the two the test archive uses is the first thing the census (below) answers: the count of pieces in group 3. **Census result (2026-12-01, `docs/testing.md`):** the test archive's block has no piece in group 3; all 72,366 pieces are in the lz4 group (one option word for all: `lz4hc` level 12 under 0.7.9's bits, one block, not patched), and the codec list names one codec that is not an open one. So the plugin reported its pieces under XTool's lz4 codec, and no restore of its own is needed for this block.

## Threads, block sizes, memory and access order

- **Access order:** strictly sequential. Every field is read in order, and nothing points forward or backward except a duplicate's index (to an earlier piece). No random access is needed, so the stage can read from the srep stage as a stream.
- **Threads:** `-t100p` on the archive's command line only sets XTool's thread count. Pieces of one record are independent and can be restored in parallel; the output does not depend on the thread count.
- **Record size:** the writer bounds one record by `-db` (default 512 MiB of `Σ max(old, new)`), except that one piece larger than that still makes a record of its own. The header does not record the bound; the record's payload size is read before its payloads.
- **Memory a decoder needs:** one record's payloads (≤ the payload size), plus each piece's output while it is made (`old`, at most 2 GiB - 1 by the format), plus the kept duplicates (0.7.9 writes their total in the header; earlier versions do not), plus LZ4 state per thread (about 256 KiB for HC). The srep stage before it needs more than its usual budget on the test block: its pending matches peaked at about 3.8 GB (the cap is 1 GiB today), so the stage PR must raise that cap for this chain or plan for it.

## Version drift

The test installer's `xtool.exe` is a Delphi 11 build of unknown version. Nothing in the stream names its version: the magic has been `XTL0` since at least 0.5.3. What the sources at hand show:

| Detail | 0.6.9 | 0.7.0 - 0.7.3 | 0.7.9 | Self-describing? |
|---|---|---|---|---|
| header: depth, method, resources, store mode, compressed byte | same | same | same | - |
| resources before each record | no | yes | yes | no |
| i64 memory size after the deduplication list | no | no | yes | no (only present with deduplication) |
| codec group table | 12 groups | 12 groups (lz4 = 7, library = 3) | 14 groups (adds 12 and 13) | no |
| lz4 option word | bits a: variant 0-4, level 5-11, acceleration 15-21, lz4f block 12-13, linked 14, patch 31 | bits a | bits b (above) | no: `0x121` is lz4hc level 9 in a and lz4hc level 4 with acceleration 2 in b |
| lz4 block-split forms | no | no | yes | - |
| patch format | xdelta3 (VCDIFF) | xdelta3 | zstd with a raw prefix | yes (each has its own magic) |
| library plugin ABI (16-bit option, `PrecompRestore` arguments) | same | same | same | - |

0.6.6 and earlier differ more (0.6.6 has no `PrecompINIEx`, so lz4 is group 6). The source of 0.7.4 to 0.7.8 is not in the repository, and anything after 0.7.9 was not published as source; the test installer's build could be any of these.

In the 2026-12-01 census, the tool tried the three layouts known then. It counted a layout only if it read the stream **completely and exactly**: every record well formed, the end marker followed by the end of the stream, every duplicate pointing back at a listed piece, and the summed output equal to the FreeArc block's size from the archive's index. Then the first lz4 pieces are recompressed under each bit order the layout allows; the order whose outputs have exactly `old` bytes is kept, and any disagreement later is a refusal. **Verdict on the test block (2026-12-01):** the 0.7.9 order; the single option word of its 72,366 lz4 pieces reads as `lz4hc` level 12 there, and all 72,366 rebuild to exactly `old` bytes at level 12, against 388 at level 3 (the older order's reading of the same word). The older order is still needed for streams from 0.7.3 and earlier. The per-file CRC-32 of the archive's index checks the final bytes. The current reader on main (not yet released) defines six layouts. Auto mode recognises 0.9.8 by its compression word after the magic. Otherwise it chooses among 0.7.9, 0.8.8 and 0.9.6 on the first record with pieces, using the piece-header fields and the first plain LZ4 piece that rebuilds to its recorded size under the candidate group. The two older layouts, 0.7.0 and 0.6.9, are read only when explicitly named. See [Later layouts](#later-layouts-088-096-098).

**Fields outside the known layouts are refused** (2026-12-01; extended to the later layouts on 2026-12-02, see the next section). Because nothing in the stream names its version, the reader refuses, with "a precomp stream gitfurl does not read: " and a reason, every value outside the fields its layouts define before it decodes anything: a magic of `XTL` followed by a byte other than `0` ("made by another version of its precompressor"), a depth outside 1-10, a store mode outside -2..9, a compression byte or word outside 0-2, a piece kind other than 0, 1, 2 or 4 ("a piece of an unknown kind"; combinations such as 3 are refused too), a codec group index past the layout's table (14 or more in 0.7.9, 15 or more in the later layouts), a duplicate whose `codec` or `resource` is not 0, an lz4 variant above 2, and an lz4 option bit the bit order does not use (bits 28-30 in 0.7.9's order, 22-30 in the older one). Header fields are checked when the block starts, before it gives a byte; piece fields when their record starts, before any of that record's bytes. These checks are structural: a later version that kept every field inside these values and changed only what a value means would not be caught by them, only by the exact-to-the-end rule, the recorded sizes and the files' checksums.

## Later layouts (0.8.8, 0.9.6, 0.9.8)

XTool 0.8.0 to 0.9.9 were published as programs only. Their layout was found from the outside (2026-12-02): the releases 0.7.9 (as the baseline), 0.8.0 to 0.8.9, 0.9.1, 0.9.4 to 0.9.8 and 0.9.9 (two builds) were run under Wine inside `tools/sandbox.sh` with no network, on made-up input only: text compressed into raw LZ4 1.8.3 blocks by gitfurl's own module and wrapped in records of a made-up container that a configuration-file plugin pointed XTool at, plus zlib streams, LZ4 frames and zstd frames. Each output was decoded again by the same release and compared by SHA-256 (all round trips matched), then read with a field walker written for this study. No program was disassembled or decompiled, and no text or bytes of XTool's are in the repository; the tables below are gitfurl's own description of what the outputs showed. The changelog of each release (one-line items, no format text) only pointed at where to look. Each change is listed under the first release that showed it.

| Change | First seen | Previous release checked | Confidence |
|---|---|---|---|
| The deduplication list's i64 memory size is still there but always 0 | by 0.8.8 (0.8.2-0.8.7 not run with deduplication) | 0.8.1 (a real value) | high |
| **One codec group more below zlib**: zlib moves from 6 to 7 and lz4 from 7 to 8. Which group was added, and where exactly, was not seen; the groups above lz4 were not seen either | **0.8.8** | 0.8.7 (lz4 = 7) | high for zlib and lz4, none for the others |
| The zstd frame of a patched lz4 piece has slightly different bytes; still a zstd frame decoded with the recompressed bytes as a raw prefix (checked with `zstd -d --patch-from`) | by 0.9.1 | 0.8.8 | high |
| **The piece header has 4 more bytes after the option word (22 bytes).** Their value was the same within a file but differed between runs in 0.9.6 and 0.9.7, was the same constant in 0.9.8, and was 0 for lz4 pieces in 0.9.9 (another constant for zlib pieces). They did not hold the patch size of patched pieces. gitfurl reads them as opaque and never checks them | **0.9.6** | 0.9.5 (18 bytes) | high for the position, none for the meaning |
| **The header starts with a compression word (i32) right after the magic: 0 for records, 1 when the rest is compressed.** The compression byte after the store mode is gone, and with a word of 1 everything after it (depth, codec list, resources, store mode, records) is inside the compressed data | **0.9.8** | 0.9.7 (the old header) | high |
| The fast lz4 variant's word carries acceleration 0 instead of 1 (LZ4 treats both as 1; the rebuild matched) | 0.9.9 | 0.9.8 | high |

Unchanged in every release run: the magic, the depth, codec list, resources and store mode, the resources before each record, the record's piece count, payload size, payloads, gaps and tail, the end marker, duplicates and the deduplication list, the piece kinds, and the lz4 option bits (lz4hc level 12 is `1 | 12 << 3` throughout). The 0.8.1 changelog's "stream count terminator" showed no change in any mode run. Several threads give the same records (empty records where a thread had no chunk) in every release.

gitfurl's layouts: `0.7.9` (14 groups, lz4 = 7), `0.8.8` (the same fields, at least 15 groups, zlib = 7, lz4 = 8, the others not named), `0.9.6` (as 0.8.8 with 22-byte piece headers) and `0.9.8` (as 0.9.6 with the leading compression word and no compression byte). The precomp stage finds the layout from the stream (`xtool.AUTO`):

1. A leading word of 0 means 0.9.8. A word of 1 or 2 means 0.9.8 with compressed data unless a 0.7.9-style header follows (a printable codec list and a resource count of 0 to 256), in which case it is the depth. A compressed 0.9.8 stream is refused as "a precomp stream that is compressed again inside", the same reason as for the older compression byte.
2. Otherwise, the first record with pieces chooses among 0.7.9, 0.8.8 and 0.9.6. Its headers are read both as 18- and as 22-byte headers; a size whose fields do not read (kinds, sizes, groups, the summed payload size) is dropped. For each layout left, the record's pieces must all be in that layout's lz4 group, with option words that the lz4 group writes (lz4hc levels 1-12 without an acceleration, lz4 with a level field of 0 or 1, lz4f up to level 12), and the first plain lz4 piece must rebuild to exactly its recorded size. The layout where that holds is kept. When none holds, the layout whose refusal is most specific is kept, in this order: lz4 pieces in a form gitfurl does not rebuild (patched, extended, split, framed), a piece that does not rebuild to its size, an option word with bits or a variant no layout uses, a piece of another group. When two layouts read a record equally well (a one-piece record in 0.7.9 and 0.8.8 whose group is neither 7 nor 8), the 0.7.9 reading names the refusal. Nothing of a trial is given out, and two layouts that both rebuild are refused.
3. So a zlib piece of 0.8.8 or later is refused before its record gives a byte ("a precomp piece of a codec gitfurl does not handle"). It is never compressed with LZ4 unless its option word is also a likely lz4 word: the zlib words of the runs were not.

**Verdict of the scratch check (2026-12-02):** the stage, run on every output of the study (109 streams from 19 builds), rebuilt every lz4-only stream of every release byte-exact (75 streams). It refused every zlib stream with "a precomp piece of a codec gitfurl does not handle" (13, no LZ4 call), every patched stream with "a patched precomp piece" (7), every compressed stream with "a precomp stream that is compressed again inside" (7) and every stream with its own srep pass with "a precomp stream with its own srep pass" (7). The outputs stayed outside the repository; the tests use streams written by `tests/xtool_writer.py` from these tables.

**Not tested:** LZ4 frames (the lz4f codec found none of the frames given to it), zstd (no frame was found, by its scanner or a plugin), nested pieces (the depth was set but nothing was nested), library and program plugins, encryption, the group indexes other than zlib and lz4 after 0.8.7, LZ4 1.8.0 or 1.9.4 chosen with `-lz4`, the lz4 "multicore" build named in 0.9.0's changelog, block-split lz4 words, patched pieces in 0.9.9 (it wrote none in the runs), the external compression mode 2, and every release not listed above (0.8.0's first build, 0.9.0, 0.9.2, 0.9.3, 0.9.7's hotfix). Only made-up input was used: whether real streams of these releases look the same is not known.

## What is MIT-portable and what needs the clean room

MIT-portable (written by gitfurl from the source, citing it, no code copied; option 1):

- the container: header, records, kinds, gaps, duplicates, nesting, resources;
- the codec group table and the option words of the `lz4` and `none` groups;
- the restore logic of the lz4 group (which LZ4 call, which arguments, the size check, the patch flag);
- the zstd patch form (0.7.9) and the library plugin ABI as XTool sees it.

Needs the two-party clean room (option 2), and only if the census shows pieces in the library group:

- what the closed plugin's `PrecompRestore` does with its payload, extra data, 16-bit option and resource, and which XTool functions it calls. The other party reads the plugin; the person who writes gitfurl's restore code works only from their behaviour-only specification and vectors.

Never: the closed codec group (index 10) or any closed library; encryption (group 5); program plugins (group 4), which run external programs.

The installer's `xtool.exe` is also a closed binary of unknown version. It should not be needed: the layout trial decides the format from the data. If the trial is ambiguous, the clean room's other party may read it for the questions below.

## Bit-exact LZ4 recompression

LZ4's compressed output is not guaranteed to be the same between library versions; only decompression is stable. The archive was made with LZ4 1.8.3, so gitfurl must compress exactly as 1.8.3 does, including:

- `LZ4_compress_fast` (acceleration), and the streaming `LZ4_compress_fast_continue` after `LZ4_resetStream`;
- `LZ4_compress_HC` at levels 2-12 (the hash-chain levels and the optimal parser of 10-12), and `LZ4_resetStreamHC` + `LZ4_compress_HC_continue`, with 1.8.3's dictionary handling between blocks and its limited-output behaviour when the capacity is short;
- `LZ4F_compressFrame` with the 1.8.3 frame header (no content size, no checksums, the header checksum from xxHash32).

**Proposed:** vendor the C sources of LZ4 v1.8.3 (`lib/lz4.c`, `lz4.h`, `lz4hc.c`, `lz4hc.h`, `lz4frame.c`, `lz4frame.h`, `lz4frame_static.h`, `xxhash.c`, `xxhash.h`; BSD 2-Clause, Copyright (c) 2011-2016 Yann Collet) unchanged under `native/gitfurl-codecs/vendor/lz4-1.8.3/` with their licence, compile them with the `cc` build crate, and call them from one small Rust module (`src/lz4.rs`), the only place with `unsafe` (FFI). The rest of the crate keeps `#![forbid(unsafe_code)]`. Checks: the vendored files' SHA-256 against the v1.8.3 release tag, recorded in `native/gitfurl-codecs/vendor/lz4-1.8.3/README.md`; `THIRD_PARTY.md` lists LZ4 1.8.3 under the native module.

**Done (PR 4, 2026-12-01):** as proposed. The module has `lz4hc_compress(data, level, bound)`, `lz4_compress_fast(data, accel, bound=None)` and `lz4f_frame_bound(n)` (`LZ4F_compressFrameBound(n, NULL)`), each run with the interpreter released; `xtool.lz4_rebuild(payload, option)` makes XTool's one-call restore for an lz4 or lz4hc piece of one block and refuses split blocks, lz4f and patched pieces (none in the test block). The `cc` build crate adds three locked crates (cc 1.11.3, find-msvc-tools 0.1.15, shlex 2.0.1), used only while building; the module now needs a C compiler (stdenv's in `nix build .#codecs`, the runner's gcc in CI). One 1.8.3 detail: given a dangling pointer for an empty input, its optimal parser (levels 10-12) computes `end - 12` and reads at random; `src/lz4.rs` passes a real address for empty input (XTool never restores an empty piece).

Alternatives considered:

- the `lz4` / `lz4-sys` crates: they bundle a liblz4 whose version follows the crate's own releases (*unverified* which crate version carries 1.8.3); pinning one ties gitfurl to an old crate and its build script. Vendoring the exact files is clearer.
- a pure-Rust port of the 1.8.3 compressors (BSD allows it, with the notice): no C compiler at build time and no `unsafe`, but about 2,000 lines whose exactness must be proven against the C code. Possible later, tested byte for byte against the vendored C on random inputs.
- Python: far too slow for LZ4HC on gigabytes, and no 1.8.3 binding. The stage needs the native module, as the cm stage does.

The patch form (bit 31) needs a zstd decoder that accepts a raw prefix (0.7.9) or a VCDIFF decoder (earlier). Not planned until the census shows patched pieces; until then they are refused.

## The stage in gitfurl

- **Method string:** `farc.PRECOMP_NAMES` (the archive's names, never shown) map to `Stage("precomp")`, no parameters accepted. Only as the **first** method of a chain (its output must be the file data, so its size limit is exact). Refused elsewhere with "precomp only as the first method of a chain".
- **Native module:** required, like cm. Without it: "the precomp stage needs gitfurl's native decoder module, which is not installed", at plan time.
- **Plan rows** (proposed wording):
  - the method line shows `precomp+srep+cm`;
  - a note: "precomp: compressed pieces inside the files are rebuilt with open LZ4 (version 1.8.3) and checked against each file's CRC-32";
  - the current memory estimate adds 512 MiB for one record, 256 MiB for pieces in flight, 256 MiB for retained duplicates and 1 MiB of workspace per thread.
- **Refusals** (gitfurl's own words, never the archive's text). The stream is behind other stages, so most can only be seen during the run, not at plan time:
  - "a precomp stream gitfurl does not know" (no layout reads it exactly);
  - "a precomp stream gitfurl does not read: ..." (a field, codec group, piece kind or option bit outside the known layouts; see [Version drift](#version-drift) and [Later layouts](#later-layouts-088-096-098));
  - "a precomp stream that is compressed again inside" (compression byte, or 0.9.8's leading word, 1 or 2);
  - "a precomp stream with its own srep pass" (store mode 0-9; could later reuse `SrepStage`);
  - "a precomp piece made by a plugin gitfurl does not have" (groups 0, 1, 3, 4, until a clean-room restore exists);
  - "encryption" (group 5); "a closed codec" (group 10); "a precomp piece of a codec gitfurl does not handle" (others, and every group but lz4 in the later layouts, whose groups other than zlib and lz4 are not named);
  - "precomp pieces nested inside other pieces" and "a patched precomp piece" (until supported);
  - "a precomp piece that does not rebuild to its size" (recompressed size ≠ `old`);
  - "a precomp record larger than gitfurl reads" (caps).
- **During the run:** a refusal stops the extraction like any decode error today (`docs/user-guide.md`, "Stopping"): files already written stay. Because these refusals come from the data, a `--check-precomp` dry pass could run the chain once with output discarded and only the census kept, before anything is written. This was an idea for the stage and is still unimplemented. It would cost one extra decode of the block.

## Test plan

This is the original test plan with the results recorded below.

1. **Synthetic streams (done):** `tests/xtool_writer.py`, written from this document, builds streams in each layout; `tests/test_xtool.py` checks the header, records, plain data, duplicates, both lz4 bit orders, the census, caps, every cut point and 1,500 random bit flips (an `XtoolError`, never another exception, and never the archive's text in a message).
2. **LZ4 1.8.3 vectors (LZ4 PR; done 2026-12-01):** `tests/test_lz4.py` holds 40 vectors (5 generated inputs of 777 bytes to 128 KiB; `LZ4_compress_HC` at levels 1, 3, 4, 9, 10 and 12 and `LZ4_compress_fast` at accelerations 1 and 8, each with XTool's capacity). They were made with the module and gave the same bytes from two separate builds of a checkout of the v1.8.3 tag (gcc -O0 and clang -O2, with a small C harness, outside the repository). Round trips go through a small LZ4 block decoder in the test. Only generated inputs; no real data. The block-split and lz4f forms have no vectors yet (not used by the test block).
3. **Stage tests (done, `tests/test_farc_precomp.py`):** synthetic streams whose lz4 payloads are generated inputs and whose `old` sizes come from the vectors; extraction through `plan_extract()` and `extract()`; Stop; damage; caps; threads; refusals for every class above.
4. **Census of the real block (sandbox, after approval; run 2026-12-01 with `tools/xtool_census.py`, see `docs/testing.md`):** in `tools/sandbox.sh` with no network, the archive read-only, `nice -n 19`: decode `cm` and `srep` and feed their output to `xtool.census()` under each layout. Record only: which layout read it exactly, the counts per gitfurl class, patched and nested counts, the largest record and piece, the summed output against the block's size, and the time. No piece is restored and no byte is written. This answers whether the clean room is needed at all.
5. **The LZ4 rebuild trial (PR 4; run 2026-12-01 with `tools/xtool_census.py --rebuild-trial`, see `docs/testing.md`):** every lz4 piece rebuilt in memory under both bit orders: 72,366 of 72,366 lengths match under 0.7.9's, 388 under the older one; the rebuilt stream under 0.7.9's order has exactly the block's 10,795,987,605 bytes. The per-file CRC-32 walk found 0 of 585 matches under either known polynomial, but so does gitfurl's own extractor on a block of the installer's other archive that it decodes without the precomp stage (13 of 13 files fail and are removed): this installer's stored CRC-32s describe no file. The installer's own MD5 list (from its setup data, hash column only) settles it: **585 of 585 rebuilt files** (24 under the older order) and 13 of 13 files of that other block have an MD5 from the list. **Verdict: byte-exact, with the 0.7.9 bit order.** XTool's own restore checks only the size.
6. **The real block (run 2026-12-01):** The original plan called for counters only. The [actual native extraction](testing.md#the-precomp-stage-on-a-real-block-2026-12-01-utc) wrote files into a throwaway prefix in the no-network sandbox. The archive CRC-32 values failed; all 585 written files had an MD5 in the setup list in a separate check. A [later run with the MD5 option](testing.md#the-setups-own-md5-list-2026-12-01-utc) matched all 585 by path.

## Proposed pull requests

This table preserves the original pull request plan and records the completed work.

| # | Content | Rough size |
|---|---|---|
| 1 (done) | This document, `src/gitfurl/xtool.py` (read-only reader and census), `tests/xtool_writer.py`, `tests/test_xtool.py`, code map, architecture and `THIRD_PARTY.md` credit | ~1,200 lines |
| 2 (adopted) | The scope change below in `docs/scope.md`, `AGENTS.md`, `README.md`, `docs/user-guide.md` (once the wording is approved) | ~40 lines |
| 3 (done) | Census run on the real block in the sandbox (step 4), with a `docs/testing.md` section; a small driver under `tools/` that prints counts only | ~200 lines |
| 4 (done) | Vendored LZ4 1.8.3 C sources, the FFI module, `lz4_rebuild()` in `gitfurl._codecs`, vectors from step 2, `cargo test`, `THIRD_PARTY.md` | ~700 lines plus ~7,000 vendored |
| 5 (stage and tests done) | The precomp stage: `farc.PRECOMP_NAMES`, `Stage("precomp")`, `PrecompStage` in `farc_codecs.py` (records, threads, duplicates, layout trial), plan rows, refusals and tests (step 3) | ~1,000 lines |
| 6 (done) | The real block run and record (step 6) | ~60 lines |
| 7 | Not needed for the test block (step 4 found no library-group pieces). Only if another block has them: the clean-room specification (other party) and gitfurl's restore for them (clean side) | unknown |
| 8 | Not needed for the test block (step 4 found no patched pieces). Only if another block has them: the zstd raw-prefix patch | ~300 lines |

## Draft scope change

This is the earlier draft. The adopted wording is in [Decoders](scope.md#decoders).

> - The decoders are gitfurl's own (Python's `lzma` for lzma). Most were written from behaviour-only specifications whose writers did not read the original sources; the precomp stage's reader was written from an openly licensed source (option 1 below). No extraction program is run, and no plugin or library from an installer is ever loaded.
> - **Bit-exact recompression, for one purpose only.** Some archives store compressed pieces of their files decompressed, together with how each was compressed. To give back the original files, gitfurl may compress such a piece again with an open codec (LZ4 1.8.3, BSD licence), only where the archive's own data describes that piece, and only to rebuild the bytes that were there. The result must match the archive's CRC-32 for each file, as every extracted file must. gitfurl never uses Oodle or any other closed codec, and nothing else is ever compressed.

and the first bullet would add `precomp` (first method of a chain, native module only) to the list of methods. The closed plugin falls under option 2 as it stands.

Other lines that would change with it:

- `docs/scope.md` "Decoders", first bullet: the method list.
- `AGENTS.md`, "Scope": add "It does not compress anything except to rebuild, bit for bit, pieces the archive describes (see `docs/scope.md`)."
- `README.md`: the release and `nix` paragraphs that list the native decoders (lines 37 and 81) would name the precomp stage once it ships.
- `docs/user-guide.md`: the FreeArc "What it handles" paragraph (method list and "refused before anything is written", which no longer holds for every precomp refusal), and the decoder list of `gitfurl cli doctor`.
- `THIRD_PARTY.md`: LZ4 1.8.3 under the native module (PR 4).

## Questions for the clean room

For the other party, about **the closed plugin library** (only needed if the census finds pieces in the library group):

1. Which names does `PrecompCodec(i)` return, and does it export all of `PrecompInit`, `PrecompFree`, `PrecompScan1`, `PrecompScan2`, `PrecompProcess`, `PrecompRestore` with the argument layout of XTool 0.7.9 (`TStrInfo3` with a 16-bit option)?
2. When it reports a piece, does it name its own codec (so its `PrecompRestore` runs on decode) or another codec (`lz4`, `lz4hc`, `lz4f` with parameters), so that XTool's lz4 code restores it? Under which conditions each?
3. If its `PrecompRestore` runs: the layout of its payload and extra data; the meaning of the 16-bit option and of `resource`; what it writes, in which order, and how it checks it.
4. Which entries of the function table does `PrecompRestore` call (`Compress`/`Decompress` with which codec texts and parameters, `DecodePatch`, `GetResource`, `Hash`, `Allocator`, file or program functions)? Does any path call the closed codec family or encryption?
5. Does it call the LZ4 library directly (which functions, with which capacities), or only through XTool's table?
6. Does it rebuild container structure around the compressed blocks (headers, block tables, alignment, padding), and is that fully determined by its payload?
7. Does it use nesting (`AddDepthStream`), resources (`AddResourceEx`, `GetResource`) or `ReadFuture`?
8. Does it keep state between pieces or between calls (dictionaries, per-instance tables), so that restore order matters?
9. Does it check a version, a magic value, or the host program in any way?
10. Anything about keys, encryption, licence or activation: if so, stop; that part is out of scope.

For the other party, about **the installer's `xtool.exe`** (only if the layout trial is ambiguous):

11. Which of the header and record layouts above does its decoder read (resources before each record; the i64 after the deduplication list)?
12. The order of its codec group table, and the lz4 option bit order it decodes.
13. Its patch format (zstd raw prefix or VCDIFF) and the LZ4 functions it imports from `liblz4.dll`.
