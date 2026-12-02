//! The coded body (Parts 5 and 6): the item loop of frames and literal bytes, the gap bits,
//! main_data_begin and the reservoir prediction, and the frame queue that writes the
//! rebuilt frames out in file order.

use std::collections::VecDeque;

use super::coder::{bit, cells, rates, tree, Cell, Io, RangeDecoder};
use super::frame::{Frame, FrameModel};
use super::rebuild::{check, head_bytes, main_data, Canvas};
use super::spectral::SpecModel;
use super::{bad, MpzError, R};

/// Slot bytes kept behind the newest slot before older frames are written out: a frame
/// reaches back at most 511 bytes (main_data_begin) plus a gap of under 2 KiB.
const KEEP_BEHIND: usize = 4096;
/// Frames are written out once this many slot bytes are pending.
const FLUSH_AT: usize = 1 << 16;

/// The cells of the item loop, the gaps and main_data_begin (S.2).
pub(crate) struct BodyModel {
    pub f: Cell,
    lit: Vec<Cell>,
    anc_same: Cell,
    anc_len: Vec<Cell>,
    anc_bit: Vec<Cell>,
    mdb_same: Cell,
    mdb_val: Vec<Cell>,
}

impl BodyModel {
    pub(crate) fn new() -> Self {
        BodyModel {
            f: Cell::NEW,
            lit: cells(512),
            anc_same: Cell::NEW,
            anc_len: cells(2048),
            anc_bit: cells(128 * 8 * 2 * 128),
            mdb_same: Cell::NEW,
            mdb_val: cells(512),
        }
    }

    /// The item flag: 0 = a frame follows, 1 = the run ends.
    pub(crate) fn item<I: Io>(&mut self, io: &mut I, v: u32) -> R<u32> {
        bit(io, &mut self.f, &rates().r28, 16, v)
    }

    /// One literal symbol: a byte, or 256 (the literals end).
    pub(crate) fn literal<I: Io>(&mut self, io: &mut I, v: i32) -> R<i32> {
        tree(io, &mut self.lit, 9, -1, 257, &rates().r250, 163, v)
    }

    /// The gap length (5.2): `same` says it equals `avail`; otherwise
    /// 8*m + ((-prev_t) & 7). `want` is the length to write (encoder).
    pub(crate) fn gap_len<I: Io>(
        &mut self,
        io: &mut I,
        avail: i32,
        prev_t: i32,
        want: i32,
        same_in: bool,
    ) -> R<i32> {
        let r = rates();
        let same = bit(io, &mut self.anc_same, &r.r28, 16, same_in as u32)?;
        if same == 1 {
            return Ok(avail);
        }
        let low = prev_t.wrapping_neg() & 7;
        let m = tree(
            io,
            &mut self.anc_len,
            11,
            -1,
            1954,
            &r.r28,
            16,
            (want - low) >> 3,
        )?;
        Ok(8 * m + low)
    }

    /// The L gap bits (5.3), as bytes (the last one's unused low bits 0). `bank` is the
    /// parity of the gap bits coded before in this run; `want` the bits to write (encoder).
    pub(crate) fn gap_bits<I: Io>(
        &mut self,
        io: &mut I,
        l: i32,
        bank: usize,
        want: &[u8],
    ) -> R<Vec<u8>> {
        let r = rates();
        let nbytes = (l as usize).div_ceil(8);
        let mut out = Vec::new();
        out.try_reserve_exact(nbytes)
            .map_err(|_| MpzError::Memory)?;
        let mut h: usize = 0;
        for j in 0..nbytes {
            let nb = (l as usize - 8 * j).min(8);
            let jj = j.min(127);
            let mut value = 0u8;
            let w = want.get(j).copied().unwrap_or(0);
            for s in 0..nb {
                let idx = jj * 2048 + s * 256 + bank * 128 + (h & 127);
                if j >= 1 && self.anc_bit[idx].n == 1 {
                    self.anc_bit[idx] = self.anc_bit[idx - 2048];
                }
                let x = bit(
                    io,
                    &mut self.anc_bit[idx],
                    &r.r20,
                    16,
                    ((w >> (7 - s)) & 1) as u32,
                )?;
                value |= (x as u8) << (7 - s);
                h = (h * 2 + x as usize) & 0xFFFF;
            }
            out.push(value);
        }
        Ok(out)
    }

