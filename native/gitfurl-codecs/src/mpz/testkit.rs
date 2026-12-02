//! Tests only: an mpz encoder written from the same specification (it parses MP3 bytes as
//! E.2 says and codes them with the shared models in the encode direction), and a generator
//! of synthetic Layer III frames. Agreement between this encoder and the decoder shows that
//! both directions follow one model; the vectors (docs/testing.md) are the check against the
//! original.

use super::coder::{Io, RangeEncoder};
use super::frame::{huffman_bits, Frame, Gran};
use super::rebuild::{crc16, head_bytes, main_data, Canvas};
use super::stream::{Models, Reservoir};
use super::tables::{big_table, count1_table, lsf_slen, LINBITS, NR_SFB, SFB, SLEN1, SLEN2};
use super::{MAGIC_MODELLED, MAGIC_STORED};

/// A small xorshift generator.
pub(crate) struct Rng(pub u64);

impl Rng {
    pub(crate) fn next(&mut self) -> u64 {
        self.0 ^= self.0 >> 12;
        self.0 ^= self.0 << 25;
        self.0 ^= self.0 >> 27;
        self.0.wrapping_mul(0x2545_F491_4F6C_DD1D)
    }
    pub(crate) fn below(&mut self, n: u64) -> u64 {
        self.next() % n.max(1)
    }
    pub(crate) fn int(&mut self, lo: i32, hi: i32) -> i32 {
        lo + self.below((hi - lo + 1) as u64) as i32
    }
    pub(crate) fn chance(&mut self, pct: u64) -> bool {
        self.below(100) < pct
    }
}

/// The stored form of `data`.
pub(crate) fn stored(data: &[u8]) -> Vec<u8> {
    let mut out = MAGIC_STORED.to_le_bytes().to_vec();
    out.extend(data.iter().map(|b| b ^ 0xFF));
    out
}

/// The modelled form's header.
pub(crate) fn header(size: u32, frames: u32, flags: u32) -> Vec<u8> {
    let mut h = MAGIC_MODELLED.to_le_bytes().to_vec();
    h.extend_from_slice(&size.to_le_bytes());
    h.extend_from_slice(&frames.to_le_bytes());
    h.extend_from_slice(&flags.to_le_bytes());
    h
}

// --- the parser (E.2) --------------------------------------------------------------------------

struct BitReader<'a> {
    data: &'a [u8],
    pos: i64,
}

impl BitReader<'_> {
    fn bit(&mut self) -> u32 {
        let p = self.pos;
        self.pos += 1;
        if p < 0 {
            return 0;
        }
        self.data
            .get(p as usize / 8)
            .map_or(0, |b| ((b >> (7 - p % 8)) & 1) as u32)
    }
    fn get(&mut self, n: u32) -> u32 {
        (0..n).fold(0, |a, _| a * 2 + self.bit())
    }
}

