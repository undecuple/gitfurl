//! LZ4 1.8.3's block compressors, for the precomp stage's exact rebuild of LZ4 pieces.
//!
//! The C sources are LZ4's own release v1.8.3 (vendor/lz4-1.8.3, BSD-2-Clause), compiled by
//! build.rs. XTool 0.7.9 restores an lz4 or lz4hc piece that is one block (no split) with one
//! call, `LZ4_compress_fast` or `LZ4_compress_HC`, whose destination capacity is
//! `LZ4F_compressFrameBound(size, NULL)`; [`frame_bound`] gives that capacity. The output
//! depends on the capacity only when it is smaller than `LZ4_compressBound(size)`.
//!
//! This is the crate's only module with `unsafe`: the calls into the C library. Each call is
//! given a source slice and a destination buffer of exactly the length it is told.

use std::os::raw::{c_char, c_int, c_void};

extern "C" {
    fn LZ4_versionNumber() -> c_int;
    fn LZ4_compressBound(input_size: c_int) -> c_int;
    fn LZ4_compress_fast(
        src: *const c_char,
        dst: *mut c_char,
        src_size: c_int,
        dst_capacity: c_int,
        acceleration: c_int,
    ) -> c_int;
    fn LZ4_compress_HC(
        src: *const c_char,
        dst: *mut c_char,
        src_size: c_int,
        dst_capacity: c_int,
        level: c_int,
    ) -> c_int;
    fn LZ4_decompress_safe(
        src: *const c_char,
        dst: *mut c_char,
        compressed_size: c_int,
        dst_capacity: c_int,
    ) -> c_int;
    fn LZ4F_compressFrameBound(src_size: usize, prefs: *const c_void) -> usize;
}

/// LZ4_MAX_INPUT_SIZE of lz4.h: the largest input LZ4 compresses.
pub const MAX_INPUT: usize = 0x7E00_0000;

/// The library's version as a number (10803 for 1.8.3).
pub fn version() -> i32 {
    // SAFETY: no arguments, returns a constant.
    unsafe { LZ4_versionNumber() }
}

/// LZ4_compressBound: the largest block output for `n` input bytes (0 above MAX_INPUT).
pub fn compress_bound(n: usize) -> usize {
    if n > MAX_INPUT {
        return 0;
    }
    // SAFETY: pure arithmetic on its argument.
    unsafe { LZ4_compressBound(n as c_int) as usize }
}

/// LZ4F_compressFrameBound(n, NULL): the destination capacity XTool passes.
pub fn frame_bound(n: usize) -> usize {
    // SAFETY: NULL preferences are allowed (the defaults); pure arithmetic.
    unsafe { LZ4F_compressFrameBound(n, std::ptr::null()) }
}

#[derive(Debug, PartialEq, Eq)]
pub enum Lz4Error {
    /// The input is longer than LZ4 compresses.
    TooLong,
    /// The destination capacity is 0, above i32, or above what any input of this size needs.
    Capacity,
    /// LZ4 returned 0: the output did not fit in the capacity.
    NoFit,
}

impl std::fmt::Display for Lz4Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(match self {
            Lz4Error::TooLong => "an lz4 input longer than LZ4 compresses",
            Lz4Error::Capacity => "an lz4 output capacity out of range",
            Lz4Error::NoFit => "the lz4 output did not fit in its capacity",
        })
    }
}

fn check(data: &[u8], capacity: usize) -> Result<(), Lz4Error> {
    if data.len() > MAX_INPUT {
        return Err(Lz4Error::TooLong);
    }
    let most = frame_bound(data.len()).max(compress_bound(data.len()));
    if capacity == 0 || capacity > most || capacity > i32::MAX as usize {
        return Err(Lz4Error::Capacity);
    }
    Ok(())
}

/// A source pointer LZ4 can do arithmetic on. An empty slice's pointer is dangling (address
/// 1 for u8), and LZ4 1.8.3's level 10-12 parser computes `end - 12` before checking the size,
/// which wraps around from there and reads at random; an empty input gets a real address.
fn src_ptr(data: &[u8]) -> *const c_char {
    static EMPTY: [u8; 16] = [0; 16];
    if data.is_empty() {
        EMPTY.as_ptr() as *const c_char
    } else {
        data.as_ptr() as *const c_char
    }
}

fn finish(mut out: Vec<u8>, n: c_int) -> Result<Vec<u8>, Lz4Error> {
    if n <= 0 {
        return Err(Lz4Error::NoFit);
    }
    out.truncate(n as usize);
    Ok(out)
}