    /// main_data_begin (6.4 step 3): `pred` unless the flag says it is coded.
    pub(crate) fn mdb<I: Io>(&mut self, io: &mut I, pred: i32, want: i32) -> R<i32> {
        let r = rates();
        let d = bit(io, &mut self.mdb_same, &r.r28, 16, (want != pred) as u32)?;
        if d == 1 {
            return tree(io, &mut self.mdb_val, 9, -1, 512, &r.r28, 16, want);
        }
        if !(0..512).contains(&pred) {
            return Err(bad("damaged mpz data (main_data_begin out of range)"));
        }
        Ok(pred)
    }
}

/// The models of one stream.
pub(crate) struct Models {
    pub body: BodyModel,
    pub frame: FrameModel,
    pub spec: SpecModel,
}

impl Models {
    pub(crate) fn new() -> Self {
        Models {
            body: BodyModel::new(),
            frame: FrameModel::new(),
            spec: SpecModel::new(),
        }
    }

    /// Steps 2 to 7 of F: header, side information, scale factors, spectral values and
    /// the main-data lengths. Returns cur_T.
    pub(crate) fn fields<I: Io>(&mut self, io: &mut I, f: &mut Frame) -> R<i32> {
        self.frame.header(io, f)?;
        self.frame.side_info(io, f)?;
        self.frame.scale_factors(io, f)?;
        self.spec.frame(io, f)?;
        self.frame.lengths(io, f)
    }
}

/// The reservoir state that carries between frames (S.2).
pub(crate) struct Reservoir {
    pub prev_t: i32,
    pub avail: i32,
    pub gap_sum: i64,
    pub first: bool,
}

impl Reservoir {
    pub(crate) fn new() -> Self {
        Reservoir {
            prev_t: -1,
            avail: -1,
            gap_sum: 0,
            first: true,
        }
    }

    /// pred of 6.4 step 3 for gap length `l`.
    pub(crate) fn pred(&self, l: i32) -> i32 {
        if self.avail == -1 || self.first {
            0
        } else {
            (self.avail - l) / 8
        }
    }
}

struct Queued {
    head: Vec<u8>,
    slot: usize,
    z: usize,
}

/// The decoder's output side: the run's canvas, its queued frames and the output buffer.
struct Out {
    canvas: Canvas,
    queue: VecDeque<Queued>,
    run_len: usize,
    data: Vec<u8>,
    remaining: i64,
    /// Bytes given out or queued so far (literals, frame headers and slots), and the size
    /// the header promises: a frame may not start once they are all spoken for.
    planned: u64,
    size: u64,
}

impl Out {
    fn emit_frame(&mut self, q: &Queued) {
        for &b in &q.head {
            if self.remaining == 0 {
                return;
            }
            self.data.push(b);
            self.remaining -= 1;
        }
        for i in q.slot..q.slot + q.z {
            if self.remaining == 0 {
                return;
            }
            self.data.push(self.canvas.byte(i));
            self.remaining -= 1;
        }
    }

    /// Writes out the frames that nothing later can change.
    fn flush_old(&mut self) {
        if self.run_len - self.canvas.base < FLUSH_AT {
            return;
        }
        while let Some(q) = self.queue.front() {
            if q.slot + q.z + KEEP_BEHIND > self.run_len {
                break;
            }
            let q = self.queue.pop_front().expect("checked above");
            self.emit_frame(&q);
        }
        let keep = self.queue.front().map_or(self.run_len, |q| q.slot);
        self.canvas.drop_before(keep);
    }

    /// Writes out every queued frame and starts a new run.
    fn end_run(&mut self) {
        while let Some(q) = self.queue.pop_front() {
            self.emit_frame(&q);
        }
        self.canvas = Canvas::new();
        self.run_len = 0;
    }
}

