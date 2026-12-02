//! The spectral model (Part C): banks, extents and big_values, the 576 values of every
//! granule and channel, and the region counts and table_select values.

use super::coder::{bit, cells, half, rates, refined, refined4h, sses, tree, tree_with};
use super::coder::{Cell, Io, Sse, Sse4h};
use super::frame::{sl_of, Frame, Gran};
use super::tables::{band_of_line, big_table, bitlen, CAND, LINBITS, SFB};
use super::R;

const E_NODES: usize = 1024;

/// One of the 8 banks (C.2.2).
struct Bank {
    zp_a: Vec<Cell>,
    zs_a: Vec<Sse<9>>,
    zh_a: [[u8; 10]; 2],
    zp_b: Vec<Cell>,
    zs_b: Vec<Sse<9>>,
    zh_b: [[u8; 4]; 2],
    sgp2: Vec<Cell>,
    sgs2: Vec<Sse<8>>,
    sgh2: [[u8; 32]; 2],
    sgp1: Vec<Cell>,
    sgs1: Vec<Sse<7>>,
    sgh1: [[u8; 16]; 2],
    onep: Vec<Cell>,
    ones: Vec<Sse<6>>,
    oneh: [[u8; 3]; 2],
    twop: Vec<Cell>,
    twos: Vec<Sse<6>>,
    twoh: [[u8; 6]; 2],
    thrp: Vec<Cell>,
    thrs: Vec<Sse<6>>,
    thrh: [[u8; 5]; 2],
    kp: Vec<Cell>,
    ks: Vec<Sse<6>>,
    bigp: [Cell; 8],
    bigs: [Sse<6>; 2],
    mt: Vec<Cell>,
    mts: Vec<Sse<10>>,
    sh: Vec<i32>,
    m2h: Vec<i32>,
    m3h: Vec<i32>,
    avg: Vec<i32>,
    h0: Vec<i32>,
    h1: Vec<i32>,
    h2: Vec<i32>,
}

impl Bank {
    fn new() -> Self {
        Bank {
            zp_a: cells(8064),
            zs_a: sses(2 * 1200),
            zh_a: [[0; 10]; 2],
            zp_b: cells(1728),
            zs_b: sses(2 * 576),
            zh_b: [[0; 4]; 2],
            sgp2: cells(24576),
            sgs2: sses(2 * 320),
            sgh2: [[0; 32]; 2],
            sgp1: cells(6144),
            sgs1: sses(2 * 96),
            sgh1: [[0; 16]; 2],
            onep: cells(15264),
            ones: sses(2 * 1920),
            oneh: [[0; 3]; 2],
            twop: cells(12288),
            twos: sses(2 * 588),
            twoh: [[0; 6]; 2],
            thrp: cells(3456),
            thrs: sses(2 * 220),
            thrh: [[0; 5]; 2],
            kp: cells(5 * 1440),
            ks: sses(5 * 2 * 21),
            bigp: [Cell::NEW; 8],
            bigs: [Sse::new(); 2],
            mt: cells(40 * 512),
            mts: sses(8 * 512),
            sh: vec![0; 576],
            m2h: vec![0; 576],
            m3h: vec![0; 576],
            avg: vec![0; 576],
            h0: vec![0; 576],
            h1: vec![0; 576],
            h2: vec![0; 576],
        }
    }
}

/// The spectral model's state for one stream.
pub(crate) struct SpecModel {
    banks: Vec<Bank>,
    prev_e1: [i32; 8],
    prev_e2: [i32; 8],
    e2p: Vec<Cell>,
    e2s: Vec<Sse4h>,
    e1p: Vec<Cell>,
    e1s: Vec<Sse4h>,
    bvesc: Cell,
    bvtree: Vec<Cell>,
    bveq0: Cell,
    bveq1: Cell,
    r0c: [[Cell; 16]; 2],
    r1c: [[[Cell; 8]; 2]; 16],
    tsc: Vec<Cell>,
    band: [u8; 576],
}

#[inline]
fn b(x: bool) -> i32 {
    x as i32
}

