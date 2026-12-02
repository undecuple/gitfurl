//! The bz3 stage: bzip3's file format (what the `bzip3` program writes to its output),
//! decoded a block at a time with bzip3's own library.
//!
//! The C sources are bzip3's release 1.5.5 (vendor/bzip3-1.5.5, LGPL-3.0, with libsais under
//! Apache-2.0), compiled by build.rs. The format is bzip3's published description
//! (doc/bzip3_format.md of that release):
//!
//! - a 9-byte header: the signature `BZ3v1` and the largest decoded block size (u32, little
//!   endian, 65 KiB to 511 MiB);
//! - then, until the data ends, chunks: the block's compressed size and decoded size (u32
//!   each), and the block (`bz3_decode_block`'s input).
//!
//! The frame format of bzip3's `bz3_compress` (a 13-byte header with a block count) is not
//! this format and is not read: its count would be taken for a chunk header and refused.
//!
//! The library only decodes here. Its encoder is compiled in (it is in the same C file), but
//! only the tests call it; nothing else is compressed.
//!
//! [`Decoder`] holds a library state for one block size and one buffer of the largest
//! compressed block (`bound(block)`); each block's compressed bytes are copied into that
//! buffer a piece at a time ([`Decoder::feed`]), so the caller never holds a whole block.
//! Every size is checked before the library sees it, and the library checks the rest (its
//! CRC-32C of each block, the transforms' sizes); a damaged block is an error, never a panic.

use std::borrow::Cow;
use std::os::raw::c_char;

/// The file format's signature.
pub const SIGNATURE: &[u8; 5] = b"BZ3v1";
/// Bytes of the file header: the signature and the block size.
pub const HEADER_LEN: usize = 9;
/// Bytes of each chunk's header: compressed size and decoded size.
pub const CHUNK_HEADER_LEN: usize = 8;
/// The smallest and largest block size the format allows.
pub const MIN_BLOCK: usize = 65 * 1024;
pub const MAX_BLOCK: usize = 511 * 1024 * 1024;
/// Bytes the library's state takes besides its two block-sized arrays: the LZP table
/// (2^18 32-bit entries), the context model's counters (about 148 KiB) and the state itself,
/// rounded up.
pub const STATE_EXTRA: usize = 2 << 20;

#[repr(C)]
struct Bz3State {
    _private: [u8; 0],
}

extern "C" {
    fn bz3_new(block_size: i32) -> *mut Bz3State;
    fn bz3_free(state: *mut Bz3State);
    fn bz3_decode_block(
        state: *mut Bz3State,
        buffer: *mut u8,
        buffer_size: usize,
        compressed_size: i32,
        orig_size: i32,
    ) -> i32;
    fn bz3_last_error(state: *mut Bz3State) -> i8;
    fn bz3_version() -> *const c_char;
    #[cfg(test)]
    fn bz3_encode_block(state: *mut Bz3State, buffer: *mut u8, size: i32) -> i32;
}

#[derive(Debug, PartialEq, Eq)]
pub enum Bz3Error {
    /// Damaged data or more than gitfurl allows; the text says which (gitfurl's own words).
    Data(Cow<'static, str>),
    /// The library's state or the buffer could not be allocated.
    Memory,
}

impl std::fmt::Display for Bz3Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Bz3Error::Data(m) => f.write_str(m),
            Bz3Error::Memory => f.write_str("not enough memory for the bz3 stage"),
        }
    }
}

fn bad(m: &'static str) -> Bz3Error {
    Bz3Error::Data(Cow::Borrowed(m))
}

/// bzip3's `bz3_bound`: the largest compressed block for `n` input bytes.
pub const fn bound(n: usize) -> usize {
    n + n / 50 + 32
}

/// Bytes the decoder for blocks of up to `block` bytes holds: the compressed-block buffer, the
/// library's swap buffer and suffix array (`bound(block) + 128` 32-bit entries), its tables,
/// and one decoded block given back.
pub const fn memory_for(block: usize) -> usize {
    block + 6 * bound(block) + 512 + STATE_EXTRA
}

