//! The binary range coder of the mpz method and its bit models: the adaptive cell with its
//! rate tables, the bounded binary-tree integer, the run-state bit and the secondary
//! estimation (SSE) stages that refine a cell's probability.
//!
//! Every model routine takes an `Io`: the decoder (`RangeDecoder`) returns the bit it reads;
//! the test encoder writes the bit it is given. Probabilities are of a 0 bit, in 1/32768.

use std::sync::OnceLock;

use super::{bad, R};

/// One coding direction. `code` decides (decoder) or writes (encoder) one bit with
/// probability `p` of a 0 (1..=32767); the decoder ignores `bit`.
pub(crate) trait Io {
    fn code(&mut self, p: u32, bit: u32) -> R<u32>;
}

/// The bound both directions split the range at.
#[inline]
fn bound(range: u32, p: u32) -> u32 {
    if range < 1 << 28 {
        p.wrapping_mul(range >> 11) >> 4
    } else {
        p.wrapping_mul(range >> 15)
    }
}

/// The decoder: reads the coded body a byte at a time; a byte past the end is damage.
pub(crate) struct RangeDecoder<'a> {
    data: &'a [u8],
    at: usize,
    range: u32,
    code: u32,
}

impl<'a> RangeDecoder<'a> {
    pub(crate) fn new(data: &'a [u8]) -> R<Self> {
        let mut d = RangeDecoder {
            data,
            at: 0,
            range: u32::MAX,
            code: 0,
        };
        for _ in 0..5 {
            d.code = (d.code << 8) | d.byte()? as u32;
        }
        Ok(d)
    }

    #[inline]
    fn byte(&mut self) -> R<u8> {
        match self.data.get(self.at) {
            Some(&b) => {
                self.at += 1;
                Ok(b)
            }
            None => Err(bad("the mpz stream ended too early (damaged or cut)")),
        }
    }

    /// Bytes the decoder has read so far.
    pub(crate) fn taken(&self) -> usize {
        self.at
    }
}

impl Io for RangeDecoder<'_> {
    #[inline]
    fn code(&mut self, p: u32, _bit: u32) -> R<u32> {
        let b = bound(self.range, p);
        let bit = if self.code < b {
            self.range = b;
            0
        } else {
            self.code -= b;
            self.range -= b;
            1
        };
        while self.range < 1 << 24 {
            self.range <<= 8;
            self.code = (self.code << 8) | self.byte()? as u32;
        }
        Ok(bit)
    }
}

/// The encoder that mirrors RangeDecoder (tests only): a carry-propagating range encoder
/// whose first byte is always 0 and which ends with a 5-byte flush, so the decoder reads
/// exactly the bytes written.
#[cfg(test)]
pub(crate) struct RangeEncoder {
    low: u64,
    range: u32,
    cache: u8,
    pending: u64,
    pub(crate) out: Vec<u8>,
}

#[cfg(test)]
impl RangeEncoder {
    pub(crate) fn new() -> Self {
        RangeEncoder {
            low: 0,
            range: u32::MAX,
            cache: 0,
            pending: 1,
            out: Vec::new(),
        }
    }

    fn shift_low(&mut self) {
        if self.low < 0xFF00_0000 || self.low >= 1 << 32 {
            let carry = (self.low >> 32) as u8;
            let mut c = self.cache;
            while self.pending > 0 {
                self.out.push(c.wrapping_add(carry));
                c = 0xFF;
                self.pending -= 1;
            }
            self.cache = (self.low >> 24) as u8;
        }
        self.pending += 1;
        self.low = (self.low & 0x00FF_FFFF) << 8;
    }

    pub(crate) fn finish(mut self) -> Vec<u8> {
        for _ in 0..5 {
            self.shift_low();
        }
        self.out
    }
}

#[cfg(test)]
impl Io for RangeEncoder {
    fn code(&mut self, p: u32, bit: u32) -> R<u32> {
        let b = bound(self.range, p);
        if bit == 0 {
            self.range = b;
        } else {
            self.low += b as u64;
            self.range -= b;
        }
        while self.range < 1 << 24 {
            self.range <<= 8;
            self.shift_low();
        }
        Ok(bit)
    }
}

// --- rate tables ---------------------------------------------------------------------------

/// A rate table: T[0] = N - 1, then the rates for counts 1..N-1 (4.4).
pub(crate) type Rate = [u16];

/// Builds the rate table (A, N).
pub(crate) fn rate_table(a: u32, n: usize) -> Vec<u16> {
    let mut t = vec![0u16; n];
    t[0] = (n - 1) as u16;
    let k = 65536 - 65536 / a;
    let mut c: u32 = 0;
    for slot in t.iter_mut().skip(1) {
        c = c.wrapping_mul(k) >> 16;
        c += 16;
        *slot = (524288 / c) as u16;
    }
    t
}