/// The bank of a granule and channel (C.1), and whether it is a long-block bank.
fn bank_of(f: &Frame, g: &Gran, ch: usize) -> (usize, bool) {
    let short = (g.block_type == 2) as usize;
    let bank = if f.mode == 1 && f.mode_ext & 1 == 1 {
        2 + 2 * short + ch
    } else if f.mode == 1 && f.mode_ext == 2 && ch == 1 {
        6 + short
    } else {
        short
    };
    (bank, matches!(bank, 0 | 2 | 3 | 6))
}

/// The cheapest of the candidate tables for a region's values (C.6).
fn predict_table(x: &[i32; 576], lo: usize, hi: usize) -> usize {
    let mx = x[lo..hi].iter().map(|v| v.abs()).max().unwrap_or(0);
    let idx = if mx <= 15 { mx } else { 15 + bitlen(mx - 15) } as usize;
    if idx >= CAND.len() {
        return 0;
    }
    let (mut best, mut pred) = (99999i64, 0usize);
    for &t in CAND[idx].iter() {
        if t == 0 {
            break;
        }
        let t = t as usize;
        let Some((codes, dim)) = big_table(t) else {
            continue;
        };
        let lb = LINBITS[t] as i64;
        let mut cost: i64 = 0;
        let mut l = lo;
        while l + 1 < hi + 1 && l < hi {
            let (mut a, mut c) = (x[l].abs(), x[l + 1].abs());
            let mut e = 0;
            if a > 14 {
                e += lb;
                a = 15;
            }
            if c > 14 {
                e += lb;
                c = 15;
            }
            let len = if (a as usize) < dim && (c as usize) < dim {
                codes[a as usize * dim + c as usize].1 as i64
            } else {
                1000
            };
            cost += e + len + (a > 0) as i64 + (c > 0) as i64;
            l += 2;
        }
        if cost < best {
            best = cost;
            pred = t;
        }
    }
    pred
}

impl SpecModel {
    pub(crate) fn new() -> Self {
        SpecModel {
            banks: (0..8).map(|_| Bank::new()).collect(),
            prev_e1: [0; 8],
            prev_e2: [0; 8],
            e2p: cells(8 * 13 * E_NODES),
            e2s: vec![Sse4h::new(); 8 * E_NODES],
            e1p: cells(8 * 13 * E_NODES),
            e1s: vec![Sse4h::new(); 8 * E_NODES],
            bvesc: Cell::NEW,
            bvtree: cells(512),
            bveq0: Cell::NEW,
            bveq1: Cell::NEW,
            r0c: [[Cell::NEW; 16]; 2],
            r1c: [[[Cell::NEW; 8]; 2]; 16],
            tsc: cells(32 * 3 * 32),
            band: band_of_line(),
        }
    }

    /// Passes 1 to 4 for one frame (C.0).
    pub(crate) fn frame<I: Io>(&mut self, io: &mut I, f: &mut Frame) -> R<()> {
        let (ngr, nch) = (f.ngr(), f.nch());
        let mut ext = [[(0i32, 0i32); 2]; 2];
        for gr in 0..ngr {
            for ch in 0..nch {
                let (bank, _) = bank_of(f, &f.g[gr][ch], ch);
                ext[gr][ch] = self.extents(io, &mut f.g[gr][ch], bank)?;
            }
        }
        for gr in 0..ngr {
            for ch in 0..nch {
                let (bank, long) = bank_of(f, &f.g[gr][ch], ch);
                let sl = if long {
                    sl_of(f, &f.g[gr][ch])
                } else {
                    [0; 21]
                };
                let (e2, e1) = ext[gr][ch];
                self.values(io, &mut f.g[gr][ch], ch, bank, &sl, e1, e2)?;
            }
        }
        let row = f.row();
        let mpeg1 = f.mpeg1();
        for gr in 0..ngr {
            for ch in 0..nch {
                self.regions(io, &mut f.g[gr][ch], ch, row, mpeg1)?;
            }
        }
        Ok(())
    }