/// The library's version text ("1.5.5").
pub fn version() -> String {
    // SAFETY: returns a pointer to a static NUL-terminated string.
    unsafe { std::ffi::CStr::from_ptr(bz3_version()) }
        .to_string_lossy()
        .into_owned()
}

fn u32le(b: &[u8]) -> usize {
    u32::from_le_bytes([b[0], b[1], b[2], b[3]]) as usize
}

/// Checks the 9-byte file header; gives the stream's block size.
pub fn parse_header(head: &[u8]) -> Result<usize, Bz3Error> {
    if head.len() < HEADER_LEN {
        return Err(bad("the bz3 data ended inside its header"));
    }
    if &head[..5] != SIGNATURE {
        return Err(bad("not bz3 data, or a kind gitfurl does not handle"));
    }
    let block = u32le(&head[5..9]);
    if !(MIN_BLOCK..=MAX_BLOCK).contains(&block) {
        return Err(bad("bad bz3 header (block size out of range)"));
    }
    Ok(block)
}

/// A decoder for one stream: the library's state and the compressed-block buffer.
pub struct Decoder {
    state: *mut Bz3State,
    buf: Vec<u8>,
    /// The stream header's block size, and the largest block this decoder accepts (at most
    /// the header's; the caller's cap may lower it).
    header_block: usize,
    block: usize,
    /// The block being filled: compressed size, decoded size, bytes copied so far.
    pending: Option<(usize, usize)>,
    filled: usize,
    /// Decoded bytes of the last block (at the start of the buffer).
    last: usize,
}

// SAFETY: the state is owned by this value alone and the library keeps no thread-local data.
unsafe impl Send for Decoder {}
// SAFETY: every call into the library takes `&mut self`; the `&self` methods read only Rust
// fields, so shared references never reach the state.
unsafe impl Sync for Decoder {}

impl Drop for Decoder {
    fn drop(&mut self) {
        // SAFETY: made by bz3_new, freed once.
        unsafe { bz3_free(self.state) }
    }
}

impl Decoder {
    /// A decoder for the stream whose header is `head`. Blocks larger than `cap` decoded
    /// bytes are refused (the state is made for at most `cap`, and at least MIN_BLOCK, which
    /// is the smallest state the library makes).
    pub fn new(head: &[u8], cap: usize) -> Result<Decoder, Bz3Error> {
        let header_block = parse_header(head)?;
        let block = header_block.min(cap.clamp(MIN_BLOCK, MAX_BLOCK));
        let size = bound(block);
        let mut buf = Vec::new();
        buf.try_reserve_exact(size).map_err(|_| Bz3Error::Memory)?;
        buf.resize(size, 0);
        // SAFETY: block is within the library's range (checked above), so it is an i32.
        let state = unsafe { bz3_new(block as i32) };
        if state.is_null() {
            return Err(Bz3Error::Memory);
        }
        Ok(Decoder {
            state,
            buf,
            header_block,
            block,
            pending: None,
            filled: 0,
            last: 0,
        })
    }

    /// The largest decoded block accepted.
    pub fn block(&self) -> usize {
        self.block
    }

    /// Checks a chunk header and starts its block; gives (compressed size, decoded size).
    pub fn begin(&mut self, head: &[u8]) -> Result<(usize, usize), Bz3Error> {
        if head.len() != CHUNK_HEADER_LEN {
            return Err(bad("the bz3 data ended inside a block header"));
        }
        let (csize, orig) = (u32le(&head[0..4]), u32le(&head[4..8]));
        if orig > self.header_block || csize > bound(self.header_block) {
            return Err(bad(
                "bad bz3 block header (larger than the stream's block size)",
            ));
        }
        if orig > self.block || csize > bound(self.block) {
            return Err(bad("a bz3 block larger than the files it holds"));
        }
        // A block's own header: CRC-32C and BWT index (8 bytes), then a model byte unless it
        // is a block under 64 bytes, stored as it is.
        if csize < 8 || (orig >= 64 && csize < 9) {
            return Err(bad("bad bz3 block header (too short)"));
        }
        self.pending = Some((csize, orig));
        self.filled = 0;
        self.last = 0;
        Ok((csize, orig))
    }

