//! Rebuilding the MP3 bytes from a frame's field values (Part E): the header and its CRC
//! word, the side information, and the main data (scale factors, big-value pairs, count1
//! quads) written into the run's bit canvas.

use super::frame::{Frame, Gran};
use super::tables::lsf_slen;
use super::tables::{big_table, count1_table, LINBITS, NR_SFB, SFB, SLEN1, SLEN2};
use super::{bad, MpzError, R};

/// The main-data stream of one run (6.2): the frames' slots glued together. Bit positions
/// are counted from the run's first slot; bytes before `base` were already written out.
pub(crate) struct Canvas {
    pub bytes: Vec<u8>,
    pub base: usize,
}

impl Canvas {
    pub(crate) fn new() -> Self {
        Canvas {
            bytes: Vec::new(),
            base: 0,
        }
    }

    /// Ensures byte `at` (absolute) is held.
    fn reach(&mut self, at: usize) -> R<()> {
        let need = at + 1 - self.base;
        if need > self.bytes.len() {
            self.bytes
                .try_reserve(need - self.bytes.len())
                .map_err(|_| MpzError::Memory)?;
            self.bytes.resize(need, 0);
        }
        Ok(())
    }

    /// ORs the `n` low bits of `v` at bit position `pos`, most significant first.
    pub(crate) fn put(&mut self, pos: i64, n: u32, v: u32) -> R<()> {
        if n == 0 {
            return Ok(());
        }
        if pos < 8 * self.base as i64 {
            return Err(bad(
                "damaged mpz data (main data or gap bits before the start of their run)",
            ));
        }
        let end = pos as usize + n as usize;
        self.reach((end - 1) / 8)?;
        for k in 0..n {
            if (v >> (n - 1 - k)) & 1 == 1 {
                let p = pos as usize + k as usize;
                self.bytes[p / 8 - self.base] |= 0x80 >> (p % 8);
            }
        }
        Ok(())
    }

    /// Clears bits [pos, pos + n) that are held.
    pub(crate) fn clear(&mut self, pos: i64, n: u32) {
        for k in 0..n as i64 {
            let p = pos + k;
            if p < 8 * self.base as i64 {
                continue;
            }
            let i = p as usize / 8 - self.base;
            if let Some(b) = self.bytes.get_mut(i) {
                *b &= !(0x80u8 >> (p % 8));
            }
        }
    }

    /// Clears every byte from byte `at` on (E.4 step 1).
    pub(crate) fn cut(&mut self, at: usize) {
        if at >= self.base {
            self.bytes.truncate(at - self.base);
        }
    }

    /// The byte at absolute position `at` (0 when not held).
    pub(crate) fn byte(&self, at: usize) -> u8 {
        at.checked_sub(self.base)
            .and_then(|i| self.bytes.get(i))
            .copied()
            .unwrap_or(0)
    }

    /// Forgets the bytes before absolute position `at`.
    pub(crate) fn drop_before(&mut self, at: usize) {
        if at > self.base {
            let k = (at - self.base).min(self.bytes.len());
            self.bytes.drain(..k);
            self.base = at;
        }
    }
}

/// A plain MSB-first bit writer (side information).
struct Bits {
    out: Vec<u8>,
    at: usize,
}

impl Bits {
    fn new(len: usize) -> Self {
        Bits {
            out: vec![0; len],
            at: 0,
        }
    }

    fn put(&mut self, n: u32, v: i32) {
        let v = v as u32;
        for k in 0..n {
            if (v >> (n - 1 - k)) & 1 == 1 {
                let p = self.at + k as usize;
                if let Some(b) = self.out.get_mut(p / 8) {
                    *b |= 0x80 >> (p % 8);
                }
            }
        }
        self.at += n as usize;
    }
}

/// MPEG audio CRC-16 (polynomial 0x8005, start 0xFFFF, MSB first).
pub(crate) fn crc16(data: &[u8]) -> u16 {
    let mut crc: u16 = 0xFFFF;
    for &byte in data {
        for k in (0..8).rev() {
            let bit = ((byte >> k) & 1) as u16;
            let top = crc >> 15;
            crc <<= 1;
            if top ^ bit == 1 {
                crc ^= 0x8005;
            }
        }
    }
    crc
}