    /// E2, E1 and big_values of one granule and channel (C.3).
    fn extents<I: Io>(&mut self, io: &mut I, g: &mut Gran, bank: usize) -> R<(i32, i32)> {
        let r = rates();
        let x = &g.values;
        let enc_e1 = x.iter().rposition(|&v| v != 0).map_or(0, |i| i as i32 + 1);
        let enc_e2 = x
            .iter()
            .rposition(|&v| v.abs() >= 2)
            .map_or(0, |i| i as i32 + 1);
        let ctx = (bank * 13 + (self.prev_e2[bank] / 48) as usize) * E_NODES;
        let (e2p, e2s) = (&mut self.e2p, &mut self.e2s);
        let e2 = tree_with(10, -1, 577, enc_e2, |n, v| {
            refined4h(
                io,
                &mut e2p[ctx + n],
                &r.r20,
                0x1364,
                &mut e2s[bank * E_NODES + n],
                &r.r120,
                v,
            )
        })?;
        let ctx = (bank * 13 + (self.prev_e1[bank] / 48) as usize) * E_NODES;
        let (e1p, e1s) = (&mut self.e1p, &mut self.e1s);
        let e1 = tree_with(10, e2 - 1, 577, enc_e1, |n, v| {
            refined4h(
                io,
                &mut e1p[ctx + n],
                &r.r20,
                0x1000,
                &mut e1s[bank * E_NODES + n],
                &r.r150,
                v,
            )
        })?;
        self.prev_e2[bank] = e2;
        self.prev_e1[bank] = e1;
        let a = (e2 + 1) >> 1;
        let hb = ((e1 + 1) >> 1).min(a + 2);
        let want = g.big_values;
        let esc = bit(
            io,
            &mut self.bvesc,
            &r.r999,
            16,
            (want < a || want > hb) as u32,
        )?;
        g.big_values = if esc == 1 {
            tree(io, &mut self.bvtree, 9, -1, 289, &r.r250, 32, want)?
        } else {
            let mut bv = a;
            if hb != a {
                let eq = bit(io, &mut self.bveq0, &r.r250, 32, (want == a) as u32)?;
                if eq == 0 {
                    bv = a + 1;
                    if hb != a + 1 {
                        let eq = bit(io, &mut self.bveq1, &r.r250, 32, (want == a + 1) as u32)?;
                        if eq == 0 {
                            bv = a + 2;
                        }
                    }
                }
            }
            bv
        };
        Ok((e2, e1))
    }