/// Decodes the body of a modelled stream (`body` starts after the 16-byte header) into
/// exactly `size` bytes.
pub(crate) fn decode_body(body: &[u8], size: usize) -> R<Vec<u8>> {
    let mut io = RangeDecoder::new(body)?;
    let mut m = Models::new();
    let mut res = Reservoir::new();
    let mut data = Vec::new();
    data.try_reserve_exact(size).map_err(|_| MpzError::Memory)?;
    let mut out = Out {
        canvas: Canvas::new(),
        queue: VecDeque::new(),
        run_len: 0,
        data,
        remaining: size as i64,
        planned: 0,
        size: size as u64,
    };
    let mut f = Box::new(Frame::new());
    // Every item but the last gives at least one byte (a frame at least its 4 header bytes,
    // a run end a literal or a frame after it), so a stream with more items than this is
    // damaged; the cap keeps a crafted stream from costing time without giving output.
    let max_items = 2 * size as u64 + 4;
    let mut items = 0u64;
    loop {
        items += 1;
        if items > max_items {
            return Err(bad(
                "damaged mpz data (more items than its header's size allows)",
            ));
        }
        if m.body.item(&mut io, 0)? == 0 {
            *f = Frame::new();
            frame(&mut io, &mut m, &mut res, &mut out, &mut f)?;
            continue;
        }
        // the run ends: its final gap, then its frames
        let l = if res.prev_t < 0 {
            -1
        } else {
            m.body.gap_len(&mut io, res.avail, res.prev_t, 0, false)?
        };
        if l > 0 {
            let bank = (res.gap_sum & 1) as usize;
            let bits = m.body.gap_bits(&mut io, l, bank, &[])?;
            if !out.queue.is_empty() {
                let end = 8 * out.run_len as i64;
                place_gap(&mut out.canvas, end - l as i64, l, &bits)?;
            }
        }
        out.end_run();
        res.gap_sum = 0;
        res.prev_t = -1;
        if out.remaining <= 0 {
            break;
        }
        loop {
            let s = m.body.literal(&mut io, 0)?;
            if s == 256 {
                break;
            }
            if out.remaining == 0 {
                return Err(bad(
                    "damaged mpz data (the stream gives more data than its header says)",
                ));
            }
            out.data.push(s as u8);
            out.remaining -= 1;
            out.planned += 1;
        }
    }
    let tail = &body[io.taken()..];
    if !tail.is_empty() {
        return Err(bad(
            "damaged mpz data (the stream gives more data than its header says)",
        ));
    }
    if out.data.len() != size {
        return Err(bad(
            "damaged mpz data (the stream gives less data than its header says)",
        ));
    }
    Ok(out.data)
}

/// ORs the L gap bits at bit position `pos`.
fn place_gap(c: &mut Canvas, pos: i64, l: i32, bits: &[u8]) -> R<()> {
    let mut left = l as u32;
    let mut p = pos;
    for &b in bits {
        let n = left.min(8);
        c.put(p, n, (b >> (8 - n)) as u32)?;
        p += n as i64;
        left -= n;
    }
    Ok(())
}

/// One frame (F, steps 1 to 11).
fn frame(
    io: &mut RangeDecoder,
    m: &mut Models,
    res: &mut Reservoir,
    out: &mut Out,
    f: &mut Frame,
) -> R<()> {
    // a frame gives at least its 4 header bytes: none may start once the size is spoken for
    if out.planned >= out.size {
        return Err(bad(
            "damaged mpz data (more frames than its header's size allows)",
        ));
    }
    let cur_t = m.fields(io, f)?;
    // step 8: the gap that ends where this frame's main data starts
    let l = if res.prev_t < 0 {
        -1
    } else {
        m.body.gap_len(io, res.avail, res.prev_t, 0, false)?
    };
    res.prev_t = cur_t;
    let gap = if l > 0 {
        let bank = (res.gap_sum & 1) as usize;
        let bits = m.body.gap_bits(io, l, bank, &[])?;
        res.gap_sum += l as i64;
        bits
    } else {
        Vec::new()
    };
    // step 9: main_data_begin
    let pred = res.pred(l);
    f.mdb = m.body.mdb(io, pred, 0)?;
    // step 10
    let z = f.slot_len();
    res.avail = 8 * (f.mdb + z as i32) - cur_t;
    // step 11: rebuild
    check(f)?;
    let e = out.run_len;
    out.canvas.cut(e);
    let d = if f.raw || res.first {
        8 * e as i64
    } else {
        8 * e as i64 - 8 * f.mdb as i64
    };
    if l > 0 {
        place_gap(&mut out.canvas, d - l as i64, l, &gap)?;
    }
    if !f.raw {
        if d + cur_t as i64 > 8 * (e + z) as i64 {
            return Err(bad(
                "damaged mpz data (main data past the end of its frame)",
            ));
        }
        main_data(f, &mut out.canvas, d)?;
    }
    let head = head_bytes(f);
    out.planned += (head.len() + z) as u64;
    out.queue.push_back(Queued { head, slot: e, z });
    out.run_len += z;
    res.first = false;
    out.flush_old();
    Ok(())
}