/// The frame at `pos`, if E.2's checks 1 to 5 pass: its fields from the header and side
/// information, its header length and frame length.
fn try_frame(input: &[u8], pos: usize) -> Option<(Box<Frame>, usize, usize)> {
    let h = input.get(pos..pos + 4)?;
    let w = u32::from_be_bytes([h[0], h[1], h[2], h[3]]);
    if w >> 21 != 0x7FF || (w >> 19) & 3 == 1 || (w >> 17) & 3 != 1 {
        return None;
    }
    let mut f = Box::new(Frame::new());
    f.v25 = ((w >> 20) & 1) as i32;
    f.id = ((w >> 19) & 1) as i32;
    f.protection = ((w >> 16) & 1) as i32;
    f.bitrate = ((w >> 12) & 15) as i32;
    f.sfreq = ((w >> 10) & 3) as i32;
    f.padding = ((w >> 9) & 1) as i32;
    f.private_bit = ((w >> 8) & 1) as i32;
    f.mode = ((w >> 6) & 3) as i32;
    f.mode_ext = ((w >> 4) & 3) as i32;
    f.copyright = ((w >> 3) & 1) as i32;
    f.original = ((w >> 2) & 1) as i32;
    f.emphasis = (w & 3) as i32;
    if f.bitrate == 0 || f.bitrate == 15 || f.sfreq == 3 {
        return None;
    }
    let crc_len = if f.protection == 0 { 2 } else { 0 };
    let side_at = pos + 4 + crc_len;
    let side = input.get(side_at..side_at + f.side_len())?;
    if f.protection == 0 {
        let mut d = vec![h[2], h[3]];
        d.extend_from_slice(side);
        let stored = u16::from_be_bytes([input[pos + 4], input[pos + 5]]);
        if crc16(&d) != stored {
            return None;
        }
    }
    let mpeg1 = f.mpeg1();
    let mut r = BitReader { data: side, pos: 0 };
    f.mdb = r.get(if mpeg1 { 9 } else { 8 }) as i32;
    f.private_bits = r.get(f.private_width()) as i32;
    let (ngr, nch) = (f.ngr(), f.nch());
    if mpeg1 {
        for ch in 0..nch {
            for band in 0..4 {
                f.scfsi[ch][band] = r.get(1) as i32;
            }
        }
    }
    for gr in 0..ngr {
        for ch in 0..nch {
            let g = &mut f.g[gr][ch];
            g.p23 = r.get(12) as i32;
            g.big_values = r.get(9) as i32;
            g.global_gain = r.get(8) as i32;
            g.sfc = r.get(if mpeg1 { 4 } else { 9 }) as i32;
            g.ws = r.get(1) as i32;
            if g.ws == 1 {
                g.block_type = r.get(2) as i32;
                g.mixed = r.get(1) as i32;
                g.table_select[0] = r.get(5) as i32;
                g.table_select[1] = r.get(5) as i32;
                for k in 0..3 {
                    g.subblock_gain[k] = r.get(3) as i32;
                }
                g.region0 = if mpeg1 || g.block_type != 2 { 7 } else { 5 };
                g.region1 = 22;
            } else {
                for k in 0..3 {
                    g.table_select[k] = r.get(5) as i32;
                }
                g.region0 = r.get(4) as i32;
                g.region1 = r.get(3) as i32;
            }
            if mpeg1 {
                g.preflag = r.get(1) as i32;
            }
            g.sf_scale = r.get(1) as i32;
            g.c1 = r.get(1) as i32;
            let coded = if g.ws == 1 { 2 } else { 3 };
            if g.big_values > 288
                || g.table_select[..coded].iter().any(|&t| t == 4 || t == 14)
                || (g.ws == 0 && g.region0 + g.region1 + 2 > 22)
            {
                return None;
            }
        }
    }
    let (head, len) = (f.head_len(), f.frame_len());
    Some((f, head, len))
}

fn huff_pair(r: &mut BitReader, codes: &[(u32, u8)], dim: usize) -> Option<(usize, usize)> {
    let (mut code, mut len) = (0u32, 0u8);
    while len < 19 {
        code = code * 2 + r.bit();
        len += 1;
        if let Some(i) = codes.iter().position(|&(c, l)| l == len && c == code) {
            return Some((i / dim, i % dim));
        }
    }
    None
}

