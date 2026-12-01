//! The four Tornado entropy coders (byte, bit, semi-adaptive Huffman, semi-adaptive range
//! coder), each turning the stream body into LZ77 elements. Every value read from the stream
//! is checked before it is used; nothing here panics on bad data.

use super::{bad, Bytes, Input, TorError, IMPDIST, IMPLEN};

/// One element of the LZ77 layer.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Elem {
    Lit(u8),
    /// (length, distance), both as decoded (checked by the caller).
    Match(u64, u64),
    /// (type, items): a delta-encoded table starts at the current output position.
    Table(u32, u64),
    End,
}

type R<T> = Result<T, TorError>;

/// Distance slots shared by coders 2, 3 and 4: extra bits and base of each.
pub const DBITS: [u32; 32] = [
    4, 4, 5, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13, 14, 14, 15, 15, 16, 17,
    18, 19, 21, 23, 30,
];

pub const fn dbase() -> [u64; 32] {
    let mut b = [0u64; 32];
    let mut i = 1;
    while i < 32 {
        b[i] = b[i - 1] + (1u64 << DBITS[i - 1]);
        i += 1;
    }
    b
}
pub const DBASE: [u64; 32] = dbase();

const LBITS2: [u32; 8] = [0, 0, 0, 1, 2, 4, 8, 30];
const LBASE2: [u64; 8] = [0, 1, 2, 3, 5, 9, 25, 281];

const LBITS: [u32; 16] = [0, 0, 0, 0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 8, 30];
const LBASE: [u64; 16] = [0, 1, 2, 3, 4, 5, 6, 7, 9, 11, 15, 19, 27, 35, 51, 307];

pub const NSYM: usize = 842;
const EOB: usize = 832;
const REPCHAR: usize = 833;

// --- bit reader (coders 2 and 3) -------------------------------------------------------------

/// Little-endian bit stream: the first bit read is the least significant.
#[derive(Default)]
pub struct Bits {
    buf: u64,
    n: u32,
}

impl Bits {
    #[inline]
    fn need(&mut self, k: u32, b: &mut Bytes, src: &mut dyn Input) -> R<()> {
        while self.n < k {
            self.buf |= (b.byte(src)? as u64) << self.n;
            self.n += 8;
        }
        Ok(())
    }

    /// `k` bits (0..=32), the first read in bit 0.
    #[inline]
    pub fn get(&mut self, k: u32, b: &mut Bytes, src: &mut dyn Input) -> R<u64> {
        if k == 0 {
            return Ok(0);
        }
        self.need(k, b, src)?;
        let v = self.buf & ((1u64 << k) - 1);
        self.buf >>= k;
        self.n -= k;
        Ok(v)
    }

    /// Whole bytes taken from `b` that hold no unread bit.
    pub fn unread_bytes(&self) -> u64 {
        (self.n / 8) as u64
    }
}

// --- coder 1 ---------------------------------------------------------------------------------

pub struct ByteCoder {
    flags: u32,
    k: u32,
}

impl ByteCoder {
    pub fn new() -> Self {
        ByteCoder { flags: 0, k: 16 }
    }

    fn uint(b: &mut Bytes, src: &mut dyn Input, n: u32) -> R<u64> {
        let mut v = 0u64;
        for i in 0..n {
            v |= (b.byte(src)? as u64) << (8 * i);
        }
        Ok(v)
    }

    pub fn next(&mut self, minlen: u64, b: &mut Bytes, src: &mut dyn Input) -> R<Elem> {
        if self.k == 16 {
            self.flags = Self::uint(b, src, 4)? as u32;
            self.k = 0;
        }
        let pair = (self.flags >> (2 * self.k)) & 3;
        self.k += 1;
        Ok(match pair {
            0 => Elem::Lit(b.byte(src)?),
            1 => {
                let v = Self::uint(b, src, 2)?;
                Elem::Match(minlen + (v >> 12), v & 0xFFF)
            }
            2 => {
                let v = Self::uint(b, src, 3)?;
                Elem::Match(minlen + (v >> 18), v & 0x3FFFF)
            }
            _ => {
                let mut x = b.byte(src)? as u64;
                let mut dist_hi = 0u64;
                if x == 255 {
                    dist_hi = b.byte(src)? as u64;
                    x = b.byte(src)? as u64;
                }
                let l = if x == 254 {
                    (Self::uint(b, src, 3)? << 8) + b.byte(src)? as u64
                } else {
                    x
                };
                let dist = (dist_hi << 24) + Self::uint(b, src, 3)?;
                end_or_match(minlen + l, dist)
            }
        })
    }
}