    /// Copies the next piece of the block's compressed bytes; gives how many are still
    /// wanted. More than the block's compressed size is refused.
    pub fn feed(&mut self, piece: &[u8]) -> Result<usize, Bz3Error> {
        let (csize, _) = self
            .pending
            .ok_or_else(|| bad("no bz3 block was started"))?;
        if piece.len() > csize - self.filled {
            return Err(bad("more bz3 data than the block holds"));
        }
        self.buf[self.filled..self.filled + piece.len()].copy_from_slice(piece);
        self.filled += piece.len();
        Ok(csize - self.filled)
    }

    /// Decodes the block whose bytes were fed; gives its decoded bytes.
    pub fn finish(&mut self) -> Result<&[u8], Bz3Error> {
        let (csize, orig) = self
            .pending
            .take()
            .ok_or_else(|| bad("no bz3 block was started"))?;
        if self.filled != csize {
            return Err(bad("the bz3 data ended inside a block"));
        }
        // SAFETY: buf is bound(block) bytes long and holds csize <= bound(block) bytes; the
        // state was made for `block` and orig <= block (checked in begin), so every size the
        // library writes within (orig, the LZP and RLE sizes it checks against
        // bound(block)) fits the buffer.
        let n = unsafe {
            bz3_decode_block(
                self.state,
                self.buf.as_mut_ptr(),
                self.buf.len(),
                csize as i32,
                orig as i32,
            )
        };
        if n < 0 {
            // SAFETY: the state is valid.
            let code = unsafe { bz3_last_error(self.state) };
            return Err(bad(match code {
                -3 => "a damaged bz3 block (its checksum does not match)",
                -2 => "a damaged bz3 block (its transform could not be undone)",
                _ => "a damaged bz3 block",
            }));
        }
        if n as usize != orig {
            return Err(bad("a damaged bz3 block (wrong size)"));
        }
        self.last = orig;
        Ok(&self.buf[..orig])
    }

    /// The last block's decoded bytes (empty until a block is decoded, and after begin).
    pub fn last(&self) -> &[u8] {
        &self.buf[..self.last]
    }
}

/// Decodes a whole stream held in memory (the tests and Python's helper): at most `limit`
/// bytes of output (no block is decoded once that much was given), blocks of up to `cap`.
pub fn decode(data: &[u8], cap: usize, limit: usize) -> Result<Vec<u8>, Bz3Error> {
    let mut dec = Decoder::new(data, cap)?;
    let mut at = HEADER_LEN;
    let mut out = Vec::new();
    while at < data.len() && out.len() < limit {
        let head = &data[at..data.len().min(at + CHUNK_HEADER_LEN)];
        let (csize, _) = dec.begin(head)?;
        at += CHUNK_HEADER_LEN;
        let end = data.len().min(at + csize);
        dec.feed(&data[at..end])?;
        at = end;
        let block = dec.finish()?;
        let take = block.len().min(limit - out.len());
        out.try_reserve(take).map_err(|_| Bz3Error::Memory)?;
        out.extend_from_slice(&block[..take]);
    }
    Ok(out)
}