/// Parses a frame's main data from `m` at bit `d` into its record; false when it does not
/// parse (the frame is then raw).
fn parse_main(f: &mut Frame, m: &[u8], d: i64) -> bool {
    let mut r = BitReader { data: m, pos: d };
    let mpeg1 = f.mpeg1();
    let row = f.row();
    for gr in 0..f.ngr() {
        for ch in 0..f.nch() {
            let l0 = f.g[0][ch].l;
            let scfsi = f.scfsi[ch];
            let is_right = f.mode_ext & 1 == 1 && ch == 1;
            let g = &mut f.g[gr][ch];
            let end = r.pos + g.p23 as i64;
            if mpeg1 && g.p23 == 0 {
                continue;
            }
            if mpeg1 {
                let (s1, s2) = (SLEN1[g.sfc as usize] as u32, SLEN2[g.sfc as usize] as u32);
                if g.block_type == 2 {
                    let first = if g.mixed == 1 {
                        for sfb in 0..8 {
                            g.l[sfb] = r.get(s1) as i32;
                        }
                        3
                    } else {
                        0
                    };
                    for sfb in first..12 {
                        let w = if sfb < 6 { s1 } else { s2 };
                        for win in 0..3 {
                            g.s[sfb][win] = r.get(w) as i32;
                        }
                    }
                } else {
                    for (band, lo, hi) in [(0, 0, 5), (1, 6, 10), (2, 11, 15), (3, 16, 20)] {
                        if gr == 1 && scfsi[band] == 1 {
                            g.l[lo..=hi].copy_from_slice(&l0[lo..=hi]);
                            continue;
                        }
                        for sfb in lo..=hi {
                            g.l[sfb] = r.get(if sfb < 11 { s1 } else { s2 }) as i32;
                        }
                    }
                }
            } else {
                let (slen, trow, preflag) = lsf_slen(g.sfc, is_right);
                g.preflag = preflag;
                let bi = if g.block_type != 2 {
                    0
                } else if g.mixed == 0 {
                    1
                } else {
                    2
                };
                let mut j = 0;
                for k in 0..4 {
                    for _ in 0..NR_SFB[bi][trow][k] {
                        g.flat[j] = r.get(slen[k] as u32) as i32;
                        j += 1;
                    }
                }
            }
            let n2 = (2 * g.big_values) as usize;
            let b = &SFB[row];
            let r1 = (b[(g.region0 + 1) as usize] as usize).min(n2);
            let r2 = (b[(g.region0 + g.region1 + 2).min(22) as usize] as usize).min(n2);
            'regions: for (j, (lo, hi)) in [(0, r1), (r1, r2), (r2, n2)].into_iter().enumerate() {
                let t = g.table_select[j] as usize;
                if t == 0 {
                    continue;
                }
                let (codes, dim) = big_table(t).expect("checked by try_frame");
                let lb = LINBITS[t] as u32;
                let mut i = lo;
                while i < hi {
                    if r.pos >= end {
                        break 'regions;
                    }
                    let Some((mut x, mut y)) = huff_pair(&mut r, codes, dim) else {
                        return false;
                    };
                    if x == 15 && lb > 0 {
                        x += r.get(lb) as usize;
                    }
                    let sx = if x != 0 && r.bit() == 1 { -1 } else { 1 };
                    if y == 15 && lb > 0 {
                        y += r.get(lb) as usize;
                    }
                    let sy = if y != 0 && r.bit() == 1 { -1 } else { 1 };
                    g.values[i] = sx * x as i32;
                    g.values[i + 1] = sy * y as i32;
                    i += 2;
                }
            }
            let table = count1_table(g.c1);
            let mut i = n2;
            while r.pos < end && i <= 572 {
                let (mut code, mut len, mut idx) = (0u32, 0u8, None);
                while len < 6 && idx.is_none() {
                    code = code * 2 + r.bit();
                    len += 1;
                    idx = table.iter().position(|&(c, l)| l == len && c == code);
                }
                let Some(idx) = idx else {
                    return false;
                };
                for k in 0..4 {
                    if (idx >> (3 - k)) & 1 == 1 {
                        g.values[i + k] = if r.bit() == 1 { -1 } else { 1 };
                    }
                }
                i += 4;
            }
            if i > 572 {
                while r.pos < end {
                    if r.bit() != 1 {
                        return false;
                    }
                }
            }
            r.pos = end;
        }
    }
    true
}

// --- the encoder --------------------------------------------------------------------------------

