//! The second stage of a normal grzip block: runs of equal bytes, each sent as its rank in an
//! adaptive list (MTF or WFC) and its length, through an adaptive binary range coder.

use super::{bad, GrzipError};

type R<T> = Result<T, GrzipError>;

/// Zero bytes read past the end of the payload before it is refused.
const PAST_END: u32 = 16;

struct Range<'a> {
    data: &'a [u8],
    at: usize,
    past: u32,
    range: u32,
    code: u32,
}

impl<'a> Range<'a> {
    fn new(data: &'a [u8]) -> R<Self> {
        let mut r = Range {
            data,
            at: 0,
            past: 0,
            range: u32::MAX,
            code: 0,
        };
        for _ in 0..5 {
            r.code = (r.code << 8) | r.byte()? as u32;
        }
        Ok(r)
    }

    #[inline]
    fn byte(&mut self) -> R<u8> {
        if let Some(&b) = self.data.get(self.at) {
            self.at += 1;
            return Ok(b);
        }
        self.past += 1;
        if self.past > PAST_END {
            return Err(bad("the grzip data ended inside a block"));
        }
        Ok(0)
    }

    #[inline]
    fn get(&mut self, total: u32) -> R<u32> {
        self.range /= total;
        if self.range == 0 {
            return Err(bad("damaged grzip data (a range coder error)"));
        }
        let v = self.code / self.range;
        if v >= total {
            return Err(bad("damaged grzip data (a range coder error)"));
        }
        Ok(v)
    }

    #[inline]
    fn consume(&mut self, cum: u32, freq: u32) -> R<()> {
        self.code = self.code.wrapping_sub(cum.wrapping_mul(self.range));
        self.range = self.range.wrapping_mul(freq);
        while self.range < 1 << 24 {
            self.code = (self.code << 8) | self.byte()? as u32;
            self.range <<= 8;
        }
        Ok(())
    }

    /// One bit with probability `p0` (of a 0, in 1/2048).
    #[inline]
    fn bit(&mut self, p0: u32) -> R<u32> {
        // get(2048) < p0, without the division
        let r = self.range >> 11;
        if r == 0 || self.code >= r.wrapping_mul(2048) {
            return Err(bad("damaged grzip data (a range coder error)"));
        }
        self.range = r;
        if self.code < r * p0 {
            self.consume(0, p0)?;
            Ok(0)
        } else {
            self.consume(p0, 2048 - p0)?;
            Ok(1)
        }
    }
}

#[inline]
fn adapt(p: &mut u16, bit: u32, k: u32) {
    if bit == 0 {
        *p += (2048 - *p) >> k;
    } else {
        *p -= *p >> k;
    }
}

const BEGIN: [usize; 7] = [3, 5, 9, 17, 33, 65, 129];
const WFC_W: [i32; 12] = [114688, 7272, 4240, 2364, 1263, 649, 320, 153, 70, 31, 14, 8];
const HIST: usize = 2048;
const TERMINAL: u16 = 256;

/// The rank list: MTF, or WFC with its weights and run history.
struct List {
    wfc: bool,
    /// list[256] is WFC's terminal entry
    list: [u16; 257],
    pos: [u16; 256],
    weight: [i32; 257],
    hist: [u8; HIST],
    runs: usize,
}

impl List {
    fn new(wfc: bool) -> Self {
        let mut l = List {
            wfc,
            list: [0; 257],
            pos: [0; 256],
            weight: [0; 257],
            hist: [0; HIST],
            runs: 0,
        };
        for i in 0..256 {
            l.list[i] = i as u16;
            l.pos[i] = i as u16;
        }
        l.list[256] = TERMINAL;
        l.weight[256] = -1;
        l
    }

    fn move_front(&mut self, idx: usize) {
        let c = self.list[idx];
        for j in (0..idx).rev() {
            let v = self.list[j];
            self.list[j + 1] = v;
            self.pos[v as usize] = (j + 1) as u16;
        }
        self.list[0] = c;
        self.pos[c as usize] = 0;
    }

    /// The byte at list position `idx`, and the list updated for it.
    fn take(&mut self, idx: usize) -> u8 {
        let c = self.list[idx] as u8;
        if !self.wfc {
            self.move_front(idx);
            return c;
        }
        let ci = c as usize;
        self.weight[ci] += 131072;
        self.move_front(idx);
        let n = self.runs;
        for (k, &w) in WFC_W.iter().enumerate() {
            let d = 1usize << k;
            if n < d {
                break;
            }
            let x = self.hist[(n - d) % HIST] as usize;
            self.weight[x] -= w;
            if x == ci {
                continue;
            }
            let wx = self.weight[x];
            let mut j = self.pos[x] as usize;
            while j < 256 && self.weight[self.list[j + 1] as usize] > wx {
                let v = self.list[j + 1];
                self.list[j] = v;
                self.pos[v as usize] = j as u16;
                j += 1;
            }
            self.list[j] = x as u16;
            self.pos[x] = j as u16;
        }
        self.hist[n % HIST] = c;
        self.runs += 1;
        c
    }
}

