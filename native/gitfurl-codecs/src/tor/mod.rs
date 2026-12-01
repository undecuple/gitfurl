//! The tor stage: a Tornado stream decoder, written from a behaviour-only specification
//! (clean room; no Tornado or FreeArc code was read). A stream is a 6-byte header (coder,
//! minimum match length, buffer size) and a coder body that ends with an end-of-stream code;
//! the body gives literals, matches and, for coders 3 and 4, delta-encoded data tables.
//!
//! The decoder pulls compressed bytes from an `Input` and hands out the output a piece at a
//! time, so neither side is held whole. It keeps the last `min(buffer, output)` bytes as its
//! window (refused when that is over the caller's cap) plus at most a few pieces.
//!
//! Nothing here panics on bad data: every distance, length and table is checked before it is
//! used, input that ends early is refused once a few missing bytes were read as zero, and
//! large buffers are reserved fallibly (`TorError::Memory`).
#![forbid(unsafe_code)]

pub mod coders;
#[cfg(test)]
mod tests;

use std::borrow::Cow;
use std::collections::VecDeque;
use std::fmt;

use coders::{bit_coder_next, symbol_elem, Ari, Bits, ByteCoder, Elem, Huff, Reps};

pub const HEADER_LEN: usize = 6;
pub const IMPLEN: u64 = 0x3FFF_FFFF;
pub const IMPDIST: u64 = 0x3FFF_FFFF;
/// Missing bytes read as zero past the end of the input before the stream is refused (the
/// coders read ahead a few bytes).
pub const PAST_END: u32 = 16;
/// Window bytes beyond one chunk that a fill may add (the last element decoded, and one more
/// when a partly decoded table element is held back).
const WIN_EXTRA: usize = 64;
/// SliceInput hands its data out in pieces of this size.
const SLICE_PIECE: usize = 1 << 20;

/// Finished window bytes kept before trim() drops them: half the window, at least 1 MiB.
fn slack(window: u64) -> usize {
    ((window / 2) as usize).max(1 << 20)
}

#[derive(Debug)]
pub enum TorError {
    Data(Cow<'static, str>),
    /// The input failed (the caller holds the reason).
    External,
    Memory,
}

impl fmt::Display for TorError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            TorError::Data(s) => f.write_str(s),
            TorError::External => f.write_str("the data could not be read"),
            TorError::Memory => f.write_str("not enough memory for the tor stage"),
        }
    }
}

impl std::error::Error for TorError {}

#[inline]
pub(crate) fn bad(s: &'static str) -> TorError {
    TorError::Data(Cow::Borrowed(s))
}

/// Where the compressed bytes come from, a piece at a time.
pub trait Input {
    /// More bytes; an empty vector at the end of the input.
    fn more(&mut self) -> Result<Vec<u8>, TorError>;
}

/// A byte slice as the input, handed out a piece of at most SLICE_PIECE bytes at a time (so
/// it is never copied whole).
pub struct SliceInput<'a>(pub &'a [u8]);

impl<'a> SliceInput<'a> {
    pub fn new(data: &'a [u8]) -> Self {
        SliceInput(data)
    }
}

impl Input for SliceInput<'_> {
    fn more(&mut self) -> Result<Vec<u8>, TorError> {
        let (piece, rest) = self.0.split_at(self.0.len().min(SLICE_PIECE));
        self.0 = rest;
        let mut v = Vec::new();
        v.try_reserve_exact(piece.len())
            .map_err(|_| TorError::Memory)?;
        v.extend_from_slice(piece);
        Ok(v)
    }
}

/// Buffered input bytes; past the end they read as zero, a few times at most.
#[derive(Default)]
pub struct Bytes {
    buf: Vec<u8>,
    pos: usize,
    ended: bool,
    past: u32,
    /// bytes taken before `buf`
    before: u64,
}

impl Bytes {
    #[inline]
    pub fn byte(&mut self, src: &mut dyn Input) -> Result<u8, TorError> {
        if let Some(&b) = self.buf.get(self.pos) {
            self.pos += 1;
            return Ok(b);
        }
        self.refill(src)
    }

    #[cold]
    fn refill(&mut self, src: &mut dyn Input) -> Result<u8, TorError> {
        if !self.ended {
            let more = src.more()?;
            if let Some(&first) = more.first() {
                self.before += self.buf.len() as u64;
                self.buf = more;
                self.pos = 1;
                return Ok(first);
            }
            self.ended = true;
        }
        self.past += 1;
        if self.past > PAST_END {
            return Err(bad("the data ended before the end of the tor stream"));
        }
        Ok(0)
    }