struct Run {
    m: Vec<u8>,
    prev_end: Option<i64>,
}

fn bits_of(m: &[u8], from: i64, to: i64) -> Vec<u8> {
    let mut r = BitReader { data: m, pos: from };
    let n = (to - from) as usize;
    let mut out = vec![0u8; n.div_ceil(8)];
    for k in 0..n {
        out[k / 8] |= (r.bit() as u8) << (7 - k % 8);
    }
    out
}

fn end_gap<I: Io>(io: &mut I, md: &mut Models, res: &mut Reservoir, run: &mut Run) {
    if let Some(prev_end) = run.prev_end {
        let p_end = 8 * run.m.len() as i64;
        let l = (p_end - prev_end) as i32;
        let same = l == res.avail && !res.first;
        let got = md.body.gap_len(io, res.avail, res.prev_t, l, same).unwrap();
        assert_eq!(got, l, "an end-of-run gap the format cannot code");
        if l > 0 {
            let bits = bits_of(&run.m, prev_end, p_end);
            md.body
                .gap_bits(io, l, (res.gap_sum & 1) as usize, &bits)
                .unwrap();
        }
    }
    run.m.clear();
    run.prev_end = None;
    res.prev_t = -1;
    res.gap_sum = 0;
}

/// Encodes `input` in the modelled form; returns the stream and the number of frames.
pub(crate) fn encode(input: &[u8]) -> (Vec<u8>, u32) {
    let mut io = RangeEncoder::new();
    let mut md = Models::new();
    let mut res = Reservoir::new();
    let mut run = Run {
        m: Vec::new(),
        prev_end: None,
    };
    let mut in_lits = false;
    let mut reset = true; // the next frame is the first after the start or a literal
    let mut frames = 0u32;
    let mut pos = 0usize;
    while pos < input.len() {
        let Some((mut f, head, len)) = try_frame(input, pos) else {
            if !in_lits {
                md.body.item(&mut io, 1).unwrap();
                end_gap(&mut io, &mut md, &mut res, &mut run);
                in_lits = true;
            }
            md.body.literal(&mut io, input[pos] as i32).unwrap();
            reset = true;
            pos += 1;
            continue;
        };
        if in_lits {
            md.body.literal(&mut io, 256).unwrap();
            in_lits = false;
        }
        frames += 1;
        let z = len - head;
        let p = 8 * run.m.len() as i64;
        for k in 0..z {
            run.m.push(input.get(pos + head + k).copied().unwrap_or(0));
        }
        let d = p - 8 * f.mdb as i64;
        let t: i32 = (0..f.ngr())
            .flat_map(|gr| (0..f.nch()).map(move |ch| (gr, ch)))
            .map(|(gr, ch)| f.g[gr][ch].p23)
            .sum();
        let mut raw = (f.mdb > 0 && reset)
            || run.prev_end.is_some_and(|e| d < e)
            || t as i64 > 8 * (z as i64 + f.mdb as i64);
        if !raw {
            let mut copy = f.clone();
            if parse_main(&mut copy, &run.m, d) {
                f = copy;
            } else {
                raw = true;
            }
        }
        if raw {
            f.raw = true;
            for gr in 0..2 {
                for ch in 0..2 {
                    let g = &mut f.g[gr][ch];
                    g.orig_p23 = g.p23;
                    g.p23 = 0;
                }
            }
        }
        md.body.item(&mut io, 0).unwrap();
        let mdb = f.mdb;
        let cur_t = md.fields(&mut io, &mut f).unwrap();
        assert_eq!(cur_t, if raw { 0 } else { t });
        let d_eff = if raw { p } else { d };
        let l = match run.prev_end {
            None => -1,
            Some(e) => {
                let l = (d_eff - e) as i32;
                let same = l == res.avail && !res.first;
                let got = md
                    .body
                    .gap_len(&mut io, res.avail, res.prev_t, l, same)
                    .unwrap();
                assert_eq!(got, l, "a gap the format cannot code");
                l
            }
        };
        res.prev_t = cur_t;
        if l > 0 {
            let e = run.prev_end.unwrap();
            let bits = bits_of(&run.m, e, d_eff);
            md.body
                .gap_bits(&mut io, l, (res.gap_sum & 1) as usize, &bits)
                .unwrap();
            res.gap_sum += l as i64;
        }
        let pred = res.pred(l);
        let got = md.body.mdb(&mut io, pred, mdb).unwrap();
        assert_eq!(got, mdb);
        res.avail = 8 * (mdb + z as i32) - cur_t;
        run.prev_end = Some(d_eff + cur_t as i64);
        res.first = false;
        reset = false;
        pos += len;
    }
    if in_lits {
        md.body.literal(&mut io, 256).unwrap();
    }
    md.body.item(&mut io, 1).unwrap();
    end_gap(&mut io, &mut md, &mut res, &mut run);
    let mut out = header(input.len() as u32, frames, 0);
    out.extend_from_slice(&io.finish());
    (out, frames)
}

