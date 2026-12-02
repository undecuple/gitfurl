//! One frame's field values (the record the frame model fills), and the parts of the frame
//! model that code the header, the side information, the scale factors and the main-data
//! lengths (Parts B and D.4 of the specification). The spectral values are in spectral.rs.

use super::coder::{bit, cells, half, rates, tree, tree_with, Cell, Io, RunBit};
use super::tables::{big_table, count1_table, SLEN1, SLEN2};
use super::tables::{lsf_slen, BITRATE_V1, BITRATE_V2, LINBITS, NR_SFB, SAMPLE_RATE, SFB};
use super::{bad, R};

/// One granule and channel.
#[derive(Clone)]
pub(crate) struct Gran {
    /// part2_3_length as modelled (0 for a raw frame).
    pub p23: i32,
    /// A raw frame's original part2_3_length (written into its side information).
    pub orig_p23: i32,
    pub big_values: i32,
    pub global_gain: i32,
    pub sfc: i32,
    pub ws: i32,
    pub block_type: i32,
    pub mixed: i32,
    pub table_select: [i32; 3],
    pub subblock_gain: [i32; 3],
    pub region0: i32,
    pub region1: i32,
    pub preflag: i32,
    pub sf_scale: i32,
    pub c1: i32,
    /// MPEG-1 long scale factors l[0..21].
    pub l: [i32; 22],
    /// MPEG-1 short scale factors s[sfb][window].
    pub s: [[i32; 3]; 13],
    /// MPEG-2/2.5 scale factors in transmission order.
    pub flat: [i32; 40],
    /// The ISO part2 length (scale-factor bits).
    pub part2_bits: i32,
    pub values: [i32; 576],
}

impl Gran {
    pub(crate) fn new() -> Self {
        Gran {
            p23: 0,
            orig_p23: 0,
            big_values: 0,
            global_gain: 0,
            sfc: 0,
            ws: 0,
            block_type: 0,
            mixed: 0,
            table_select: [0; 3],
            subblock_gain: [0; 3],
            region0: 0,
            region1: 0,
            preflag: 0,
            sf_scale: 0,
            c1: 0,
            l: [0; 22],
            s: [[0; 3]; 13],
            flat: [0; 40],
            part2_bits: 0,
            values: [0; 576],
        }
    }
}

/// One frame's fields.
#[derive(Clone)]
pub(crate) struct Frame {
    pub emphasis: i32,
    pub mode_ext: i32,
    pub mode: i32,
    pub padding: i32,
    pub sfreq: i32,
    pub protection: i32,
    /// Header bit 19: 1 = MPEG-1.
    pub id: i32,
    /// Header bit 20: 1 = MPEG-1 or MPEG-2, 0 = MPEG-2.5.
    pub v25: i32,
    pub bitrate: i32,
    pub original: i32,
    pub copyright: i32,
    pub private_bit: i32,
    pub private_bits: i32,
    pub mdb: i32,
    pub scfsi: [[i32; 4]; 2],
    /// g[gr][ch].
    pub g: [[Gran; 2]; 2],
    pub raw: bool,
}

impl Frame {
    pub(crate) fn new() -> Self {
        Frame {
            emphasis: 0,
            mode_ext: 0,
            mode: 0,
            padding: 0,
            sfreq: 0,
            protection: 0,
            id: 0,
            v25: 0,
            bitrate: 0,
            original: 0,
            copyright: 0,
            private_bit: 0,
            private_bits: 0,
            mdb: 0,
            scfsi: [[0; 4]; 2],
            g: [[Gran::new(), Gran::new()], [Gran::new(), Gran::new()]],
            raw: false,
        }
    }

    pub(crate) fn mpeg1(&self) -> bool {
        self.id == 1
    }

    pub(crate) fn ngr(&self) -> usize {
        if self.mpeg1() {
            2
        } else {
            1
        }
    }

    pub(crate) fn nch(&self) -> usize {
        if self.mode == 3 {
            1
        } else {
            2
        }
    }

    /// The sample-rate row 0..8 (E.10).
    pub(crate) fn row(&self) -> usize {
        let mut r = self.sfreq as usize;
        if self.id == 0 {
            r += 3;
            if self.v25 == 0 {
                r += 3;
            }
        }
        r
    }

    pub(crate) fn side_len(&self) -> usize {
        match (self.mpeg1(), self.nch()) {
            (true, 1) => 17,
            (true, _) => 32,
            (false, 1) => 9,
            (false, _) => 17,
        }
    }