    /// Input bytes taken so far (zeros read past the end not counted).
    pub fn taken(&self) -> u64 {
        self.before + self.pos as u64
    }
}

enum Coder {
    Byte(ByteCoder),
    Bit(Bits),
    Huff(Bits, Box<Huff>, Reps),
    Ari(Box<Ari>, Reps),
}

/// A delta-encoded table: output [start, end), elements of `ty` bytes.
struct Table {
    start: u64,
    end: u64,
    ty: u32,
    prev: u32,
    first: bool,
}

/// The stream's header fields.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Header {
    pub coder: u8,
    pub minlen: u8,
    pub bufsize: u32,
}

pub fn parse_header(h: &[u8]) -> Result<Header, TorError> {
    let h: &[u8; HEADER_LEN] = h
        .get(..HEADER_LEN)
        .and_then(|s| s.try_into().ok())
        .ok_or_else(|| bad("the tor data ended inside its header"))?;
    let coder = h[0];
    if !(1..=4).contains(&coder) {
        return Err(bad("a tor stream of a kind gitfurl does not decode"));
    }
    Ok(Header {
        coder,
        minlen: h[1],
        bufsize: u32::from_le_bytes([h[2], h[3], h[4], h[5]]),
    })
}

/// A Tornado stream being decoded.
pub struct Stream {
    window_cap: u64,
    chunk: usize,
    limit: Option<u64>,
    exact: bool,
    bytes: Bytes,
    state: Option<(Header, Coder)>,
    /// raw decoded bytes; win[0] is output position `base`
    win: Vec<u8>,
    base: u64,
    /// output finished (tables applied) up to here
    fin: u64,
    /// the window the stream needs: min(buffer, limit)
    window: u64,
    /// output handed out
    given: u64,
    pending: Vec<u8>,
    /// a match still being copied: (length left, distance)
    copy: Option<(u64, u64)>,
    tables: VecDeque<Table>,
    ended: bool,
    /// decoding stopped at the limit, before the end code
    cut: bool,
    done: bool,
}

impl Stream {
    /// `window_cap`: the largest window accepted; `limit`: the most output wanted. With
    /// `exact`, the stream must give exactly `limit` bytes and end there (its end code is
    /// read and checked); without it, decoding stops after `limit` bytes.
    pub fn new(window_cap: u64, chunk: usize, limit: Option<u64>, exact: bool) -> Self {
        Stream {
            window_cap,
            chunk: chunk.clamp(1, 1 << 26),
            limit,
            exact: exact && limit.is_some(),
            bytes: Bytes::default(),
            state: None,
            win: Vec::new(),
            base: 0,
            fin: 0,
            window: 0,
            given: 0,
            pending: Vec::new(),
            copy: None,
            tables: VecDeque::new(),
            ended: false,
            cut: false,
            done: false,
        }
    }

    pub fn header(&self) -> Option<Header> {
        self.state.as_ref().map(|s| s.0)
    }

    /// Compressed bytes taken so far (the end code's last byte included).
    pub fn taken(&self) -> u64 {
        let unread = match &self.state {
            Some((_, Coder::Bit(b))) | Some((_, Coder::Huff(b, _, _))) => b.unread_bytes(),
            _ => 0,
        };
        self.bytes.taken().saturating_sub(unread)
    }

    fn total(&self) -> u64 {
        self.base + self.win.len() as u64
    }

    fn start(&mut self, src: &mut dyn Input) -> Result<(), TorError> {
        let mut h = [0u8; HEADER_LEN];
        for v in h.iter_mut() {
            *v = self.bytes.byte(src)?;
            if self.bytes.ended {
                return Err(bad("the tor data ended inside its header"));
            }
        }
        let h = parse_header(&h)?;
        let mut window = h.bufsize as u64;
        if let Some(l) = self.limit {
            window = window.min(l);
        }
        if window > self.window_cap {
            return Err(bad("a tor buffer larger than gitfurl allows"));
        }
        self.window = window;
        // The window buffer is reserved once, at the most it can hold (see reserve), and never
        // grows: the window, the slack trim() leaves, and one chunk being decoded plus one
        // element; never more than the output limit.
        let mut cap = window
            .saturating_add(slack(window) as u64)
            .saturating_add(self.chunk as u64 + WIN_EXTRA as u64);
        if let Some(l) = self.limit {
            cap = cap.min(l);
        }
        let cap = usize::try_from(cap).map_err(|_| TorError::Memory)?;
        self.win
            .try_reserve_exact(cap)
            .map_err(|_| TorError::Memory)?;
        let coder = match h.coder {
            1 => Coder::Byte(ByteCoder::new()),
            2 => Coder::Bit(Bits::default()),
            3 => Coder::Huff(Bits::default(), Box::new(Huff::new()), Reps::default()),
            _ => Coder::Ari(Box::new(Ari::new(&mut self.bytes, src)?), Reps::default()),
        };
        self.state = Some((h, coder));
        Ok(())
    }