/// `LZ4_compress_HC(data, dst, len, capacity, level)`: one block. `capacity` is at most
/// max(frame_bound(len), compress_bound(len)).
pub fn compress_hc(data: &[u8], level: i32, capacity: usize) -> Result<Vec<u8>, Lz4Error> {
    check(data, capacity)?;
    let mut out = vec![0u8; capacity];
    // SAFETY: src is `data` (len checked <= MAX_INPUT; see src_ptr), dst is `out` of exactly
    // `capacity` bytes (1..=i32::MAX); LZ4 writes at most dst_capacity bytes, keeps no pointer.
    let n = unsafe {
        LZ4_compress_HC(
            src_ptr(data),
            out.as_mut_ptr() as *mut c_char,
            data.len() as c_int,
            capacity as c_int,
            level as c_int,
        )
    };
    finish(out, n)
}

/// `LZ4_compress_fast(data, dst, len, capacity, acceleration)`: one block.
pub fn compress_fast(data: &[u8], acceleration: i32, capacity: usize) -> Result<Vec<u8>, Lz4Error> {
    check(data, capacity)?;
    let mut out = vec![0u8; capacity];
    // SAFETY: as in compress_hc.
    let n = unsafe {
        LZ4_compress_fast(
            src_ptr(data),
            out.as_mut_ptr() as *mut c_char,
            data.len() as c_int,
            capacity as c_int,
            acceleration as c_int,
        )
    };
    finish(out, n)
}

/// `LZ4_decompress_safe` into at most `limit` bytes (the tests' round trips). None when the
/// block is damaged or gives more than `limit` bytes.
pub fn decompress(data: &[u8], limit: usize) -> Option<Vec<u8>> {
    if data.len() > i32::MAX as usize || limit > i32::MAX as usize {
        return None;
    }
    let mut out = vec![0u8; limit.max(1)];
    // SAFETY: LZ4_decompress_safe reads at most compressed_size bytes of `data` and writes at
    // most dst_capacity bytes of `out`, whatever the input holds.
    let n = unsafe {
        LZ4_decompress_safe(
            src_ptr(data),
            out.as_mut_ptr() as *mut c_char,
            data.len() as c_int,
            limit as c_int,
        )
    };
    if n < 0 {
        return None;
    }
    out.truncate(n as usize);
    Some(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample(n: usize, seed: u32) -> Vec<u8> {
        // Words from a small alphabet with some noise: compressible, not trivial.
        let mut x = seed;
        let mut v = Vec::with_capacity(n);
        while v.len() < n {
            x = x.wrapping_mul(1_103_515_245).wrapping_add(12_345);
            let k = (x >> 16) % 7;
            v.extend_from_slice(
                &b"alpha beta gamma delta epsilon zeta eta "[k as usize * 5..][..5],
            );
            if x & 0x100 != 0 {
                v.push((x >> 24) as u8);
            }
        }
        v.truncate(n);
        v
    }

    #[test]
    fn version_is_1_8_3() {
        assert_eq!(version(), 10803);
    }

    #[test]
    fn round_trips() {
        for (n, seed) in [
            (0usize, 1u32),
            (1, 2),
            (13, 3),
            (4096, 4),
            (131_072, 5),
            (300_001, 6),
        ] {
            let d = sample(n, seed);
            for level in [1, 3, 9, 12] {
                let c = compress_hc(&d, level, frame_bound(n)).unwrap();
                assert_eq!(decompress(&c, n).unwrap(), d);
            }
            for accel in [1, 4] {
                let c = compress_fast(&d, accel, frame_bound(n)).unwrap();
                assert_eq!(decompress(&c, n).unwrap(), d);
            }
        }
    }

    #[test]
    fn capacity_rules() {
        let d = sample(1000, 7);
        assert_eq!(compress_hc(&d, 12, 0), Err(Lz4Error::Capacity));
        assert_eq!(
            compress_hc(&d, 12, frame_bound(1000) + 1),
            Err(Lz4Error::Capacity)
        );
        assert_eq!(compress_hc(&d, 12, 4), Err(Lz4Error::NoFit));
        // A capacity at or above compress_bound gives the same block.
        let a = compress_hc(&d, 12, compress_bound(1000)).unwrap();
        assert_eq!(a, compress_hc(&d, 12, frame_bound(1000)).unwrap());
        // XTool's capacity is below compress_bound for larger inputs (LZ4's limited path).
        assert!(frame_bound(131_072) < compress_bound(131_072));
    }
}