/// Checks the fields the rebuild needs within their ranges (8, E.9), before anything of
/// the frame is written.
pub(crate) fn check(f: &Frame) -> R<()> {
    if !f.mpeg1() && f.mdb > 255 {
        return Err(bad("damaged mpz data (main_data_begin out of range)"));
    }
    for gr in 0..f.ngr() {
        for ch in 0..f.nch() {
            let g = &f.g[gr][ch];
            if g.big_values > 288 {
                return Err(bad("damaged mpz data (big_values out of range)"));
            }
            let coded = if g.ws == 1 { 2 } else { 3 };
            if g.table_select[..coded].iter().any(|&t| t == 4 || t == 14) {
                return Err(bad(
                    "damaged mpz data (a Huffman table that does not exist)",
                ));
            }
            if g.ws == 0 && g.region0 + g.region1 + 2 > 22 {
                return Err(bad("damaged mpz data (region counts out of range)"));
            }
            if !(0..4096).contains(&g.p23) || !(0..4096).contains(&g.orig_p23) {
                return Err(bad("damaged mpz data (a main-data length out of range)"));
            }
        }
    }
    Ok(())
}

/// The header bytes of a frame: header, CRC word (if protected) and side information.
pub(crate) fn head_bytes(f: &Frame) -> Vec<u8> {
    let mpeg1 = f.mpeg1();
    let (ngr, nch) = (f.ngr(), f.nch());
    let mut s = Bits::new(f.side_len());
    s.put(if mpeg1 { 9 } else { 8 }, f.mdb);
    s.put(f.private_width(), f.private_bits);
    if mpeg1 {
        for ch in 0..nch {
            for band in 0..4 {
                s.put(1, f.scfsi[ch][band]);
            }
        }
    }
    for gr in 0..ngr {
        for ch in 0..nch {
            let g = &f.g[gr][ch];
            s.put(12, if f.raw { g.orig_p23 } else { g.p23 });
            s.put(9, g.big_values);
            s.put(8, g.global_gain);
            s.put(if mpeg1 { 4 } else { 9 }, g.sfc);
            s.put(1, g.ws);
            if g.ws == 1 {
                s.put(2, g.block_type);
                s.put(1, g.mixed);
                s.put(5, g.table_select[0]);
                s.put(5, g.table_select[1]);
                for k in 0..3 {
                    s.put(3, g.subblock_gain[k]);
                }
            } else {
                for k in 0..3 {
                    s.put(5, g.table_select[k]);
                }
                s.put(4, g.region0);
                s.put(3, g.region1);
            }
            if mpeg1 {
                s.put(1, g.preflag);
            }
            s.put(1, g.sf_scale);
            s.put(1, g.c1);
        }
    }
    let side = s.out;
    let h = f.header_bytes();
    let mut out = Vec::with_capacity(f.head_len());
    out.extend_from_slice(&h);
    if f.protection == 0 {
        let mut d = vec![h[2], h[3]];
        d.extend_from_slice(&side);
        out.extend_from_slice(&crc16(&d).to_be_bytes());
    }
    out.extend_from_slice(&side);
    out
}

/// The writer's cursor in the canvas.
struct Writer<'a> {
    c: &'a mut Canvas,
    w: i64,
}

impl Writer<'_> {
    fn put(&mut self, n: u32, v: u32) -> R<()> {
        self.c.put(self.w, n, v)?;
        self.w += n as i64;
        Ok(())
    }
}

/// Writes a modelled frame's main data from bit position `start` (E.8).
pub(crate) fn main_data(f: &Frame, c: &mut Canvas, start: i64) -> R<()> {
    let mut wr = Writer { c, w: start };
    let mpeg1 = f.mpeg1();
    for gr in 0..f.ngr() {
        for ch in 0..f.nch() {
            let g = &f.g[gr][ch];
            let st = wr.w;
            let end = st + g.p23 as i64;
            if mpeg1 && g.p23 == 0 {
                continue;
            }
            if mpeg1 {
                scale_factors_v1(&mut wr, g, &f.scfsi[ch], gr)?;
            } else {
                let is_right = f.mode_ext & 1 == 1 && ch == 1;
                scale_factors_v2(&mut wr, g, is_right)?;
            }
            big_values(&mut wr, g, f.row(), end)?;
            count1(&mut wr, g, end)?;
            while wr.w < end {
                wr.put(1, 1)?;
            }
            wr.w = end;
            wr.c.clear(end, 24);
        }
    }
    Ok(())
}