// --- synthetic frames ----------------------------------------------------------------------------

/// The largest magnitude table t can hold.
fn table_max(t: usize) -> i32 {
    let (_, dim) = big_table(t).expect("a table with codes");
    let lb = LINBITS[t];
    if lb > 0 {
        (15 + (1 << lb) - 1).min(8206)
    } else {
        dim as i32 - 1
    }
}

const TABLES: [usize; 29] = [
    1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28,
    29, 30, 31,
];

fn magnitude(rng: &mut Rng, max: i32) -> i32 {
    let v = match rng.below(10) {
        0..=3 => 0,
        4..=6 => rng.int(1, 3),
        7 | 8 => rng.int(0, 15),
        _ => rng.int(0, max),
    };
    v.min(max)
}

fn random_gran(rng: &mut Rng, f: &Frame, gr: usize, ch: usize, small: bool) -> Gran {
    let mut g = Gran::new();
    let mpeg1 = f.mpeg1();
    g.global_gain = rng.int(0, 255);
    g.sfc = if mpeg1 {
        rng.int(0, 15)
    } else {
        rng.int(0, 511)
    };
    g.sf_scale = rng.int(0, 1);
    g.c1 = rng.int(0, 1);
    if mpeg1 {
        g.preflag = rng.int(0, 1);
    }
    if rng.chance(30) {
        g.ws = 1;
        g.block_type = rng.int(0, 3);
        g.mixed = (g.block_type == 2 && rng.chance(20)) as i32;
        for k in 0..3 {
            g.subblock_gain[k] = rng.int(0, 7);
        }
        g.region0 = if mpeg1 || g.block_type != 2 { 7 } else { 5 };
        g.region1 = 22;
    } else {
        g.region0 = rng.int(0, 15);
        g.region1 = rng.int(0, 7.min(20 - g.region0));
    }
    // scale factors
    if mpeg1 {
        let (s1, s2) = (SLEN1[g.sfc as usize], SLEN2[g.sfc as usize]);
        for sfb in 0..21 {
            g.l[sfb] = rng.int(0, (1 << if sfb < 11 { s1 } else { s2 }) - 1);
        }
        for sfb in 0..12 {
            for win in 0..3 {
                g.s[sfb][win] = rng.int(0, (1 << if sfb < 6 { s1 } else { s2 }) - 1);
            }
        }
        if gr == 1 && g.block_type != 2 {
            for (band, lo, hi) in [(0, 0, 5), (1, 6, 10), (2, 11, 15), (3, 16, 20)] {
                if f.scfsi[ch][band] == 1 {
                    let l0 = f.g[0][ch].l;
                    g.l[lo..=hi].copy_from_slice(&l0[lo..=hi]);
                }
            }
        }
    } else {
        let (slen, row, preflag) = lsf_slen(g.sfc, f.mode_ext & 1 == 1 && ch == 1);
        g.preflag = preflag;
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
                g.flat[j] = rng.int(0, (1 << slen[k]) - 1);
                j += 1;
            }
        }
    }
    // values: big-value regions, then count1
    let cap = if small { 40 } else { 288 };
    g.big_values = if rng.chance(10) { 0 } else { rng.int(0, cap) };
    let n2 = (2 * g.big_values) as usize;
    let b = &SFB[f.row()];
    let r1 = (b[(g.region0 + 1) as usize] as usize).min(n2);
    let r2 = (b[(g.region0 + g.region1 + 2).min(22) as usize] as usize).min(n2);
    let nreg = if g.ws == 1 { 2 } else { 3 };
    for (j, (lo, hi)) in [(0, r1), (r1, r2), (r2, n2)].into_iter().enumerate() {
        if j >= nreg {
            break;
        }
        let t = if rng.chance(10) {
            0
        } else {
            TABLES[rng.below(TABLES.len() as u64) as usize]
        };
        g.table_select[j] = t as i32;
        if t == 0 {
            continue;
        }
        let max = table_max(t);
        for i in lo..hi {
            let m = magnitude(rng, max);
            g.values[i] = if rng.chance(50) { -m } else { m };
        }
    }
    let top = if small { (n2 + 40).min(576) } else { 576 };
    let c1_end = n2 + rng.below((top - n2) as u64 + 1) as usize / 4 * 4;
    for i in n2..c1_end.min(576) {
        g.values[i] = match rng.below(4) {
            0 => -1,
            1 => 1,
            _ => 0,
        };
    }
    let est = huffman_bits(f, &g).expect("values fit their tables") + part2(f, &g, gr, ch);
    g.p23 = (est + if rng.chance(20) { rng.int(0, 30) } else { 0 }).min(4095);
    g
}

