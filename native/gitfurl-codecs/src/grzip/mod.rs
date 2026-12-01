//! The grzip stage: a GRZip stream decoder (FreeArc's variant), written from a
//! behaviour-only specification (clean room; no GRZip or FreeArc code was read). A stream is
//! a series of independent blocks, each a 28-byte header and a payload: stored (possibly
//! after LZP), split and filtered (sub-blocks, then a delta/record filter), or normal (an
//! adaptive run coder with an MTF or WFC list, then an inverse BWT or ST4, then LZP).
//!
//! A block decodes to at most MAX_BLOCK bytes, and every size and index read from the data is
//! checked before it is used; large buffers are reserved fallibly (`GrzipError::Memory`).
//! Nothing here panics on bad data.
#![forbid(unsafe_code)]

pub mod ari;
#[cfg(test)]
mod tests;
pub mod transforms;

use std::borrow::Cow;
use std::fmt;

pub const HEADER_LEN: usize = 28;
/// The largest block the encoder writes (8 MiB - 512).
pub const MAX_BLOCK: usize = 8 * 1024 * 1024 - 512;
/// The largest payload accepted: LZP may double a stored block, and a split block holds up
/// to four sub-blocks with their headers.
pub const MAX_PAYLOAD: usize = 2 * MAX_BLOCK + 4 * HEADER_LEN;
/// LZP hash tables over 2^24 entries are refused (the encoder's default is 2^15).
pub const MAX_HASH_BITS: u32 = 24;

#[derive(Debug)]
pub enum GrzipError {
    Data(Cow<'static, str>),
    Memory,
}

impl fmt::Display for GrzipError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            GrzipError::Data(s) => f.write_str(s),
            GrzipError::Memory => f.write_str("not enough memory for the grzip stage"),
        }
    }
}

impl std::error::Error for GrzipError {}

#[inline]
pub(crate) fn bad(s: &'static str) -> GrzipError {
    GrzipError::Data(Cow::Borrowed(s))
}

pub(crate) fn zeroed<T: Clone + Default>(n: usize) -> Result<Vec<T>, GrzipError> {
    let mut v = Vec::new();
    v.try_reserve_exact(n).map_err(|_| GrzipError::Memory)?;
    v.resize(n, T::default());
    Ok(v)
}

type R<T> = Result<T, GrzipError>;

/// A block header's fields.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Header {
    pub orig: usize,
    pub mode: i32,
    pub f8: i32,
    pub f12: i32,
    pub plen: usize,
}

/// Checks a block header (its first HEADER_LEN bytes).
pub fn parse_header(h: &[u8]) -> R<Header> {
    let h = h
        .get(..HEADER_LEN)
        .ok_or_else(|| bad("the grzip data ended inside a block header"))?;
    let w = |i: usize| i32::from_le_bytes([h[i], h[i + 1], h[i + 2], h[i + 3]]);
    if w(20) != 0 || w(24) != 0 {
        return Err(bad("damaged grzip data (a bad block header)"));
    }
    let (orig, plen) = (w(0), w(16));
    if orig < 0 || orig as usize > MAX_BLOCK || plen < 0 || plen as usize > MAX_PAYLOAD {
        return Err(bad("damaged grzip data (a bad block header)"));
    }
    let mode = w(4);
    if mode < -2 {
        return Err(bad("a grzip block of a kind gitfurl does not decode"));
    }
    Ok(Header {
        orig: orig as usize,
        mode,
        f8: w(8),
        f12: w(12),
        plen: plen as usize,
    })
}

/// LZP's (minimum length, hash bits) from a settings word (bits 8..30).
fn lzp_settings(word: i32) -> (u32, u32) {
    let w = word as u32;
    (((w >> 16) & 0x7FFF) % 32767, (w >> 8) & 0xFF)
}