fn scale_factors_v1(wr: &mut Writer, g: &Gran, scfsi: &[i32; 4], gr: usize) -> R<()> {
    let s1 = SLEN1[g.sfc as usize] as u32;
    let s2 = SLEN2[g.sfc as usize] as u32;
    if g.block_type == 2 {
        let first = if g.mixed == 1 {
            for sfb in 0..8 {
                wr.put(s1, g.l[sfb] as u32)?;
            }
            3
        } else {
            0
        };
        for sfb in first..12 {
            let w = if sfb < 6 { s1 } else { s2 };
            for win in 0..3 {
                wr.put(w, g.s[sfb][win] as u32)?;
            }
        }
    } else {
        for (band, lo, hi) in [(0, 0, 5), (1, 6, 10), (2, 11, 15), (3, 16, 20)] {
            if gr == 1 && scfsi[band] == 1 {
                continue;
            }
            for sfb in lo..=hi {
                let w = if sfb < 11 { s1 } else { s2 };
                wr.put(w, g.l[sfb] as u32)?;
            }
        }
    }
    Ok(())
}

fn scale_factors_v2(wr: &mut Writer, g: &Gran, is_right: bool) -> R<()> {
    let (slen, row, _) = lsf_slen(g.sfc, is_right);
    let bi = if g.block_type != 2 {
        0
    } else if g.mixed == 0 {
        1
    } else {
        2
    };
    let mut j = 0;
    for k in 0..4 {
        for _ in 0..NR_SFB[bi][row][k] {
            wr.put(slen[k] as u32, g.flat[j] as u32)?;
            j += 1;
        }
    }
    Ok(())
}

fn big_values(wr: &mut Writer, g: &Gran, row: usize, end: i64) -> R<()> {
    let n2 = (2 * g.big_values) as usize;
    let b = &SFB[row];
    let r1 = (b[(g.region0 + 1).min(22) as usize] as usize).min(n2);
    let r2 = (b[(g.region0 + g.region1 + 2).min(22) as usize] as usize).min(n2);
    for (j, (lo, hi)) in [(0, r1), (r1, r2), (r2, n2)].into_iter().enumerate() {
        let t = g.table_select[j] as usize;
        if t == 0 {
            continue;
        }
        let Some((codes, dim)) = big_table(t) else {
            return Err(bad(
                "damaged mpz data (a Huffman table that does not exist)",
            ));
        };
        let lb = LINBITS[t] as u32;
        let mut i = lo;
        while i < hi {
            if wr.w >= end {
                return Ok(()); // the later regions and count1 test the same and stop too
            }
            let (x, y) = (g.values[i], g.values[i + 1]);
            let (ax, ay) = (x.unsigned_abs(), y.unsigned_abs());
            let (cx, cy) = (ax.min(15) as usize, ay.min(15) as usize);
            let fits = |a: u32| a < 15 || (lb > 0 && a - 15 < 1 << lb) || (lb == 0 && a == 15);
            if cx >= dim || cy >= dim || !fits(ax) || !fits(ay) {
                return Err(bad(
                    "damaged mpz data (a value too large for its Huffman table)",
                ));
            }
            let (code, len) = codes[cx * dim + cy];
            wr.put(len as u32, code)?;
            if ax >= 15 {
                wr.put(lb, ax - 15)?;
            }
            if ax != 0 {
                wr.put(1, (x < 0) as u32)?;
            }
            if ay >= 15 {
                wr.put(lb, ay - 15)?;
            }
            if ay != 0 {
                wr.put(1, (y < 0) as u32)?;
            }
            i += 2;
        }
    }
    Ok(())
}

fn count1(wr: &mut Writer, g: &Gran, end: i64) -> R<()> {
    let table = count1_table(g.c1);
    let mut i = (2 * g.big_values) as usize;
    while wr.w < end && i <= 572 {
        let q = &g.values[i..i + 4];
        if q.iter().any(|v| v.abs() > 1) {
            return Err(bad("damaged mpz data (a count1 value out of range)"));
        }
        let idx = q.iter().fold(0usize, |a, &v| a * 2 + (v != 0) as usize);
        let (code, len) = table[idx];
        wr.put(len as u32, code)?;
        for &v in q {
            if v != 0 {
                wr.put(1, (v < 0) as u32)?;
            }
        }
        i += 4;
    }
    Ok(())
}