    /// The values of one granule and channel (C.4).
    #[allow(clippy::too_many_arguments)]
    fn values<I: Io>(
        &mut self,
        io: &mut I,
        g: &mut Gran,
        ch: usize,
        bank: usize,
        sl: &[i32; 21],
        e1: i32,
        e2: i32,
    ) -> R<()> {
        let r = rates();
        let band = &self.band;
        let k = &mut self.banks[bank];
        let (mut p1, mut p2, mut p3, mut pu, mut q) = (0i32, 0i32, 0i32, 0i32, 0i32);
        let c1 = g.c1;
        for i in 0..576usize {
            let ii = i as i32;
            if ii >= e1 {
                k.h2[i] = k.h1[i];
                k.h1[i] = k.h0[i];
                k.h0[i] = 0;
                continue;
            }
            let enc = g.values[i];
            let ea = enc.abs();
            let (h0, h1, h2) = (k.h0[i].abs(), k.h1[i].abs(), k.h2[i].abs());
            let pv = p1.abs();
            let z = if p1 != 0 {
                0
            } else if p2 != 0 {
                1
            } else if p3 != 0 {
                2
            } else {
                3
            };
            let zc = if z <= 1 { 0 } else { z - 1 };
            let bnd = band[i] as usize;
            let sf = sl[bnd];
            let z2 = b(z >= 2);

            // C.4.1 zero flag
            let mut zero = false;
            if ii != e1 - 1 && ii != e2 - 1 {
                let want = (ea == 0) as u32;
                let x = if ii < e2 {
                    let a = h0.min(3) + b(h0 > 5);
                    let w = b(ii >= 1 && pu == 0 && h0 == 0);
                    let sel = (a * 2 + z2) as usize;
                    let hb = k.zh_a[ch][sel];
                    let ctx = ((((a + 5 * (pv.min(3) + b(pv > 4))) * 2 + w) * 3 + zc) * 8
                        + (hb & 7) as i32) as usize;
                    let pi = (i >> 1) * 28 + (h1.min(3) * 7 + sf.min(5) + b(sf > 7)) as usize;
                    let x = refined(
                        io,
                        &mut k.zp_a[pi],
                        &r.r100,
                        0x1555,
                        &mut k.zs_a[ch * 1200 + ctx],
                        &r.r400,
                        want,
                    )?;
                    k.zh_a[ch][sel] = hb.wrapping_mul(2).wrapping_add(x as u8);
                    x
                } else {
                    let sel = (sf.min(1) + 2 * z2) as usize;
                    let hb = k.zh_b[ch][sel];
                    let w2 = b(ii >= 2 && p2 == 0 && p1 == 0);
                    let run = (hb.trailing_ones() as i32).min(5);
                    let gg = b(h0 > 5) + h0.min(1) + 3 * (b(pv > 4) + pv.min(2));
                    let ctx = ((((gg * 2 + z2) * 2 + w2) * 6 + run) * 2 + c1) as usize;
                    let pi = (i >> 1) * 6 + sf.min(2) as usize;
                    let x = refined(
                        io,
                        &mut k.zp_b[pi],
                        &r.r100,
                        0xCCC,
                        &mut k.zs_b[ch * 576 + ctx],
                        &r.r200,
                        want,
                    )?;
                    k.zh_b[ch][sel] = hb.wrapping_mul(2).wrapping_add(x as u8);
                    x
                };
                zero = x == 1;
            }

            let mut mag = 0i32;
            if !zero {
                // C.4.2 "magnitude is 1"
                let one = if ii == e2 - 1 {
                    false
                } else if ii >= e2 {
                    true
                } else {
                    let sel = (b(h0 > 1) + b(h0 > 2)) as usize;
                    let hb = k.oneh[ch][sel];
                    let c0 = b(ii >= 1 && pu.abs() >= 3);
                    let sctx = b(ii > 64)
                        + ((((h0.min(4) + 5 * (b(pv > 6) + pv.min(4))) * 2 + c0) * 8
                            + (hb & 7) as i32)
                            * 2
                            + ch as i32)
                            * 2;
                    let pos = if ii < 61 { ii } else { (ii >> 1) + 30 };
                    let c2 = b(ii >= 2 && p2.abs() >= 3);
                    let c3 = b(ii >= 3 && p3.abs() >= 3);
                    let pctx =
                        (((b(h1 > 2) + b(h1 > 4) + 3 * (sf.min(3) + 4 * pos)) * 2 + c2) * 2) + c3;
                    let bias = if ii < 61 { 0xCCC } else { 0x1555 };
                    let x = refined(
                        io,
                        &mut k.onep[pctx as usize],
                        &r.r45,
                        bias,
                        &mut k.ones[ch * 1920 + sctx as usize],
                        &r.r350,
                        (ea == 1) as u32,
                    )?;
                    k.oneh[ch][sel] = hb.wrapping_mul(2).wrapping_add(x as u8);
                    x == 1
                };
                if one {
                    mag = 1;
                    // C.4.5 sign of a magnitude 1
                    let s = k.sh[i];
                    let s0 = s & 1;
                    let sel = ((((b(h0 == 0) * 2 + s0) * 2 + b(p1 == 0)) * 2) + b(p1 < 0)) as usize;
                    let hb = k.sgh1[ch][sel];
                    let pctx = b(h1 > 0)
                        + b(h1 > 1)
                        + 3 * (((b(ii < e2) + 2 * (s & 0x1FF)) * 2) + ch as i32);
                    let sctx = (s0
                        + 2 * (b(h0 == 0)
                            + 2 * (b(ii > 16)
                                + b(ii > 60)
                                + b(ii > 100)
                                + b(ii > 200)
                                + b(ii >= e2))))
                        * 4
                        + (hb & 3) as i32;
                    let neg = refined(
                        io,
                        &mut k.sgp1[pctx as usize],
                        &r.r999,
                        0x1C71,
                        &mut k.sgs1[ch * 96 + sctx as usize],
                        &r.r175,
                        (enc < 0) as u32,
                    )?;
                    k.sgh1[ch][sel] = hb.wrapping_mul(2).wrapping_add(neg as u8);
                    if neg == 1 {
                        mag = -1;
                    }
                } else {
                    // C.4.3 magnitude >= 2
                    let qn = (12 * h0 + 6 * h1 + 5 * k.avg[i]) / 53;
                    let xq = ((qn.wrapping_mul(462)) >> 8).max(1) - 1;
                    let ll = (bitlen(xq) + 1).clamp(2, 9);
                    let l = ll - 2;
                    let c2 = b(ii >= 2 && p2.abs() >= 3);
                    let c3 = b(ii >= 3 && p3.abs() >= 3);
                    let ch32 = ch as i32;
                    // is 2
                    let sel = h0.min(5) as usize;
                    let hb = k.twoh[ch][sel];
                    let sctx = sf.min(6) + 7 * (bnd as i32 * 4 + (hb & 3) as i32);
                    let x2 = ((k.m2h[i] & 1)
                        + 2 * (b(h2 > 2)
                            + 2 * (2 * (b(h0 > 1) + b(h0 > 2) + b(h0 > 4)) + b(h1 > 2))))
                        * 2
                        + b((q.wrapping_mul(564) >> 8) < pv);
                    let t = b(pv > 1) + b(pv > 2) + b(pv > 3) + 4 * x2;
                    let pctx = (((t * 2 + c2) * 2 + c3) * 6 + l.min(5)) * 2 + ch32;
                    let rate = if ii < 61 { &r.r150 } else { &r.r200 };
                    let is2 = refined(
                        io,
                        &mut k.twop[pctx as usize],
                        rate,
                        0xCCC,
                        &mut k.twos[ch * 588 + sctx as usize],
                        &r.r512,
                        (ea == 2) as u32,
                    )?;
                    k.twoh[ch][sel] = hb.wrapping_mul(2).wrapping_add(is2 as u8);
                    k.m2h[i] = k.m2h[i].wrapping_mul(2).wrapping_add(is2 as i32);
                    if is2 == 1 {
                        mag = 2;
                    } else {
                        // is 3
                        let sel = h0.min(4) as usize;
                        let hb = k.thrh[ch][sel];
                        let sctx = sf.min(4) + 5 * ((bnd as i32 >> 1) * 4 + (hb & 3) as i32);
                        let y = ((k.m3h[i] & 1) + 2 * (b(h1 > 4) + 2 * (b(h0 > 2) + b(h0 > 4))))
                            * 2
                            + b((q.wrapping_mul(666) >> 8) < pv);
                        let a3 = (b(pv > 2) + b(pv > 4) + 3 * y) * 2 + c2;
                        let pctx = (l.min(5) + 6 * (a3 * 2 + c3)) * 2 + ch32;
                        let is3 = refined(
                            io,
                            &mut k.thrp[pctx as usize],
                            &r.r200,
                            0x924,
                            &mut k.thrs[ch * 220 + sctx as usize],
                            &r.r400,
                            (ea == 3) as u32,
                        )?;
                        k.thrh[ch][sel] = hb.wrapping_mul(2).wrapping_add(is3 as u8);
                        k.m3h[i] = k.m3h[i].wrapping_mul(2).wrapping_add(is3 as i32);
                        if is3 == 1 {
                            mag = 3;
                        } else {
                            let m = b(pv > 4) + b(pv > 8) + 3 * (b(h0 > 4) + b(h0 > 8));
                            let c2p = b(ii >= 2 && p2.abs() >= 5);
                            let pctx = (sf.min(2) + 5 * (l.min(6) + 8 * (m * 2 + c2p))) * 2 + ch32;
                            for kk in 4..=8usize {
                                let x = refined(
                                    io,
                                    &mut k.kp[(kk - 4) * 1440 + pctx as usize],
                                    &r.r200,
                                    0x800,
                                    &mut k.ks[((kk - 4) * 2 + ch) * 21 + bnd],
                                    &r.r400,
                                    (ea == kk as i32) as u32,
                                )?;
                                if x == 1 {
                                    mag = kk as i32;
                                    break;
                                }
                            }
                            if mag == 0 {
                                let big = refined(
                                    io,
                                    &mut k.bigp[l as usize],
                                    &r.r400,
                                    0x800,
                                    &mut k.bigs[ch],
                                    &r.r350,
                                    (ea > 511) as u32,
                                )?;
                                mag = if big == 0 {
                                    let set = (5 * l + sf.min(4)) as usize * 512;
                                    let gsel =
                                        b(h0 > 16) + 2 * (b(pv > 16) + b(pv > 32) + b(pv > 64));
                                    let sset = gsel as usize * 512;
                                    let (mt, mts) = (&mut k.mt, &mut k.mts);
                                    tree_with(9, 8, 512, ea, |n, v| {
                                        refined(
                                            io,
                                            &mut mt[set + n],
                                            &r.r400,
                                            0xCCC,
                                            &mut mts[sset + n],
                                            &r.r200,
                                            v,
                                        )
                                    })?
                                } else {
                                    tree_with(14, 511, 8207, ea, |_, v| half(io, v))?
                                };
                            }
                        }
                    }
                    // C.4.4 sign
                    let s = k.sh[i];
                    let sel = (((((s & 1) + 2 * b(h0 == 0)) * 2 + b(p1 == 0)) * 2 + b(p1 < 0)) * 2
                        + b(p2 < 0)) as usize;
                    let hb = k.sgh2[ch][sel];
                    let pctx =
                        b(h1 > 0) + b(h1 > 2) + 3 * (b(mag > 16) + 2 * ((s & 0x7FF) * 2 + ch32));
                    let c = (s & 3) + 4 * (b(h0 > 0) + b(h0 > 1) + b(h0 > 4));
                    let sctx = (b(ii > 16) + b(ii > 60) + b(ii > 100) + b(ii > 200) + 5 * c) * 4
                        + (hb & 3) as i32;
                    let neg = refined(
                        io,
                        &mut k.sgp2[pctx as usize],
                        &r.r120,
                        0x1000,
                        &mut k.sgs2[ch * 320 + sctx as usize],
                        &r.r250,
                        (enc < 0) as u32,
                    )?;
                    k.sgh2[ch][sel] = hb.wrapping_mul(2).wrapping_add(neg as u8);
                    k.avg[i] = k.avg[i].wrapping_mul(6) / 7 + mag;
                    q = qn;
                    if neg == 1 {
                        mag = -mag;
                    }
                }
            }

            // C.4.6
            let v = mag;
            p3 = p2;
            p2 = p1;
            p1 = v;
            k.sh[i] = k.sh[i].wrapping_mul(2).wrapping_add(b(v < 0));
            g.values[i] = v;
            pu = k.h0[i];
            k.h2[i] = k.h1[i];
            k.h1[i] = k.h0[i];
            k.h0[i] = v;
        }
        // lines past E1 are 0 in the decoder; the encoder's record must agree
        Ok(())
    }