fn end_or_match(len: u64, dist: u64) -> Elem {
    if len == IMPLEN && dist == IMPDIST {
        Elem::End
    } else {
        Elem::Match(len, dist)
    }
}

// --- coder 2 ---------------------------------------------------------------------------------

pub fn bit_coder_next(minlen: u64, bits: &mut Bits, b: &mut Bytes, src: &mut dyn Input) -> R<Elem> {
    let x = bits.get(9, b, src)?;
    if x < 256 {
        return Ok(Elem::Lit(x as u8));
    }
    let lcode = ((x >> 5) - 8) as usize & 7;
    let dcode = (x & 31) as usize;
    let len = minlen + LBASE2[lcode] + bits.get(LBITS2[lcode], b, src)?;
    let dist = DBASE[dcode] + bits.get(DBITS[dcode], b, src)?;
    Ok(end_or_match(len, dist))
}

// --- coders 3 and 4: the symbol layer ----------------------------------------------------------

/// The four most recent distances, most recent first.
#[derive(Default)]
pub struct Reps([u64; 4]);

/// What a symbol means, given its extra bits (read through `extra`).
pub fn symbol_elem(
    sym: usize,
    minlen: u64,
    reps: &mut Reps,
    mut extra: impl FnMut(u32) -> R<u64>,
) -> R<Elem> {
    if sym < 256 {
        return Ok(Elem::Lit(sym as u8));
    }
    if sym == REPCHAR {
        return Ok(Elem::Match(1, reps.0[0]));
    }
    if sym >= EOB {
        return Err(bad("damaged data (a symbol the encoder never writes)"));
    }
    let s = sym - 256;
    let (dslot, lslot) = (s / 16, s % 16);
    let raw = LBASE[lslot] + extra(LBITS[lslot])?;
    let dist = if dslot < 4 {
        let d = reps.0[dslot];
        reps.0.copy_within(0..dslot, 1);
        reps.0[0] = d;
        d
    } else {
        let d = dslot - 4;
        let v = DBASE[d] + extra(DBITS[d])? + 1;
        reps.0.copy_within(0..3, 1);
        reps.0[0] = v;
        v
    };
    Ok(if raw <= 100 {
        end_or_match(raw + minlen, dist)
    } else if raw <= 104 {
        Elem::Table((raw - 100) as u32, dist)
    } else {
        end_or_match(raw - 4 + minlen, dist)
    })
}

// --- coder 3: semi-adaptive Huffman -------------------------------------------------------------

/// Bits looked up at once; longer codes continue down the tree a bit at a time.
const TB: u32 = 11;
const LEAF: u32 = 1 << 31;

pub struct Huff {
    cnt: Vec<u32>,
    /// Children of internal node i (node id NSYM + i); ids below NSYM are leaves.
    kids: Vec<[u16; 2]>,
    /// Indexed by the next TB bits: LEAF | len << 16 | symbol, or an internal node id reached
    /// after TB bits.
    table: Vec<u32>,
    root: u16,
    /// symbols decoded and rebuilds done, for the rebuild budget
    symbols: u64,
    rebuilds: u64,
}

/// Rebuilds allowed: REBUILD_FREE, plus one per REBUILD_EVERY symbols decoded. The encoder
/// rebuilds once per 1250 or 5000 symbols, so a stream that rebuilds far more often (an EOB
/// flood, each EOB costing a sort of all 842 counters) is damaged.
const REBUILD_FREE: u64 = 16;
const REBUILD_EVERY: u64 = 64;

impl Huff {
    pub fn new() -> Self {
        let mut h = Huff {
            cnt: vec![1; NSYM],
            kids: vec![[0, 0]; NSYM - 1],
            table: vec![0; 1 << TB],
            root: 0,
            symbols: 0,
            rebuilds: 0,
        };
        h.rebuild();
        h.rescale(2);
        h
    }