struct Model {
    g: [u32; 5],
    v: Vec<[u32; 5]>,
    h: Vec<[u32; 5]>,
    l1g: [u16; 8],
    l1c: [[u16; 8]; 8],
    l2: [[u16; 128]; 8],
    ra: Vec<[u16; 24]>,
    rb: Vec<[u16; 24]>,
    rm: [[u16; 24]; 24],
}

/// The `p` bytes of a normal block's payload (`mtf`: the list is MTF, else WFC).
pub fn decode(payload: &[u8], p: usize, mtf: bool) -> R<Vec<u8>> {
    let mut out = Vec::new();
    out.try_reserve_exact(p).map_err(|_| GrzipError::Memory)?;
    let mut rc = Range::new(payload)?;
    let mut m = Model {
        g: [1, 1, 1, 1, 4],
        v: vec![[0; 5]; 256],
        h: vec![[0; 5]; 1024],
        l1g: [1024; 8],
        l1c: [[1024; 8]; 8],
        l2: [[1024; 128]; 8],
        ra: vec![[1024; 24]; 64],
        rb: vec![[1024; 24]; 256],
        rm: [[1024; 24]; 24],
    };
    let mut list = List::new(!mtf);
    let (mut ctx_l0, mut ctx_rle, mut ctx_l1, mut ch) = (0usize, 0usize, 0usize, 0usize);
    loop {
        // rank class
        let hi = 4 * ctx_l0 + (ctx_rle & 3);
        let (gv, vv, hv) = (m.g, m.v[ch], m.h[hi]);
        let total = gv[4] + vv[4] + hv[4];
        let f = rc.get(total)?;
        let mut cum = 0;
        let mut k = 0;
        loop {
            let fr = gv[k] + vv[k] + hv[k];
            if f < cum + fr {
                rc.consume(cum, fr)?;
                break;
            }
            cum += fr;
            k += 1;
            if k == 4 {
                return Err(bad("damaged grzip data (a range coder error)"));
            }
        }
        m.g[k] += 2;
        m.g[4] += 2;
        m.v[ch][k] += 2;
        m.v[ch][4] += 2;
        m.h[hi][k] += 2;
        m.h[hi][4] += 2;
        if m.g[4] > 58 {
            for i in 0..4 {
                m.g[i] = (m.g[i] + 1) >> 1;
            }
            m.g[4] = m.g[..4].iter().sum();
        }
        for (t, cap) in [(&mut m.v[ch], 62), (&mut m.h[hi], 204)] {
            if t[4] > cap {
                for i in 0..4 {
                    t[i] >>= 1;
                }
                t[4] = t[..4].iter().sum();
            }
        }
        let rank = if k < 3 {
            k
        } else {
            let mut g = 0;
            while g < 6 {
                let p0 = (m.l1g[g] as u32 + m.l1c[ctx_l1][g] as u32) >> 1;
                let bit = rc.bit(p0)?;
                adapt(&mut m.l1g[g], bit, 4);
                adapt(&mut m.l1c[ctx_l1][g], bit, 6);
                if bit == 0 {
                    break;
                }
                g += 1;
            }
            ctx_l1 = g;
            let mut node = 1usize;
            let mut pos = 0usize;
            for _ in 0..=g {
                let cell = &mut m.l2[g][node];
                let bit = rc.bit(*cell as u32)?;
                adapt(cell, bit, 7);
                node = 2 * node + bit as usize;
                pos = 2 * pos + bit as usize;
            }
            if g == 6 && pos == 127 {
                break;
            }
            BEGIN[g] + pos
        };
        ch = list.take((rank + 1) % 256) as usize;
        let crank = rank.min(3);
        ctx_l0 = ((ctx_l0 << 2) | crank) & 0xFF;
        // run length
        let ra = ctx_rle + 16 * crank;
        let mut e = 0usize;
        loop {
            if e == 24 {
                return Err(bad("damaged grzip data (a run too long)"));
            }
            let p0 = (m.ra[ra][e] as u32 + m.rb[ch][e] as u32) >> 1;
            let bit = rc.bit(p0)?;
            adapt(&mut m.ra[ra][e], bit, 6);
            adapt(&mut m.rb[ch][e], bit, 3);
            if bit == 0 {
                break;
            }
            e += 1;
        }
        ctx_rle = ((ctx_rle << 1) | usize::from(e >= 2)) & 0xF;
        let mut n = 1usize;
        for i in 0..e {
            let cell = &mut m.rm[e][i];
            let bit = rc.bit(*cell as u32)?;
            adapt(cell, bit, 6);
            n = 2 * n + bit as usize;
        }
        if n > p - out.len() {
            return Err(bad("damaged grzip data (more bytes than the block holds)"));
        }
        out.resize(out.len() + n, ch as u8);
    }
    if out.len() != p {
        return Err(bad("damaged grzip data (fewer bytes than the block holds)"));
    }
    Ok(out)
}