/// One block (`data` starts with its header); returns its output and its whole length.
fn block(data: &[u8], nested: bool) -> R<(Vec<u8>, usize)> {
    let h = parse_header(data)?;
    let len = HEADER_LEN + h.plen;
    let pay = data
        .get(HEADER_LEN..len)
        .ok_or_else(|| bad("the grzip data ended inside a block"))?;
    let out = match h.mode {
        -1 => {
            if h.f8 == 0 {
                if h.plen != h.orig {
                    return Err(bad("damaged grzip data (a bad stored block)"));
                }
                let mut v = zeroed::<u8>(0)?;
                v.try_reserve_exact(pay.len())
                    .map_err(|_| GrzipError::Memory)?;
                v.extend_from_slice(pay);
                v
            } else {
                if h.f8 & 0xFF != 0 || h.f8 < 0 {
                    return Err(bad("damaged grzip data (a bad stored block)"));
                }
                let (ml, hb) = lzp_settings(h.f8);
                transforms::unlzp(pay, ml, hb, h.orig)?
            }
        }
        -2 => {
            if nested {
                return Err(bad(
                    "damaged grzip data (a split block inside a split block)",
                ));
            }
            let r = h.f8;
            let o = h.orig;
            let sizes: Vec<usize> = match r {
                1 | 3 => vec![o / 2, o - o / 2],
                2 | 4 => vec![o / 4, o / 4, o / 4, o - 3 * (o / 4)],
                _ => return Err(bad("a grzip filter gitfurl does not handle")),
            };
            let mut buf = zeroed::<u8>(0)?;
            buf.try_reserve_exact(o).map_err(|_| GrzipError::Memory)?;
            let mut at = 0;
            for want in sizes {
                let rest = pay
                    .get(at..)
                    .ok_or_else(|| bad("damaged grzip data (a bad split block)"))?;
                let (part, used) = block(rest, true)?;
                if part.len() != want {
                    return Err(bad("damaged grzip data (a bad split block)"));
                }
                buf.extend_from_slice(&part);
                at += used;
            }
            if at != pay.len() {
                return Err(bad("damaged grzip data (a bad split block)"));
            }
            transforms::unfilter(&buf, r)?
        }
        mode => normal(&h, mode, pay)?,
    };
    if out.len() != h.orig {
        return Err(bad("damaged grzip data (a block of the wrong size)"));
    }
    Ok((out, len))
}

fn normal(h: &Header, mode: i32, pay: &[u8]) -> R<Vec<u8>> {
    let lzp = (mode >> 8) != 0;
    if h.f8 <= 0 || h.f8 as usize > MAX_BLOCK || (!lzp && h.f8 as usize != h.orig) {
        return Err(bad("damaged grzip data (a bad block header)"));
    }
    let f8 = h.f8 as usize;
    let p = (f8 + 7) & !7;
    let l = ari::decode(pay, p, mode & 4 != 0)?;
    let index = h.f12 as u32;
    let mut t = if mode & 2 != 0 {
        transforms::inverse_st4(&l, index)?
    } else {
        transforms::inverse_bwt(&l, index)?
    };
    drop(l);
    t.truncate(f8);
    if lzp {
        let (ml, hb) = lzp_settings(mode);
        transforms::unlzp(&t, ml, hb, h.orig)
    } else {
        Ok(t)
    }
}

/// One whole block: `data` is its header and payload, nothing more.
pub fn decode_block(data: &[u8]) -> R<Vec<u8>> {
    let (out, used) = block(data, false)?;
    if used != data.len() {
        return Err(bad("damaged grzip data (bytes after a block)"));
    }
    Ok(out)
}

/// A whole stream held in memory, giving at most `limit` bytes: no block is decoded once that
/// much was output (the rest of the data is not read), and the last block is cut to fit.
pub fn decode(data: &[u8], limit: usize) -> R<Vec<u8>> {
    let mut out = Vec::new();
    let mut at = 0;
    while at < data.len() && out.len() < limit {
        let (mut part, used) = block(&data[at..], false)?;
        part.truncate(limit - out.len());
        out.try_reserve(part.len())
            .map_err(|_| GrzipError::Memory)?;
        out.extend_from_slice(&part);
        at += used;
    }
    Ok(out)
}