    fn rescale(&mut self, f: u32) {
        for c in self.cnt.iter_mut() {
            if *c > 1 && *c < f {
                *c -= 1;
            } else {
                *c -= *c / f;
            }
        }
    }

    /// The tree from the current counters (two queues, the specification's tie rules), then
    /// the lookup table.
    fn rebuild(&mut self) {
        let mut leaves: Vec<u16> = (0..NSYM as u16).collect();
        leaves.sort_by_key(|&s| (self.cnt[s as usize], s));
        let mut ncnt: Vec<u64> = Vec::with_capacity(NSYM - 1);
        let (mut li, mut ni) = (0usize, 0usize);
        let inf = u64::MAX;
        let lc = |i: usize| -> u64 { leaves.get(i).map_or(inf, |&s| self.cnt[s as usize] as u64) };
        for k in 0..NSYM - 1 {
            let (a, a2) = (lc(li), lc(li + 1));
            let n = ncnt.get(ni).copied().unwrap_or(inf);
            let n2 = ncnt.get(ni + 1).copied().unwrap_or(inf);
            let pair = if a2 < n {
                li += 2;
                ([leaves[li - 2], leaves[li - 1]], a + a2)
            } else if a > n2 {
                ni += 2;
                ([(NSYM + ni - 2) as u16, (NSYM + ni - 1) as u16], n + n2)
            } else {
                li += 1;
                ni += 1;
                ([leaves[li - 1], (NSYM + ni - 1) as u16], a + n)
            };
            self.kids[k] = pair.0;
            ncnt.push(pair.1);
        }
        self.root = (2 * NSYM - 2) as u16;
        // lookup table: walk the tree to depth TB
        let mut stack: Vec<(u16, u32, u32)> = vec![(self.root, 0, 0)];
        while let Some((node, code, len)) = stack.pop() {
            let id = node as usize;
            if id < NSYM {
                // a leaf within TB bits (the root is never a leaf: there are 842 symbols)
                let v = LEAF | len << 16 | id as u32;
                let step = 1usize << len;
                let mut j = code as usize;
                while j < 1 << TB {
                    self.table[j] = v;
                    j += step;
                }
            } else if len == TB {
                self.table[code as usize] = id as u32;
            } else {
                let [l, r] = self.kids[id - NSYM];
                stack.push((l, code, len + 1));
                stack.push((r, code | 1 << len, len + 1));
            }
        }
    }

    fn symbol(&mut self, bits: &mut Bits, b: &mut Bytes, src: &mut dyn Input) -> R<usize> {
        bits.need(TB, b, src)?;
        let e = self.table[(bits.buf & ((1 << TB) - 1)) as usize];
        if e & LEAF != 0 {
            let len = (e >> 16) & 0xFF;
            bits.buf >>= len;
            bits.n -= len;
            return Ok((e & 0xFFFF) as usize);
        }
        bits.buf >>= TB;
        bits.n -= TB;
        let mut node = e as usize;
        while node >= NSYM {
            let bit = bits.get(1, b, src)? as usize;
            node = self.kids[node - NSYM][bit] as usize;
        }
        Ok(node)
    }

    /// The next symbol other than EOB (EOB rebuilds the tree and is consumed here).
    pub fn next_symbol(&mut self, bits: &mut Bits, b: &mut Bytes, src: &mut dyn Input) -> R<usize> {
        const F: [u32; 8] = [2, 3, 4, 6, 8, 10, 12, 16];
        loop {
            let s = self.symbol(bits, b, src)?;
            if s == EOB {
                let m = bits.get(3, b, src)? as usize;
                self.rebuilds += 1;
                if self.rebuilds > REBUILD_FREE + self.symbols / REBUILD_EVERY {
                    return Err(bad("damaged tor data (too many Huffman rebuilds)"));
                }
                self.rebuild();
                self.rescale(F[m & 7]);
                continue;
            }
            self.symbols += 1;
            self.cnt[s] = self.cnt[s].saturating_add(1);
            return Ok(s);
        }
    }
}

// --- coder 4: semi-adaptive range coder ----------------------------------------------------------

