//! The inverse block transforms of a normal grzip block (BWT, fast and strong, and ST4), LZP
//! and the delta/record filter. Every index taken from the data is checked first.

use std::collections::HashMap;

use super::{bad, zeroed, GrzipError};

type R<T> = Result<T, GrzipError>;

/// C[c]: bytes of `l` smaller than c (C[256] = l.len()).
fn starts(l: &[u8]) -> [u32; 257] {
    let mut count = [0u32; 256];
    for &b in l {
        count[b as usize] += 1;
    }
    let mut c = [0u32; 257];
    for i in 0..256 {
        c[i + 1] = c[i] + count[i];
    }
    c
}

/// lf[k] = C[l[k]] + (occurrences of l[k] before k), with every C[c] raised by `plus`.
fn lf_map(l: &[u8], plus: u32) -> R<Vec<u32>> {
    let c = starts(l);
    let mut next = [0u32; 256];
    for i in 0..256 {
        next[i] = c[i] + plus;
    }
    let mut lf = zeroed::<u32>(l.len())?;
    for (k, &b) in l.iter().enumerate() {
        lf[k] = next[b as usize];
        next[b as usize] += 1;
    }
    Ok(lf)
}

/// The inverse BWT; `index` is the block's transform index (bit 30: the strong variant).
pub fn inverse_bwt(l: &[u8], index: u32) -> R<Vec<u8>> {
    let n = l.len();
    let mut out = zeroed::<u8>(n)?;
    if index & 0x4000_0000 == 0 {
        let mut p = index as usize;
        if p >= n {
            return Err(bad("damaged grzip data (a bad transform index)"));
        }
        // each row's byte and successor in one word: one memory access per step
        let mut lf = lf_map(l, 0)?;
        for (v, &b) in lf.iter_mut().zip(l) {
            *v = *v << 8 | b as u32;
        }
        for i in (0..n).rev() {
            let e = lf[p];
            out[i] = e as u8;
            p = (e >> 8) as usize;
        }
        return Ok(out);
    }
    // strong: n + 1 rows, the sentinel's row `p` has no byte
    let p = (index & 0x3FFF_FFFF) as usize;
    if p > n {
        return Err(bad("damaged grzip data (a bad transform index)"));
    }
    let lf = lf_map(l, 1)?;
    let mut r = 0usize;
    for i in (0..n).rev() {
        let k = match r.cmp(&p) {
            std::cmp::Ordering::Less => r,
            std::cmp::Ordering::Equal => {
                return Err(bad("damaged grzip data (a bad transform index)"))
            }
            std::cmp::Ordering::Greater => r - 1,
        };
        out[i] = l[k];
        r = lf[k] as usize;
    }
    Ok(out)
}

/// The inverse ST4 (positions sorted by their 4 preceding bytes); `index` is the row of the
/// block's last byte.
pub fn inverse_st4(l: &[u8], index: u32) -> R<Vec<u8>> {
    let n = l.len();
    let cur = index as usize;
    if cur >= n {
        return Err(bad("damaged grzip data (a bad transform index)"));
    }
    let c = starts(l);
    let mut lf = lf_map(l, 0)?;
    // context groups: rows sharing their first 1, then 2, then 3 context bytes
    let mut start = zeroed::<bool>(n)?;
    for b in 0..256 {
        if c[b + 1] > c[b] {
            start[c[b] as usize] = true;
        }
    }
    let mut stamp;
    for _ in 0..2 {
        let mut next = zeroed::<bool>(n)?;
        stamp = [0; 256];
        let mut gid = 0u32;
        for k in 0..n {
            gid += u32::from(start[k]);
            let b = l[k] as usize;
            if stamp[b] != gid {
                stamp[b] = gid;
                next[lf[k] as usize] = true;
            }
        }
        start = next;
    }
    // head[k]: the first row of k's 3-group with the same byte
    let mut head = zeroed::<u32>(n)?;
    let mut first = [0u32; 256];
    stamp = [0; 256];
    let mut gid = 0u32;
    for k in 0..n {
        gid += u32::from(start[k]);
        let b = l[k] as usize;
        if stamp[b] != gid {
            stamp[b] = gid;
            first[b] = k as u32;
        }
        // the head row and the row's byte in one word: one access per step for both
        head[k] = first[b] << 8 | b as u32;
    }
    drop(start);
    let mut out = zeroed::<u8>(n)?;
    let mut e = head[cur];
    for o in out.iter_mut() {
        let h = (e >> 8) as usize;
        let nxt = lf[h] as usize;
        if nxt >= n {
            return Err(bad("damaged grzip data (a bad transform index)"));
        }
        lf[h] += 1;
        e = head[nxt];
        *o = e as u8;
    }
    Ok(out)
}

/// LZP's table of positions: a plain array when it has at most 16 entries per byte of the block
/// (or of 4096 bytes), otherwise a map of only the entries used (at most one per byte). Either
/// way the work space of a small block is small, whatever hash bits its header names.
enum Positions {
    Dense(Vec<u32>),
    Sparse(HashMap<u32, u32>),
}