/// The rate tables the decoder uses, by their (A, N). (The specification lists two more,
/// (700, 4096) and (450, 2750), that no decoding site uses; the tests check them too.)
pub(crate) struct Rates {
    pub r999: Vec<u16>,
    pub r512: Vec<u16>,
    pub r400: Vec<u16>,
    pub r350: Vec<u16>,
    pub r250: Vec<u16>,
    pub r200: Vec<u16>,
    pub r175: Vec<u16>,
    pub r150: Vec<u16>,
    pub r120: Vec<u16>,
    pub r100: Vec<u16>,
    pub r64: Vec<u16>,
    pub r45: Vec<u16>,
    pub r40: Vec<u16>,
    pub r28: Vec<u16>,
    pub r20: Vec<u16>,
}

/// The tables, built once.
pub(crate) fn rates() -> &'static Rates {
    static RATES: OnceLock<Rates> = OnceLock::new();
    RATES.get_or_init(|| Rates {
        r999: rate_table(999, 5000),
        r512: rate_table(512, 3200),
        r400: rate_table(400, 2400),
        r350: rate_table(350, 2050),
        r250: rate_table(250, 1400),
        r200: rate_table(200, 1050),
        r175: rate_table(175, 950),
        r150: rate_table(150, 800),
        r120: rate_table(120, 600),
        r100: rate_table(100, 460),
        r64: rate_table(64, 300),
        r45: rate_table(45, 200),
        r40: rate_table(40, 200),
        r28: rate_table(28, 128),
        r20: rate_table(20, 100),
    })
}

// --- cells -----------------------------------------------------------------------------------

/// An adaptive bit model: p (of a 0 bit) and a hit count.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Cell {
    pub p: u16,
    pub n: u16,
}

impl Cell {
    pub(crate) const NEW: Cell = Cell { p: 0x4000, n: 1 };
}

impl Default for Cell {
    fn default() -> Self {
        Cell::NEW
    }
}

/// A vector of `n` fresh cells.
pub(crate) fn cells(n: usize) -> Vec<Cell> {
    vec![Cell::NEW; n]
}

/// The cell update of 4.3 with rate table `t` and bias `b`.
#[inline]
pub(crate) fn update(c: &mut Cell, bit: u32, t: &Rate, b: i32) {
    let n = (c.n as u32 + 1).min(t[0] as u32);
    c.n = n as u16;
    let r = t[n as usize] as i32;
    let q = ((32768 - r) * c.p as i32 + 32767) >> 15;
    let d = (r * b) >> 15;
    let p = if bit == 0 { q + (r - d) } else { q + d };
    c.p = p.clamp(1, 32767) as u16;
}

/// A plain coded bit: decide with the cell, then update it.
#[inline]
pub(crate) fn bit<I: Io>(io: &mut I, c: &mut Cell, t: &Rate, b: i32, v: u32) -> R<u32> {
    let x = io.code(c.p as u32, v)?;
    update(c, x, t, b);
    Ok(x)
}

/// A bit with the fixed probability one half (no model).
#[inline]
pub(crate) fn half<I: Io>(io: &mut I, v: u32) -> R<u32> {
    io.code(16384, v)
}

/// The bounded binary-tree integer of 4.5: `nbits` bits, most significant first, values
/// strictly between `lo` and `hi`; `f(node, bit)` codes one unforced bit of the given node.
/// `v_in` is the value to write (the decoder passes anything).
#[inline]
pub(crate) fn tree_with(
    nbits: u32,
    lo: i32,
    hi: i32,
    v_in: i32,
    mut f: impl FnMut(usize, u32) -> R<u32>,
) -> R<i32> {
    let mut v: i32 = 0;
    for k in (0..nbits).rev() {
        let node = ((v + (1 << nbits)) >> (k + 1)) as usize;
        let bit = if v + (1 << k) - 1 <= lo {
            1
        } else if v + (1 << k) >= hi {
            0
        } else {
            f(node, ((v_in >> k) & 1) as u32)?
        };
        v |= (bit as i32) << k;
    }
    Ok(v)
}

/// A bounded tree over plain cells (`cells` holds at least 2^nbits cells).
#[inline]
#[allow(clippy::too_many_arguments)]
pub(crate) fn tree<I: Io>(
    io: &mut I,
    cells: &mut [Cell],
    nbits: u32,
    lo: i32,
    hi: i32,
    t: &Rate,
    b: i32,
    v_in: i32,
) -> R<i32> {
    tree_with(nbits, lo, hi, v_in, |node, x| {
        bit(io, &mut cells[node], t, b, x)
    })
}