    /// region0_count, region1_count and table_select of one granule and channel (C.6).
    fn regions<I: Io>(
        &mut self,
        io: &mut I,
        g: &mut Gran,
        ch: usize,
        row: usize,
        mpeg1: bool,
    ) -> R<()> {
        let r = rates();
        let (r0, r1) = if g.ws == 0 {
            g.region0 = tree(io, &mut self.r0c[ch], 4, -1, 16, &r.r20, 16, g.region0)?;
            let r0 = g.region0 as usize;
            g.region1 = tree(io, &mut self.r1c[r0][ch], 3, -1, 8, &r.r28, 16, g.region1)?;
            (g.region0, g.region1)
        } else {
            let r0 = if mpeg1 || g.block_type != 2 { 7 } else { 5 };
            g.region0 = r0;
            g.region1 = 22;
            (r0, 22)
        };
        let nreg = (3 - g.ws) as usize;
        let bb = (2 * g.big_values) as usize;
        let sfb = &SFB[row];
        let b1 = (sfb[(r0 + 1) as usize] as usize).min(bb);
        let b2 = (sfb[(r0 + r1 + 2).min(22) as usize] as usize).min(bb);
        let bounds = [0, b1, b2, bb];
        for j in 0..nreg {
            let (lo, hi) = (bounds[j], bounds[j + 1]);
            let pred = if lo < hi {
                predict_table(&g.values, lo, hi)
            } else {
                predict_table(&g.values, lo, lo)
            };
            let base = (pred * 3 + j) * 32;
            let cs = &mut self.tsc[base..base + 32];
            g.table_select[j] = tree(io, cs, 5, -1, 32, &r.r20, 2, g.table_select[j])?;
        }
        Ok(())
    }
}

#[cfg(test)]
pub(crate) fn predict_for_test(x: &[i32; 576], lo: usize, hi: usize) -> usize {
    predict_table(x, lo, hi)
}