impl Positions {
    fn new(hb: u32, orig: usize) -> R<Self> {
        if (1usize << hb) <= orig.max(1 << 12).saturating_mul(16) {
            Ok(Positions::Dense(zeroed::<u32>(1usize << hb)?))
        } else {
            Ok(Positions::Sparse(HashMap::new()))
        }
    }

    /// The position stored under `h` (0: none), replaced by `t`.
    fn swap(&mut self, h: u32, t: u32) -> R<u32> {
        match self {
            Positions::Dense(v) => Ok(std::mem::replace(&mut v[h as usize], t)),
            Positions::Sparse(m) => {
                m.try_reserve(1).map_err(|_| GrzipError::Memory)?;
                Ok(m.insert(h, t).unwrap_or(0))
            }
        }
    }
}

/// Undoes LZP; `hb` hash bits, `ml` minimum match length, `orig` the size wanted.
pub fn unlzp(u: &[u8], ml: u32, hb: u32, orig: usize) -> R<Vec<u8>> {
    if hb > super::MAX_HASH_BITS || ml == 0 {
        // a minimum length of 0 would make a match of total 1 copy nothing
        return Err(bad("grzip LZP settings gitfurl does not handle"));
    }
    let mut out = zeroed::<u8>(0)?;
    out.try_reserve_exact(orig)
        .map_err(|_| GrzipError::Memory)?;
    let head = u.len().min(4);
    out.extend_from_slice(&u[..head]);
    let mask = ((1u64 << hb) - 1) as u32;
    let mut table = Positions::new(hb, orig)?;
    let mut i = head;
    while i < u.len() {
        let t = out.len();
        let ctx = u32::from_be_bytes([out[t - 4], out[t - 3], out[t - 2], out[t - 1]]);
        let h = ((ctx >> 15) ^ ctx ^ (ctx >> 3)) & mask;
        let rf = table.swap(h, t as u32)? as usize;
        let b = u[i];
        i += 1;
        if rf == 0 || b != 0xF2 {
            if t >= orig {
                return Err(bad("damaged grzip data (more bytes than the block holds)"));
            }
            out.push(b);
            continue;
        }
        let mut total = 0u64;
        loop {
            let b = *u
                .get(i)
                .ok_or_else(|| bad("damaged grzip data (LZP data ended inside a match)"))?;
            i += 1;
            total += (b ^ 0x0C) as u64;
            if b != 0xF3 {
                break;
            }
        }
        let len = if total == 0 {
            if t >= orig {
                return Err(bad("damaged grzip data (more bytes than the block holds)"));
            }
            out.push(0xF2);
            continue;
        } else {
            total + ml as u64 - 1
        };
        if len > (orig - t) as u64 {
            return Err(bad("damaged grzip data (more bytes than the block holds)"));
        }
        // a match copies at least one byte, from a position before the end of the output
        if len == 0 || rf >= t {
            return Err(bad("damaged grzip data (a bad LZP match)"));
        }
        let mut k = len as usize;
        // out[rf..] repeats with period t - rf, so whole periods can be copied at once
        while k > 0 {
            let m = (out.len() - rf).min(k);
            if m == 0 {
                return Err(bad("damaged grzip data (a bad LZP match)"));
            }
            out.extend_from_within(rf..rf + m);
            k -= m;
        }
    }
    if out.len() != orig {
        return Err(bad("damaged grzip data (fewer bytes than the block holds)"));
    }
    Ok(out)
}

/// The inverse delta/record filter of kind `r` (1..=4).
pub fn unfilter(buf: &[u8], r: i32) -> R<Vec<u8>> {
    let size = buf.len();
    let mut out = zeroed::<u8>(size)?;
    match r {
        1 | 2 => {
            let stride = if r == 1 { 2 } else { 4 };
            let mut at = 0;
            for lane in 0..stride {
                let mut j = lane;
                while j < size {
                    out[j] = buf[at];
                    at += 1;
                    j += stride;
                }
            }
        }
        3 => {
            let n = size / 2;
            let mut prev = 0u16;
            for k in 0..n {
                let v = (buf[k] as u16) << 8 | buf[n + k] as u16;
                let d = if v & 1 != 0 { !(v >> 1) } else { v >> 1 };
                prev = prev.wrapping_add(d);
                out[2 * k..2 * k + 2].copy_from_slice(&prev.to_le_bytes());
            }
            if size % 2 == 1 {
                out[size - 1] = buf[2 * n];
            }
        }
        4 => {
            let n = size / 4;
            let mut prev = 0u32;
            for k in 0..n {
                let v = (buf[k] as u32) << 24
                    | (buf[3 * n + k] as u32) << 16
                    | (buf[2 * n + k] as u32) << 8
                    | buf[n + k] as u32;
                let d = if v & 1 != 0 { !(v >> 1) } else { v >> 1 };
                prev = prev.wrapping_add(d);
                out[4 * k..4 * k + 4].copy_from_slice(&prev.to_le_bytes());
            }
            out[4 * n..].copy_from_slice(&buf[4 * n..]);
        }
        _ => return Err(bad("a grzip filter gitfurl does not handle")),
    }
    Ok(out)
}