/// The scale-factor bits of a granule (the ISO part2 length).
fn part2(f: &Frame, g: &Gran, gr: usize, ch: usize) -> i32 {
    if f.mpeg1() {
        let (s1, s2) = (SLEN1[g.sfc as usize] as i32, SLEN2[g.sfc as usize] as i32);
        if g.block_type == 2 {
            if g.mixed == 1 {
                8 * s1 + 9 * s1 + 18 * s2
            } else {
                18 * s1 + 18 * s2
            }
        } else {
            let mut n = 0;
            for (band, lo, hi) in [(0, 0, 5), (1, 6, 10), (2, 11, 15), (3, 16, 20)] {
                if gr == 1 && f.scfsi[ch][band] == 1 {
                    continue;
                }
                for sfb in lo..=hi {
                    n += if sfb < 11 { s1 } else { s2 };
                }
            }
            n
        }
    } else {
        let (slen, row, _) = lsf_slen(g.sfc, f.mode_ext & 1 == 1 && ch == 1);
        let bi = if g.block_type != 2 {
            0
        } else if g.mixed == 0 {
            1
        } else {
            2
        };
        (0..4).map(|k| NR_SFB[bi][row][k] as i32 * slen[k]).sum()
    }
}

/// Settings of one synthetic run of frames.
#[derive(Clone, Copy)]
pub(crate) struct Kind {
    /// 0 MPEG-1, 1 MPEG-2, 2 MPEG-2.5.
    pub version: u8,
    pub mode: i32,
    pub crc: bool,
}