    /// Header bytes: header, CRC word, side information.
    pub(crate) fn head_len(&self) -> usize {
        4 + if self.protection == 0 { 2 } else { 0 } + self.side_len()
    }

    /// The frame's length in bytes (6.1); the header must have been checked.
    pub(crate) fn frame_len(&self) -> usize {
        let rate = if self.mpeg1() {
            BITRATE_V1[self.bitrate as usize]
        } else {
            BITRATE_V2[self.bitrate as usize]
        } as u64;
        let per = if self.mpeg1() { 144 } else { 72 };
        (per * rate / SAMPLE_RATE[self.row()] as u64) as usize + self.padding as usize
    }

    /// Slot bytes Z: the frame's bytes after its header bytes.
    pub(crate) fn slot_len(&self) -> usize {
        self.frame_len() - self.head_len()
    }

    /// The 4 header bytes.
    pub(crate) fn header_bytes(&self) -> [u8; 4] {
        [
            0xFF,
            (0xE0 | self.v25 << 4 | self.id << 3 | 1 << 1 | self.protection) as u8,
            (self.bitrate << 4 | self.sfreq << 2 | self.padding << 1 | self.private_bit) as u8,
            (self.mode << 6
                | self.mode_ext << 4
                | self.copyright << 3
                | self.original << 2
                | self.emphasis) as u8,
        ]
    }

    /// Bits of the private_bits field.
    pub(crate) fn private_width(&self) -> u32 {
        match (self.mpeg1(), self.nch()) {
            (true, 1) => 5,
            (true, _) => 3,
            (false, 1) => 1,
            (false, _) => 2,
        }
    }
}

/// The scale-factor array a spectral context reads (SL, C.7): the long scale factors of an
/// MPEG-1 granule, the transmitted list of an MPEG-2/2.5 one.
pub(crate) fn sl_of(f: &Frame, g: &Gran) -> [i32; 21] {
    let mut out = [0; 21];
    if f.mpeg1() {
        out.copy_from_slice(&g.l[..21]);
    } else {
        out.copy_from_slice(&g.flat[..21]);
    }
    out
}

/// The length a canonical Layer III coding of a granule's values takes (D.4.1), or a
/// refusal for the count1 edge case.
pub(crate) fn huffman_bits(f: &Frame, g: &Gran) -> R<i32> {
    let x = &g.values;
    let rzero = x.iter().rposition(|&v| v != 0).map_or(0, |i| i + 1);
    let bv2 = (2 * g.big_values) as usize;
    let b = &SFB[f.row()];
    let r1 = bv2.min(b[(g.region0 + 1).min(22) as usize] as usize);
    let r2 = bv2.min(b[(g.region0 + g.region1 + 2).min(22) as usize] as usize);
    let mut bits: i32 = 0;
    for (j, (lo, hi)) in [(0, r1), (r1, r2), (r2, bv2)].into_iter().enumerate() {
        let t = g.table_select[j] as usize;
        if t == 0 || lo >= hi {
            continue;
        }
        let Some((codes, dim)) = big_table(t) else {
            continue; // tables 4 and 14 count 0 bits (refused before a frame is rebuilt)
        };
        let lb = LINBITS[t] as i32;
        let mut i = lo;
        while i < hi {
            let (mut a, mut bb) = (x[i].abs(), x[i + 1].abs());
            let mut esc = 0;
            if a >= 15 {
                esc += lb;
                a = 15;
            }
            if bb >= 15 {
                esc += lb;
                bb = 15;
            }
            let len = if (a as usize) < dim && (bb as usize) < dim {
                codes[a as usize * dim + bb as usize].1 as i32
            } else {
                return Err(bad("damaged mpz data (a value too large for its table)"));
            };
            bits += len + (a > 0) as i32 + (bb > 0) as i32 + esc;
            i += 2;
        }
    }
    let c1 = count1_table(g.c1);
    let mut i = bv2;
    while i < rzero {
        if i + 4 > 576 {
            return Err(bad(
                "damaged mpz data (a count1 quad past the end of a granule)",
            ));
        }
        let q = |k: usize| (x[i + k] & 3 != 0) as usize;
        let idx = q(0) * 8 + q(1) * 4 + q(2) * 2 + q(3);
        bits += c1[idx].1 as i32 + idx.count_ones() as i32;
        i += 4;
    }
    Ok(bits)
}