const TOTAL_BITS: u32 = 14;
const TOTAL: u32 = 1 << TOTAL_BITS;

pub struct Ari {
    range: u32,
    code: u32,
    freq: Vec<u32>,
    cum: Vec<u32>,
    live: Vec<u32>,
    left: u32,
    /// symbol of each of the TOTAL values
    look: Vec<u16>,
}

impl Ari {
    pub fn new(b: &mut Bytes, src: &mut dyn Input) -> R<Self> {
        let base = TOTAL / NSYM as u32;
        let extra = (TOTAL - base * NSYM as u32) as usize;
        let live = (0..NSYM).map(|s| base + u32::from(s < extra)).collect();
        let mut a = Ari {
            range: u32::MAX,
            code: 0,
            freq: vec![0; NSYM],
            cum: vec![0; NSYM],
            live,
            left: 0,
            look: vec![0; TOTAL as usize],
        };
        for _ in 0..5 {
            a.code = (a.code << 8) | b.byte(src)? as u32;
        }
        a.rescale();
        Ok(a)
    }

    fn rescale(&mut self) {
        let mut c = 0u32;
        let mut sum = 0u32;
        for s in 0..NSYM {
            let f = self.live[s];
            self.freq[s] = f;
            self.cum[s] = c;
            for v in &mut self.look[c as usize..(c + f) as usize] {
                *v = s as u16;
            }
            c += f;
            let l = &mut self.live[s];
            if *l > 1 && *l < 6 {
                *l -= 1;
            } else {
                *l -= *l / 6;
            }
            sum += *l;
        }
        self.left = TOTAL - sum;
    }

    #[inline]
    fn get(&mut self, bits: u32) -> R<u32> {
        self.range >>= bits;
        if self.range == 0 {
            return Err(bad("damaged data (a range coder error)"));
        }
        let v = self.code / self.range;
        if v >> bits != 0 {
            return Err(bad("damaged data (a range coder error)"));
        }
        Ok(v)
    }

    #[inline]
    fn consume(&mut self, cum: u32, freq: u32, b: &mut Bytes, src: &mut dyn Input) -> R<()> {
        self.code = self.code.wrapping_sub(cum.wrapping_mul(self.range));
        self.range = self.range.wrapping_mul(freq);
        while self.range < 1 << 24 {
            self.range <<= 8;
            self.code = (self.code << 8) | b.byte(src)? as u32;
        }
        Ok(())
    }

    pub fn symbol(&mut self, b: &mut Bytes, src: &mut dyn Input) -> R<usize> {
        let v = self.get(TOTAL_BITS)?;
        let s = self.look[v as usize] as usize;
        self.consume(self.cum[s], self.freq[s], b, src)?;
        self.live[s] += 1;
        self.left -= 1;
        if self.left == 0 {
            self.rescale();
        }
        Ok(s)
    }

    pub fn raw(&mut self, n: u32, b: &mut Bytes, src: &mut dyn Input) -> R<u64> {
        if n == 0 {
            return Ok(0);
        }
        if n <= 24 {
            let v = self.get(n)?;
            self.consume(v, 1, b, src)?;
            return Ok(v as u64);
        }
        let lo = self.get(15)?;
        self.consume(lo, 1, b, src)?;
        let hi = self.get(n - 15)?;
        self.consume(hi, 1, b, src)?;
        Ok(((hi as u64) << 15) | lo as u64)
    }
}

#[cfg(test)]
impl Huff {
    pub fn root_id(&self) -> usize {
        self.root as usize
    }

    pub fn kids_of(&self, node: usize) -> [usize; 2] {
        let [a, b] = self.kids[node - NSYM];
        [a as usize, b as usize]
    }

    /// A tree built from the given counters.
    pub fn with_counts(cnt: &[u32]) -> Self {
        let mut h = Huff::new();
        h.cnt.copy_from_slice(cnt);
        h.rebuild();
        h
    }

    /// The lookup table's entries: LEAF | len << 16 | symbol, or an internal node id.
    pub fn table_entries(&self) -> &[u32] {
        &self.table
    }

    pub fn leaf_flag() -> u32 {
        LEAF
    }
}