    fn element(&mut self, src: &mut dyn Input) -> Result<Elem, TorError> {
        let Some((h, coder)) = self.state.as_mut() else {
            return Err(bad("the tor stream was not started"));
        };
        let minlen = h.minlen as u64;
        let b = &mut self.bytes;
        match coder {
            Coder::Byte(c) => c.next(minlen, b, src),
            Coder::Bit(bits) => bit_coder_next(minlen, bits, b, src),
            Coder::Huff(bits, huff, reps) => {
                let sym = huff.next_symbol(bits, b, src)?;
                symbol_elem(sym, minlen, reps, |n| bits.get(n, b, src))
            }
            Coder::Ari(ari, reps) => {
                let sym = ari.symbol(b, src)?;
                symbol_elem(sym, minlen, reps, |n| ari.raw(n, b, src))
            }
        }
    }

    /// Room for `n` more window bytes within the buffer reserved in start(); the buffer is
    /// never grown, so its size stays what the plan counts.
    fn reserve(&mut self, n: usize) -> Result<(), TorError> {
        if self.win.capacity() - self.win.len() < n {
            return Err(bad("the tor window outgrew its buffer (an internal limit)"));
        }
        Ok(())
    }

    /// Copy up to `room` bytes of the pending match.
    fn copy_some(&mut self, room: u64) -> Result<(), TorError> {
        let Some((left, dist)) = self.copy else {
            return Ok(());
        };
        let n = left.min(room);
        let d = dist as usize;
        let mut k = n as usize;
        self.reserve(k)?;
        let from = self
            .win
            .len()
            .checked_sub(d)
            .ok_or_else(|| bad("damaged tor data (a distance before the window)"))?;
        while k > 0 {
            // the bytes from `from` repeat with period d, so whole periods can be copied
            let avail = self.win.len() - from;
            let m = if avail >= d { (avail / d) * d } else { avail };
            let m = m.min(k);
            self.win.extend_from_within(from..from + m);
            k -= m;
        }
        self.copy = if n == left {
            None
        } else {
            Some((left - n, dist))
        };
        Ok(())
    }

    /// Decode until about one chunk of output is ready or the stream ends.
    fn fill(&mut self, src: &mut dyn Input) -> Result<(), TorError> {
        if self.state.is_none() {
            self.start(src)?;
        }
        let bufsize = self.header().map_or(0, |h| h.bufsize as u64);
        let target = self.chunk as u64;
        // A partly decoded table element is held back; when that is all there is, decode at
        // least one more element so that each call makes progress.
        let mut must = self.total() - self.fin >= target;
        while !self.ended && (self.total() - self.fin < target || must) {
            must = false;
            let room_out = target.saturating_sub(self.total() - self.fin).max(4);
            let lim_room = self.limit.map_or(u64::MAX, |l| l - self.total());
            if lim_room == 0 && !self.exact {
                self.ended = true;
                self.cut = true;
                self.copy = None;
                break;
            }
            if self.copy.is_some() {
                self.copy_some(room_out.min(lim_room))?;
            } else {
                match self.element(src)? {
                    Elem::Lit(v) => {
                        if lim_room == 0 {
                            return Err(bad("a tor stream gives more data than expected"));
                        }
                        self.reserve(1)?;
                        self.win.push(v);
                    }
                    Elem::Match(len, dist) => {
                        let total = self.total();
                        if dist == 0 || dist > total || dist > bufsize {
                            return Err(bad("damaged tor data (a bad match distance)"));
                        }
                        if len > 2 * bufsize {
                            return Err(bad("damaged tor data (a bad match length)"));
                        }
                        if len > lim_room && self.exact {
                            return Err(bad("a tor stream gives more data than expected"));
                        }
                        self.copy = Some((len, dist));
                        self.copy_some(room_out.min(lim_room))?;
                    }
                    Elem::Table(ty, items) => {
                        let total = self.total();
                        let size = (ty as u64).saturating_mul(items);
                        if ty == 0 || size > 2 * bufsize {
                            return Err(bad("damaged tor data (a bad data table)"));
                        }
                        if self.tables.back().is_some_and(|t| t.end > total) {
                            return Err(bad("damaged tor data (overlapping data tables)"));
                        }
                        if size > 0 {
                            self.tables.push_back(Table {
                                start: total,
                                end: total + size,
                                ty,
                                prev: 0,
                                first: true,
                            });
                        }
                    }
                    Elem::End => {
                        if self.exact && Some(self.total()) != self.limit {
                            return Err(bad("a tor stream gives less data than expected"));
                        }
                        self.ended = true;
                    }
                }
            }
            if self.limit == Some(self.total()) && !self.exact {
                // the output wanted is complete: the rest of the stream is not decoded
                self.ended = true;
                self.cut = true;
                self.copy = None;
            }
        }
        self.finish_some()?;
        self.trim();
        Ok(())
    }