/// The tests' encoder: bzip3's file format with the library's own block encoder.
#[cfg(test)]
pub fn encode_for_tests(data: &[u8], block: usize) -> Vec<u8> {
    let state = unsafe { bz3_new(block as i32) };
    assert!(!state.is_null());
    let mut out = SIGNATURE.to_vec();
    out.extend_from_slice(&(block as u32).to_le_bytes());
    let mut buf = vec![0u8; bound(block)];
    for piece in data.chunks(block) {
        buf[..piece.len()].copy_from_slice(piece);
        // SAFETY: buf holds bound(block) bytes and piece.len() <= block.
        let n = unsafe { bz3_encode_block(state, buf.as_mut_ptr(), piece.len() as i32) };
        assert!(n >= 0);
        out.extend_from_slice(&(n as u32).to_le_bytes());
        out.extend_from_slice(&(piece.len() as u32).to_le_bytes());
        out.extend_from_slice(&buf[..n as usize]);
    }
    unsafe { bz3_free(state) };
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    const KIB: usize = 1024;

    /// Deterministic bytes: xorshift64*.
    fn noise(n: usize, seed: u64) -> Vec<u8> {
        let mut x = seed | 1;
        (0..n)
            .map(|_| {
                x ^= x >> 12;
                x ^= x << 25;
                x ^= x >> 27;
                (x.wrapping_mul(0x2545_F491_4F6C_DD1D) >> 56) as u8
            })
            .collect()
    }

    fn text(n: usize) -> Vec<u8> {
        let words = [
            "alpha ", "beta ", "gamma ", "delta\n", "epsilon ", "zeta ", "eta, ", "theta. ",
        ];
        let r = noise(n, 7);
        let mut out = Vec::with_capacity(n + 16);
        let mut i = 0;
        while out.len() < n {
            out.extend_from_slice(words[r[i % r.len()] as usize % words.len()].as_bytes());
            i += 1;
        }
        out.truncate(n);
        out
    }

    /// Long repeats (LZP finds them) with some noise between.
    fn repeats(n: usize) -> Vec<u8> {
        let unit = noise(3000, 11);
        let mut out = Vec::with_capacity(n);
        let mut k = 0u64;
        while out.len() < n {
            out.extend_from_slice(&unit);
            out.extend_from_slice(&noise(17, k));
            k += 1;
        }
        out.truncate(n);
        out
    }

    fn cases() -> Vec<(&'static str, Vec<u8>, usize)> {
        vec![
            ("empty", Vec::new(), MIN_BLOCK),
            ("one", vec![42], MIN_BLOCK),
            ("63", noise(63, 1), MIN_BLOCK),
            ("64", noise(64, 2), MIN_BLOCK),
            ("zeros", vec![0; 300 * KIB], MIN_BLOCK),
            ("text", text(200 * KIB), MIN_BLOCK),
            ("text exact blocks", text(2 * MIN_BLOCK), MIN_BLOCK),
            ("text one big block", text(300 * KIB), 1 << 20),
            ("repeats", repeats(400 * KIB), 128 * KIB),
            ("noise", noise(150 * KIB, 3), MIN_BLOCK),
            ("tail under 64", text(MIN_BLOCK + 10), MIN_BLOCK),
        ]
    }

    #[test]
    fn round_trips() {
        for (name, data, block) in cases() {
            let enc = encode_for_tests(&data, block);
            let out = decode(&enc, MAX_BLOCK, usize::MAX).unwrap();
            assert_eq!(out, data, "{name}");
            // a piece at a time, in odd sizes
            let mut dec = Decoder::new(&enc, MAX_BLOCK).unwrap();
            assert_eq!(dec.block(), block);
            let mut at = HEADER_LEN;
            let mut got = Vec::new();
            while at < enc.len() {
                let (csize, orig) = dec.begin(&enc[at..at + 8]).unwrap();
                at += 8;
                let end = at + csize;
                for piece in enc[at..end].chunks(777) {
                    dec.feed(piece).unwrap();
                }
                at = end;
                let b = dec.finish().unwrap();
                assert_eq!(b.len(), orig);
                got.extend_from_slice(b);
            }
            assert_eq!(got, data, "{name}");
        }
    }

    #[test]
    fn the_library_is_1_5_5() {
        assert_eq!(version(), "1.5.5");
    }

    #[test]
    fn a_limit_ends_the_output() {
        let data = text(300 * KIB);
        let enc = encode_for_tests(&data, MIN_BLOCK);
        for limit in [0, 1, 1000, MIN_BLOCK, MIN_BLOCK + 1, data.len()] {
            assert_eq!(decode(&enc, MAX_BLOCK, limit).unwrap(), data[..limit]);
        }
    }

    #[test]
    fn the_cap_refuses_larger_blocks() {
        let data = text(300 * KIB);
        let enc = encode_for_tests(&data, 1 << 20);
        // the state is made for the cap; the 300 KiB block is larger
        let mut dec = Decoder::new(&enc, 100 * KIB).unwrap();
        assert_eq!(dec.block(), 100 * KIB);
        assert_eq!(
            dec.begin(&enc[9..17]),
            Err(bad("a bz3 block larger than the files it holds"))
        );
        // a cap under the format's minimum still makes the smallest state
        assert_eq!(Decoder::new(&enc, 10).unwrap().block(), MIN_BLOCK);
        assert_eq!(decode(&enc, 300 * KIB, usize::MAX).unwrap(), data);
    }

    #[test]
    fn bad_headers() {
        let enc = encode_for_tests(&text(1000), MIN_BLOCK);
        assert!(Decoder::new(&enc[..8], MAX_BLOCK).is_err());
        let mut d = enc.clone();
        d[0] = b'b';
        assert_eq!(
            decode(&d, MAX_BLOCK, usize::MAX),
            Err(bad("not bz3 data, or a kind gitfurl does not handle"))
        );
        for size in [0usize, MIN_BLOCK - 1, MAX_BLOCK + 1, u32::MAX as usize] {
            let mut d = enc.clone();
            d[5..9].copy_from_slice(&(size as u32).to_le_bytes());
            assert_eq!(
                decode(&d, MAX_BLOCK, usize::MAX),
                Err(bad("bad bz3 header (block size out of range)")),
                "{size}"
            );
        }
        // chunk sizes over the header's block size
        let mut dec = Decoder::new(&enc, MAX_BLOCK).unwrap();
        let mut h = [0u8; 8];
        h[4..].copy_from_slice(&((MIN_BLOCK + 1) as u32).to_le_bytes());
        h[..4].copy_from_slice(&100u32.to_le_bytes());
        assert!(dec.begin(&h).is_err());
        h[..4].copy_from_slice(&((bound(MIN_BLOCK) + 1) as u32).to_le_bytes());
        h[4..].copy_from_slice(&100u32.to_le_bytes());
        assert!(dec.begin(&h).is_err());
        // too short for a block's own header
        h[..4].copy_from_slice(&7u32.to_le_bytes());
        h[4..].copy_from_slice(&0u32.to_le_bytes());
        assert!(dec.begin(&h).is_err());
        h[..4].copy_from_slice(&8u32.to_le_bytes());
        h[4..].copy_from_slice(&64u32.to_le_bytes());
        assert!(dec.begin(&h).is_err());
        // a cut chunk header, a feed past the block, a finish before it is full
        assert!(dec.begin(&h[..5]).is_err());
        let (csize, _) = dec.begin(&enc[9..17]).unwrap();
        assert!(dec.feed(&vec![0; csize + 1]).is_err());
        dec.feed(&enc[17..17 + csize - 1]).unwrap();
        assert_eq!(dec.finish(), Err(bad("the bz3 data ended inside a block")));
        assert!(dec.finish().is_err());
        assert!(dec.feed(b"x").is_err());
    }

    #[test]
    fn a_frame_format_stream_is_refused() {
        // bz3_compress's frame: the header has a block count after the block size
        let enc = encode_for_tests(&text(5000), MIN_BLOCK);
        let mut frame = enc[..9].to_vec();
        frame.extend_from_slice(&1u32.to_le_bytes());
        frame.extend_from_slice(&enc[9..]);
        assert!(decode(&frame, MAX_BLOCK, usize::MAX).is_err());
    }

    #[test]
    fn a_small_block_by_hand() {
        // a block under 64 bytes: CRC-32C (bzip3 starts it at 1, with no final inversion),
        // the index -1 and the bytes as they are
        let data = b"hello, bz3";
        let mut crc: u32 = 1;
        for &b in data.iter() {
            crc ^= b as u32;
            for _ in 0..8 {
                crc = if crc & 1 != 0 {
                    (crc >> 1) ^ 0x82F6_3B78
                } else {
                    crc >> 1
                };
            }
        }
        let mut s = SIGNATURE.to_vec();
        s.extend_from_slice(&(MIN_BLOCK as u32).to_le_bytes());
        s.extend_from_slice(&((data.len() + 8) as u32).to_le_bytes());
        s.extend_from_slice(&(data.len() as u32).to_le_bytes());
        s.extend_from_slice(&crc.to_le_bytes());
        s.extend_from_slice(&u32::MAX.to_le_bytes());
        s.extend_from_slice(data);
        assert_eq!(decode(&s, MAX_BLOCK, usize::MAX).unwrap(), data);
        assert_eq!(s, encode_for_tests(data, MIN_BLOCK));
        let n = s.len();
        s[n - 1] ^= 1;
        assert_eq!(
            decode(&s, MAX_BLOCK, usize::MAX),
            Err(bad("a damaged bz3 block (its checksum does not match)"))
        );
    }

    #[test]
    fn damaged_streams_fail_cleanly() {
        let streams: Vec<(Vec<u8>, usize)> = cases()
            .into_iter()
            .filter(|(_, d, _)| d.len() <= 200 * KIB)
            .map(|(_, d, b)| (encode_for_tests(&d, b), d.len()))
            .collect();
        let mut r = noise(1 << 16, 99).into_iter().cycle();
        let mut next = move |n: usize| -> usize {
            let v = (r.next().unwrap() as usize) << 16
                | (r.next().unwrap() as usize) << 8
                | r.next().unwrap() as usize;
            v % n.max(1)
        };
        let mut refused = 0;
        for i in 0..1500 {
            let (enc, size) = &streams[i % streams.len()];
            let mut d = enc.clone();
            match i % 4 {
                0 => {
                    for _ in 0..1 + next(4) {
                        let at = next(d.len());
                        d[at] ^= 1 << next(8);
                    }
                }
                1 => {
                    let at = next(d.len());
                    d[at] = next(256) as u8;
                }
                2 => d.truncate(next(d.len() + 1)),
                _ => {
                    let at = next(d.len() + 1);
                    let extra: Vec<u8> = (0..1 + next(8)).map(|_| next(256) as u8).collect();
                    d.splice(at..at, extra);
                }
            }
            match decode(&d, MAX_BLOCK, usize::MAX) {
                Ok(out) => assert!(out.len() <= *size),
                Err(_) => refused += 1,
            }
        }
        assert!(refused > 1000, "{refused}");
    }

    /// Writes the committed Python fixtures (tests/fixtures/bz3): synthetic inputs made here,
    /// encoded with bzip3's own library. Run by hand, from native/gitfurl-codecs:
    /// `GITFURL_BZ3_FIXTURES=../../tests/fixtures/bz3 cargo test --release
    /// bz3::tests::write_fixtures -- --ignored`
    #[test]
    #[ignore]
    fn write_fixtures() {
        let dir = std::path::PathBuf::from(std::env::var("GITFURL_BZ3_FIXTURES").unwrap());
        std::fs::create_dir_all(&dir).unwrap();
        let sets: [(&str, Vec<u8>, usize); 5] = [
            ("empty", Vec::new(), MIN_BLOCK),
            ("text_200k", text(200 * KIB), MIN_BLOCK),
            ("repeats_400k", repeats(400 * KIB), 128 * KIB),
            ("zeros_300k", vec![0; 300 * KIB], 1 << 20),
            ("noise_20k", noise(20 * KIB, 3), MIN_BLOCK),
        ];
        for (name, data, block) in sets {
            let enc = encode_for_tests(&data, block);
            assert_eq!(decode(&enc, MAX_BLOCK, usize::MAX).unwrap(), data);
            std::fs::write(dir.join(format!("{name}.cmp")), &enc).unwrap();
            std::fs::write(dir.join(format!("{name}.data")), &data).unwrap();
        }
    }

    #[test]
    fn memory_for_counts_the_state() {
        assert_eq!(bound(MIN_BLOCK), MIN_BLOCK + MIN_BLOCK / 50 + 32);
        // about 7 times the block, and over the library's own count (bz3_min_memory_needed:
        // the state, swap buffer, suffix array and LZP table) plus a buffer and a block
        let b = 16 << 20;
        let lib = bound(b) + 4 * (bound(b) + 128) + (4 << 18) + 160 * KIB;
        assert!(memory_for(b) >= lib + bound(b) + b);
        assert!(memory_for(b) < 8 * b);
    }
}