/// The stream-lifetime cells and state of the header, side-information, scale-factor and
/// main-data length models.
pub(crate) struct FrameModel {
    he: [Cell; 4],
    hmx: [Cell; 4],
    hmd: [Cell; 4],
    hpad: RunBit,
    hsf: [Cell; 4],
    hprot: Cell,
    hid: Cell,
    hv25: Cell,
    hbr: [Cell; 16],
    horig: Cell,
    hcopy: Cell,
    hpriv: Cell,
    hpb: [Cell; 32],
    scfsi: [Cell; 32],
    prev_scfsi: [[i32; 4]; 2],
    gg: [Cell; 256],
    sfc1: [[Cell; 16]; 2],
    sfc2: Vec<Cell>,
    ws: [Cell; 4],
    pf: [Cell; 32],
    ss: [Cell; 64],
    ss_hist: [[i32; 2]; 2],
    c1: [Cell; 4],
    bts: RunBit,
    bt: [Cell; 4],
    mix: Cell,
    sbg: [[Cell; 8]; 3],
    bt_state: i32,
    sfm: Vec<Cell>,
    sfs: Vec<Cell>,
    sfl: Vec<Cell>,
    sf2: Vec<Cell>,
    rawf: Cell,
    nz: [Cell; 4],
    sg: [Cell; 4],
    mag: Vec<Cell>,
}

impl FrameModel {
    pub(crate) fn new() -> Self {
        let n = Cell::NEW;
        FrameModel {
            he: [n; 4],
            hmx: [n; 4],
            hmd: [n; 4],
            hpad: RunBit::new(),
            hsf: [n; 4],
            hprot: n,
            hid: n,
            hv25: n,
            hbr: [n; 16],
            horig: n,
            hcopy: n,
            hpriv: n,
            hpb: [n; 32],
            scfsi: [n; 32],
            prev_scfsi: [[0; 4]; 2],
            gg: [n; 256],
            sfc1: [[n; 16]; 2],
            sfc2: cells(2 * 512),
            ws: [n; 4],
            pf: [n; 32],
            ss: [n; 64],
            ss_hist: [[0; 2]; 2],
            c1: [n; 4],
            bts: RunBit::new(),
            bt: [n; 4],
            mix: n,
            sbg: [[n; 8]; 3],
            bt_state: 0,
            sfm: cells(2 * 8 * 16),
            sfs: cells(16 * 2 * 12 * 16),
            sfl: cells(4 * 16 * 2 * 21 * 16),
            sf2: cells(39 * 128),
            rawf: n,
            nz: [n; 4],
            sg: [n; 4],
            mag: cells(2 * 2 * 2 * 4096),
        }
    }

    /// The header (B.3), checked as 8 says.
    pub(crate) fn header<I: Io>(&mut self, io: &mut I, f: &mut Frame) -> R<()> {
        let r = rates();
        let t = &r.r28[..];
        f.emphasis = tree(io, &mut self.he, 2, -1, 4, t, 16, f.emphasis)?;
        f.mode_ext = tree(io, &mut self.hmx, 2, -1, 4, t, 16, f.mode_ext)?;
        f.mode = tree(io, &mut self.hmd, 2, -1, 4, t, 16, f.mode)?;
        f.padding = self.hpad.code(io, t, 16, f.padding as u32)? as i32;
        f.sfreq = tree(io, &mut self.hsf, 2, -1, 4, t, 16, f.sfreq)?;
        f.protection = bit(io, &mut self.hprot, t, 16, f.protection as u32)? as i32;
        f.id = bit(io, &mut self.hid, t, 16, f.id as u32)? as i32;
        f.v25 = if f.id == 0 {
            bit(io, &mut self.hv25, t, 16, f.v25 as u32)? as i32
        } else {
            1
        };
        f.bitrate = tree(io, &mut self.hbr, 4, -1, 16, t, 16, f.bitrate)?;
        f.original = bit(io, &mut self.horig, t, 16, f.original as u32)? as i32;
        f.copyright = bit(io, &mut self.hcopy, t, 16, f.copyright as u32)? as i32;
        f.private_bit = bit(io, &mut self.hpriv, t, 16, f.private_bit as u32)? as i32;
        f.private_bits = tree(io, &mut self.hpb, 5, -1, 32, t, 16, f.private_bits)?;
        if f.sfreq == 3 {
            return Err(bad(
                "damaged mpz data (a frame with a reserved sample rate)",
            ));
        }
        if f.bitrate == 0 || f.bitrate == 15 {
            return Err(bad(
                "damaged mpz data (a frame with a free-format or reserved bit rate)",
            ));
        }
        if f.private_bits >> f.private_width() != 0 {
            return Err(bad(
                "damaged mpz data (a side-information field out of range)",
            ));
        }
        Ok(())
    }