/// A run-state block (D.3.4): 32 cells chosen by how often the same bit came in a row.
#[derive(Clone)]
pub(crate) struct RunBit {
    cells: [Cell; 32],
    s: usize,
    last: u32,
}

impl RunBit {
    pub(crate) fn new() -> Self {
        RunBit {
            cells: [Cell::NEW; 32],
            s: 0,
            last: 0,
        }
    }

    pub(crate) fn code<I: Io>(&mut self, io: &mut I, t: &Rate, b: i32, v: u32) -> R<u32> {
        let x = bit(io, &mut self.cells[self.s], t, b, v)?;
        if self.s < 31 {
            self.s += 1;
        }
        if self.s != 1 && x != self.last {
            self.s = 0;
        }
        self.last = x;
        Ok(x)
    }
}

/// An SSE stage of P points (K = P - 1 intervals): values (probability + 0x2000) and counts.
#[derive(Clone, Copy)]
pub(crate) struct Sse<const P: usize> {
    v: [u16; P],
    c: [u16; P],
}

impl<const P: usize> Sse<P> {
    pub(crate) fn new() -> Self {
        let k = (P - 1) as u32;
        let mut v = [0u16; P];
        for (j, slot) in v.iter_mut().enumerate() {
            *slot = (0x2000 + j as u32 * 0x8000 / k) as u16;
        }
        Sse { v, c: [50; P] }
    }
}

impl<const P: usize> Default for Sse<P> {
    fn default() -> Self {
        Self::new()
    }
}

/// A vector of `n` fresh SSE stages.
pub(crate) fn sses<const P: usize>(n: usize) -> Vec<Sse<P>> {
    vec![Sse::<P>::new(); n]
}

/// One bit refined by an SSE stage (C.2.3, D.3.6): the primary cell `c` (rate `tp`, bias
/// `bp`) is interpolated through the stage `s` (rate `ts`), both are updated with the bit.
#[inline]
#[allow(clippy::too_many_arguments)]
pub(crate) fn refined<I: Io, const P: usize>(
    io: &mut I,
    c: &mut Cell,
    tp: &Rate,
    bp: i32,
    s: &mut Sse<P>,
    ts: &Rate,
    v: u32,
) -> R<u32> {
    let k = (P - 1) as i32;
    let u = c.p as i32 * k;
    let j = (u >> 15) as usize;
    let f = u & 0x7FFF;
    let (v0, v1) = (s.v[j] as i32, s.v[j + 1] as i32);
    let x = ((v1 * f + (32768 - f) * v0) >> 15) - 0x2000;
    let (q, t) = if x < 1 {
        (1, 0)
    } else if x > 0x7FFF {
        (0x7FFF, 0x8000)
    } else {
        (x, x)
    };
    let x = io.code(q as u32, v)?;
    let r = ts[s.c[j] as usize] as i32;
    s.c[j] = (s.c[j] + 1).min(ts[0]);
    let mut e = (t * 32768 - t * r) >> 15;
    if x == 0 {
        e += r;
    }
    let d = v0 - v1;
    let sh = (f * d + 0x7FFF) >> 15;
    s.v[j] = (e + 0x2000 + sh) as u16;
    s.v[j + 1] = (e - (d - sh) + 0x2000) as u16;
    update(c, x, tp, bp);
    Ok(x)
}

/// SSE-4H (C.2.3): four SSE-5 stages chosen by the last two bits coded with it.
#[derive(Clone, Copy)]
pub(crate) struct Sse4h {
    s: [Sse<6>; 4],
    h: u16,
}

impl Sse4h {
    pub(crate) fn new() -> Self {
        Sse4h {
            s: [Sse::new(); 4],
            h: 0,
        }
    }
}

#[inline]
pub(crate) fn refined4h<I: Io>(
    io: &mut I,
    c: &mut Cell,
    tp: &Rate,
    bp: i32,
    s: &mut Sse4h,
    ts: &Rate,
    v: u32,
) -> R<u32> {
    let x = refined(io, c, tp, bp, &mut s.s[(s.h & 3) as usize], ts, v)?;
    s.h = s.h.wrapping_mul(2).wrapping_add(x as u16);
    Ok(x)
}

/// A stage's value at point `j` (tests).
#[cfg(test)]
pub(crate) fn sse_value<const P: usize>(s: &Sse<P>, j: usize) -> u16 {
    s.v[j]
}

/// The encoder's range (tests).
#[cfg(test)]
pub(crate) fn range_of(e: &RangeEncoder) -> u32 {
    e.range
}