    /// Move finished output (tables applied) to `pending`.
    fn finish_some(&mut self) -> Result<(), TorError> {
        let total = self.total();
        let mut upto = total;
        if let Some(t) = self
            .tables
            .iter()
            .find(|t| t.start < total && t.end > total)
        {
            if self.ended && !self.cut {
                return Err(bad("damaged tor data (a data table past the end)"));
            }
            if !self.ended {
                // hold back a partly decoded element
                upto = t.start + (total - t.start) / t.ty as u64 * t.ty as u64;
            }
        }
        if upto <= self.fin {
            return Ok(());
        }
        let n = (upto - self.fin) as usize;
        self.pending.try_reserve(n).map_err(|_| TorError::Memory)?;
        let mut at = self.fin;
        while at < upto {
            let table = self.tables.front_mut().filter(|t| t.start < upto);
            let off = |p: u64| (p - self.base) as usize;
            match table {
                None => {
                    self.pending
                        .extend_from_slice(&self.win[off(at)..off(upto)]);
                    at = upto;
                }
                Some(t) if at < t.start => {
                    self.pending
                        .extend_from_slice(&self.win[off(at)..off(t.start)]);
                    at = t.start;
                }
                Some(t) => {
                    let end = t.end.min(upto);
                    let ty = t.ty as usize;
                    let mask = if ty >= 4 {
                        u32::MAX
                    } else {
                        (1u32 << (8 * ty)) - 1
                    };
                    while at < end {
                        // a whole element, or (only where the output was cut at the limit)
                        // the low bytes of the last one: carries only move upwards
                        let k = (end - at).min(ty as u64) as usize;
                        let o = off(at);
                        let mut v = 0u32;
                        for (i, &b) in self.win[o..o + k].iter().enumerate() {
                            v |= (b as u32) << (8 * i);
                        }
                        let e = if t.first {
                            v
                        } else {
                            t.prev.wrapping_add(v) & mask
                        };
                        t.first = false;
                        t.prev = e;
                        self.pending.extend_from_slice(&e.to_le_bytes()[..k]);
                        at += k as u64;
                    }
                    if at >= t.end {
                        self.tables.pop_front();
                    }
                }
            }
        }
        self.fin = upto;
        Ok(())
    }

    /// Drop window bytes that are finished and further back than the window.
    fn trim(&mut self) {
        let keep_from = self.fin.min(self.total().saturating_sub(self.window));
        let drop = (keep_from - self.base) as usize;
        if drop > slack(self.window) {
            self.win.drain(..drop);
            self.base += drop as u64;
        }
    }

    /// The next piece of output (1 byte or more), or None at the end of the stream.
    pub fn next_piece(&mut self, src: &mut dyn Input) -> Result<Option<Vec<u8>>, TorError> {
        if self.done {
            return Ok(None);
        }
        let r = self.next_inner(src);
        if r.is_err() {
            self.done = true;
        }
        r
    }

    fn next_inner(&mut self, src: &mut dyn Input) -> Result<Option<Vec<u8>>, TorError> {
        while self.pending.is_empty() {
            if self.ended {
                self.done = true;
                return Ok(None);
            }
            self.fill(src)?;
        }
        let piece = if self.pending.len() > self.chunk {
            let rest = self.pending.split_off(self.chunk);
            std::mem::replace(&mut self.pending, rest)
        } else {
            std::mem::take(&mut self.pending)
        };
        self.given += piece.len() as u64;
        Ok(Some(piece))
    }
}

/// The whole output of a stream held in memory.
pub fn decode(
    data: &[u8],
    window_cap: u64,
    limit: Option<u64>,
    exact: bool,
) -> Result<Vec<u8>, TorError> {
    let mut s = Stream::new(window_cap, 1 << 22, limit, exact);
    let mut src = SliceInput::new(data);
    let mut out = Vec::new();
    while let Some(p) = s.next_piece(&mut src)? {
        out.try_reserve(p.len()).map_err(|_| TorError::Memory)?;
        out.extend_from_slice(&p);
    }
    Ok(out)
}