    /// scfsi (B.4, MPEG-1) and the side information per granule and channel (B.5).
    pub(crate) fn side_info<I: Io>(&mut self, io: &mut I, f: &mut Frame) -> R<()> {
        let r = rates();
        let t = &r.r28[..];
        let nch = f.nch();
        if f.mpeg1() {
            for ch in 0..nch {
                let mut prev_band = 0;
                for band in 0..4 {
                    let idx = (self.prev_scfsi[ch][band] * 8
                        + ch as i32 * 4
                        + prev_band * 16
                        + band as i32) as usize;
                    let v = bit(io, &mut self.scfsi[idx], t, 16, f.scfsi[ch][band] as u32)?;
                    f.scfsi[ch][band] = v as i32;
                    self.prev_scfsi[ch][band] = v as i32;
                    prev_band = v as i32;
                }
            }
        }
        for gr in 0..f.ngr() {
            for ch in 0..nch {
                let mpeg1 = f.mpeg1();
                let g = &mut f.g[gr][ch];
                g.global_gain = tree(io, &mut self.gg, 8, -1, 256, t, 16, g.global_gain)?;
                g.sfc = if mpeg1 {
                    tree(io, &mut self.sfc1[ch], 4, -1, 16, t, 16, g.sfc)?
                } else {
                    let cs = &mut self.sfc2[ch * 512..ch * 512 + 512];
                    tree(io, cs, 9, -1, 512, t, 16, g.sfc)?
                };
                let wi = (self.bt_state != 0) as usize * 2 + ch;
                g.ws = bit(io, &mut self.ws[wi], t, 16, g.ws as u32)? as i32;
                if mpeg1 {
                    let pi = (g.sfc * 2) as usize + ch;
                    g.preflag = bit(io, &mut self.pf[pi], t, 16, g.preflag as u32)? as i32;
                }
                let h = &mut self.ss_hist[gr][ch];
                let si = ((g.sfc & 15) * 4 + (*h & 1) * 2) as usize + ch;
                g.sf_scale = bit(io, &mut self.ss[si], t, 16, g.sf_scale as u32)? as i32;
                *h = (*h * 2 + g.sf_scale) & 255;
                let ci = (g.sf_scale * 2) as usize + ch;
                g.c1 = bit(io, &mut self.c1[ci], t, 16, g.c1 as u32)? as i32;
                if g.ws == 1 {
                    if ch == 0 && self.bt_state < 2 {
                        self.bt_state += 1;
                    }
                    let u = self.bt_state;
                    let wrong = self.bts.code(io, t, 16, (g.block_type != u) as u32)?;
                    if wrong == 0 {
                        g.block_type = u;
                    } else {
                        let v = tree(io, &mut self.bt, 2, -1, 4, t, 16, g.block_type)?;
                        if v == 0 {
                            g.block_type = 0;
                            self.bt_state += 1;
                        } else {
                            g.block_type = v;
                            self.bt_state = 0;
                        }
                    }
                    if ch == 1 && self.bt_state == 3 {
                        self.bt_state = 0;
                    }
                    g.mixed = bit(io, &mut self.mix, t, 16, g.mixed as u32)? as i32;
                    for k in 0..3 {
                        g.subblock_gain[k] =
                            tree(io, &mut self.sbg[k], 3, -1, 8, t, 16, g.subblock_gain[k])?;
                    }
                }
            }
        }
        Ok(())
    }