/// A random frame record of `kind` (main data lengths set, not yet placed).
pub(crate) fn random_frame(rng: &mut Rng, kind: Kind, small: bool) -> Box<Frame> {
    loop {
        let mut f = Box::new(Frame::new());
        f.id = (kind.version == 0) as i32;
        f.v25 = (kind.version != 2) as i32;
        f.sfreq = rng.int(0, 2);
        f.mode = kind.mode;
        f.mode_ext = if kind.mode == 1 { rng.int(0, 3) } else { 0 };
        f.protection = (!kind.crc) as i32;
        f.padding = rng.int(0, 1);
        f.emphasis = rng.int(0, 3);
        f.original = rng.int(0, 1);
        f.copyright = rng.int(0, 1);
        f.private_bit = rng.int(0, 1);
        f.private_bits = rng.int(0, (1 << f.private_width()) - 1);
        if f.mpeg1() {
            for ch in 0..2 {
                for band in 0..4 {
                    f.scfsi[ch][band] = rng.int(0, 1);
                }
            }
        }
        for gr in 0..f.ngr() {
            for ch in 0..f.nch() {
                let g = random_gran(rng, &f, gr, ch, small);
                f.g[gr][ch] = g;
            }
        }
        // the smallest bit rate whose slot holds the main data, sometimes a larger one
        let t: i64 = (0..f.ngr())
            .flat_map(|gr| (0..f.nch()).map(move |ch| (gr, ch)))
            .map(|(gr, ch)| f.g[gr][ch].p23 as i64)
            .sum();
        for br in 1..15 {
            f.bitrate = br;
            if f.frame_len() > f.head_len() && 8 * f.slot_len() as i64 >= t {
                break;
            }
        }
        if 8 * (f.frame_len() as i64 - f.head_len() as i64) < t {
            continue;
        }
        if rng.chance(30) {
            f.bitrate = rng.int(f.bitrate, 14);
        }
        return f;
    }
}

/// Lays out runs of frames like an encoder with a bit reservoir: each item is a run of
/// frames or literal bytes. Returns the file bytes.
pub(crate) fn build(rng: &mut Rng, runs: &[(Vec<Box<Frame>>, Vec<u8>)]) -> Vec<u8> {
    let mut out = Vec::new();
    for (frames, junk) in runs {
        let mut c = Canvas::new();
        let mut heads = Vec::new();
        let mut run_len = 0usize;
        let mut prev_end: Option<i64> = None;
        for (k, f0) in frames.iter().enumerate() {
            let mut f = f0.clone();
            let z = f.slot_len();
            let p = 8 * run_len as i64;
            let t: i64 = (0..f.ngr())
                .flat_map(|gr| (0..f.nch()).map(move |ch| (gr, ch)))
                .map(|(gr, ch)| f.g[gr][ch].p23 as i64)
                .sum();
            let mdb_max = if f.mpeg1() { 511 } else { 255 } as i64;
            let d = match prev_end {
                None => {
                    // sometimes a first frame that points back: the encoder sends it raw
                    if k == 0 && rng.chance(20) {
                        f.mdb = rng.int(1, 40);
                    }
                    p
                }
                Some(e) => {
                    let lo = (((e + 7) / 8) * 8).max(p - 8 * mdb_max);
                    let hi = p.min(p + 8 * z as i64 - t) / 8 * 8;
                    let d = if hi > lo {
                        lo + 8 * rng.below(((hi - lo) / 8 + 1) as u64) as i64
                    } else {
                        lo
                    };
                    f.mdb = ((p - d) / 8) as i32;
                    d
                }
            };
            c.cut(run_len);
            if let Some(e) = prev_end {
                for pos in e..d {
                    c.put(pos, 1, rng.below(2) as u32).unwrap();
                }
            }
            main_data(&f, &mut c, d).unwrap();
            heads.push((head_bytes(&f), run_len, z));
            run_len += z;
            prev_end = Some(d + t);
        }
        if let Some(e) = prev_end {
            for pos in e..8 * run_len as i64 {
                c.put(pos, 1, rng.below(2) as u32).unwrap();
            }
        }
        for (h, at, z) in heads {
            out.extend_from_slice(&h);
            for i in at..at + z {
                out.push(c.byte(i));
            }
        }
        out.extend_from_slice(junk);
    }
    out
}