    /// The scale factors (B.6).
    pub(crate) fn scale_factors<I: Io>(&mut self, io: &mut I, f: &mut Frame) -> R<()> {
        let r = rates();
        let t = &r.r40[..];
        let nch = f.nch();
        if f.mpeg1() {
            for gr in 0..2 {
                for ch in 0..nch {
                    let scfsi = f.scfsi[ch];
                    let l0 = f.g[0][ch].l;
                    let g = &mut f.g[gr][ch];
                    let s1 = SLEN1[g.sfc as usize] as i32;
                    let s2 = SLEN2[g.sfc as usize] as i32;
                    g.part2_bits = 0;
                    if g.block_type == 2 {
                        let first = if g.mixed == 1 {
                            for sfb in 0..8 {
                                let cs = &mut self.sfm[(ch * 8 + sfb) * 16..][..16];
                                g.l[sfb] = tree(io, cs, 4, -1, 1 << s1, t, 128, g.l[sfb])?;
                            }
                            g.part2_bits += 8 * s1;
                            3
                        } else {
                            0
                        };
                        for sfb in first..12 {
                            let w = if sfb < 6 { s1 } else { s2 };
                            let base = ((g.sfc as usize * 2 + ch) * 12 + sfb) * 16;
                            for win in 0..3 {
                                let cs = &mut self.sfs[base..base + 16];
                                g.s[sfb][win] = tree(io, cs, 4, -1, 1 << w, t, 128, g.s[sfb][win])?;
                                g.part2_bits += w;
                            }
                        }
                    } else {
                        let mut prev = 0usize;
                        for (band, lo, hi) in [(0, 0, 5), (1, 6, 10), (2, 11, 15), (3, 16, 20)] {
                            if gr == 0 || scfsi[band] == 0 {
                                for sfb in lo..=hi {
                                    let w = if sfb < 11 { s1 } else { s2 };
                                    let base =
                                        ((((w & 3) as usize * 16 + prev) * 2 + ch) * 21 + sfb) * 16;
                                    let cs = &mut self.sfl[base..base + 16];
                                    g.l[sfb] = tree(io, cs, 4, -1, 1 << w, t, 128, g.l[sfb])?;
                                    prev = g.l[sfb] as usize;
                                    g.part2_bits += w;
                                }
                            } else {
                                // granule 1 shares this band with granule 0
                                g.l[lo..=hi].copy_from_slice(&l0[lo..=hi]);
                            }
                        }
                    }
                }
            }
        } else {
            for ch in 0..nch {
                let is_right = f.mode_ext & 1 == 1 && ch == 1;
                let g = &mut f.g[0][ch];
                let (slen, row, preflag) = lsf_slen(g.sfc, is_right);
                g.preflag = preflag;
                let bi = if g.block_type != 2 {
                    0
                } else if g.mixed == 0 {
                    1
                } else {
                    2
                };
                g.part2_bits = 0;
                let mut j = 0usize;
                for k in 0..4 {
                    for _ in 0..NR_SFB[bi][row][k] {
                        if slen[k] > 0 {
                            let cs = &mut self.sf2[(j + 1) * 128..(j + 2) * 128];
                            g.flat[j] = tree(io, cs, 7, -1, 1 << slen[k], t, 64, g.flat[j])?;
                            g.part2_bits += slen[k];
                        }
                        j += 1;
                    }
                }
            }
        }
        Ok(())
    }

    /// The main-data length model (D.4): the raw flag and every part2_3_length. Returns the
    /// frame's main-data bits (0 for a raw frame).
    pub(crate) fn lengths<I: Io>(&mut self, io: &mut I, f: &mut Frame) -> R<i32> {
        let r = rates();
        let t = &r.r64[..];
        let raw = bit(io, &mut self.rawf, t, 16, f.raw as u32)?;
        f.raw = raw == 1;
        let (ngr, nch) = (f.ngr(), f.nch());
        let mut total = 0;
        for gr in 0..ngr {
            for ch in 0..nch {
                if f.raw {
                    let g = &mut f.g[gr][ch];
                    let enc = g.orig_p23;
                    g.orig_p23 = tree_with(12, -1, 4096, enc, |_, x| half(io, x))?;
                    g.p23 = 0;
                    continue;
                }
                let est = huffman_bits(f, &f.g[gr][ch])? + f.g[gr][ch].part2_bits;
                let g = &mut f.g[gr][ch];
                let want = g.p23.wrapping_sub(est);
                let k = gr * 2 + ch;
                let nz = bit(io, &mut self.nz[k], t, 16, (want != 0) as u32)?;
                let diff = if nz == 0 {
                    0
                } else {
                    let sign = bit(io, &mut self.sg[k], t, 16, (want < 0) as u32)?;
                    let m_in = if want < 0 { -want } else { want - 1 };
                    let base = (k * 2 + sign as usize) * 4096;
                    let cs = &mut self.mag[base..base + 4096];
                    let m = tree(io, cs, 12, -1, 4096, t, 16, m_in)?;
                    if sign == 1 && m != 0 {
                        -m
                    } else {
                        m + 1
                    }
                };
                g.p23 = est + diff;
                if !(0..4096).contains(&g.p23) {
                    return Err(bad("damaged mpz data (a main-data length out of range)"));
                }
                total += g.p23;
            }
        }
        Ok(total)
    }
}
