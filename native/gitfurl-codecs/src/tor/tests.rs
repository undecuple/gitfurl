//! Hand-built byte-coder streams, the Huffman coder's starting tree, and the committed
//! fixtures (tests/fixtures/tor_grzip: synthetic streams; their SHA-256 checks are in
//! tests/test_farc_tor_grzip.py). Damaged and cut streams must be refused, never panic.

use super::coders::{Huff, NSYM};
use super::*;

const TEXT: &[u8] = include_bytes!("../../../../tests/fixtures/tor_grzip/st4_1000_text.txt");
const TEXT_C1: &[u8] =
    include_bytes!("../../../../tests/fixtures/tor_grzip/st4_1000_text__tor_1.cmp");
const TEXT_C2: &[u8] =
    include_bytes!("../../../../tests/fixtures/tor_grzip/st4_1000_text__tor_1_c2.cmp");
const TEXT_C3: &[u8] =
    include_bytes!("../../../../tests/fixtures/tor_grzip/st4_1000_text__tor_3_8mb.cmp");
const TEXT_C4: &[u8] =
    include_bytes!("../../../../tests/fixtures/tor_grzip/st4_1000_text__tor_5.cmp");
const RUNS_C3: &[u8] =
    include_bytes!("../../../../tests/fixtures/tor_grzip/runs_50k__tor_16mb_c3.cmp");
const TABLE_C4: &[u8] =
    include_bytes!("../../../../tests/fixtures/tor_grzip/table16_mixed_120k__tor_7_64mb_h64mb.cmp");
const TABLE_C3: &[u8] = include_bytes!(
    "../../../../tests/fixtures/tor_grzip/table16_mixed_120k__tor_7_64mb_h64mb_c3.cmp"
);
const EMPTY_C1: &[u8] = include_bytes!("../../../../tests/fixtures/tor_grzip/empty__tor_1.cmp");

const CAP: u64 = 1 << 30;

struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        self.0 ^= self.0 >> 12;
        self.0 ^= self.0 << 25;
        self.0 ^= self.0 >> 27;
        self.0.wrapping_mul(0x2545_F491_4F6C_DD1D)
    }
    fn below(&mut self, n: u64) -> u64 {
        self.next() % n
    }
}

/// Byte-coder elements, for hand-built streams.
enum E {
    Lit(u8),
    Short(u64, u64),
    Medium(u64, u64),
    Long(u64, u64),
    End,
}

fn byte_stream(minlen: u8, bufsize: u32, elems: &[E]) -> Vec<u8> {
    let mut out = vec![1, minlen];
    out.extend_from_slice(&bufsize.to_le_bytes());
    let m = minlen as u64;
    for group in elems.chunks(16) {
        let mut flags = 0u32;
        let mut body = Vec::new();
        for (k, e) in group.iter().enumerate() {
            let (pair, bytes): (u32, Vec<u8>) = match *e {
                E::Lit(b) => (0, vec![b]),
                E::Short(len, dist) => {
                    (1, (((len - m) << 12 | dist) as u16).to_le_bytes().to_vec())
                }
                E::Medium(len, dist) => (2, (((len - m) << 18) | dist).to_le_bytes()[..3].to_vec()),
                E::Long(len, dist) => {
                    let l = len - m;
                    let mut v = Vec::new();
                    if dist >= 1 << 24 {
                        v.extend([255, (dist >> 24) as u8]);
                    }
                    if l >= 254 {
                        v.push(254);
                        v.extend_from_slice(&(l >> 8).to_le_bytes()[..3]);
                        v.push(l as u8);
                    } else {
                        v.push(l as u8);
                    }
                    v.extend_from_slice(&dist.to_le_bytes()[..3]);
                    (3, v)
                }
                E::End => {
                    let l = IMPLEN - m;
                    let mut v = vec![255, 0x3F, 254];
                    v.extend_from_slice(&(l >> 8).to_le_bytes()[..3]);
                    v.push(l as u8);
                    v.extend([0xFF, 0xFF, 0xFF]);
                    (3, v)
                }
            };
            flags |= pair << (2 * k);
            body.extend(bytes);
        }
        out.extend_from_slice(&flags.to_le_bytes());
        out.extend(body);
    }
    out
}

fn pieces(data: &[u8], chunk: usize, limit: Option<u64>, exact: bool) -> Result<Vec<u8>, String> {
    let mut s = Stream::new(CAP, chunk, limit, exact);
    // hand the input over a few bytes at a time
    struct Drip<'a>(&'a [u8]);
    impl Input for Drip<'_> {
        fn more(&mut self) -> Result<Vec<u8>, TorError> {
            let k = self.0.len().min(3);
            let (a, b) = self.0.split_at(k);
            self.0 = b;
            Ok(a.to_vec())
        }
    }
    let mut src = Drip(data);
    let mut out = Vec::new();
    while let Some(p) = s.next_piece(&mut src).map_err(|e| e.to_string())? {
        assert!(
            !p.is_empty() && p.len() <= chunk,
            "piece of {} bytes",
            p.len()
        );
        out.extend(p);
    }
    Ok(out)
}

#[test]
fn byte_coder_literals_matches_and_overlaps() {
    let elems = [
        E::Lit(b'a'),
        E::Lit(b'b'),
        E::Lit(b'c'),
        E::Short(4, 3),   // abca
        E::Medium(60, 1), // 60 x a
        E::Long(300, 5),  // a long overlapping copy
        E::Long(5, 1 << 3),
        E::End,
    ];
    let data = byte_stream(4, 1 << 20, &elems);
    let mut want = b"abc".to_vec();
    for (len, dist) in [(4usize, 3usize), (60, 1), (300, 5), (5, 8)] {
        for _ in 0..len {
            want.push(want[want.len() - dist]);
        }
    }
    assert_eq!(decode(&data, CAP, None, false).unwrap(), want);
    for chunk in [1, 2, 7, 64, 1 << 20] {
        assert_eq!(pieces(&data, chunk, None, false).unwrap(), want);
    }
    // exact: the right size passes, any other is refused
    let n = want.len() as u64;
    assert_eq!(decode(&data, CAP, Some(n), true).unwrap(), want);
    assert!(decode(&data, CAP, Some(n - 1), true).is_err());
    assert!(decode(&data, CAP, Some(n + 1), true).is_err());
    // a limit cuts the output (inside a match too) and the rest is not decoded
    for cut in [0, 1, 3, 5, 50, n - 1] {
        assert_eq!(
            decode(&data, CAP, Some(cut), false).unwrap(),
            want[..cut as usize]
        );
        assert_eq!(
            pieces(&data, 4, Some(cut), false).unwrap(),
            want[..cut as usize]
        );
    }
}

#[test]
fn many_groups_of_flags() {
    let mut elems: Vec<E> = (0..100u8).map(E::Lit).collect();
    elems.push(E::Short(10, 50));
    elems.push(E::End);
    let data = byte_stream(2, 1 << 15, &elems);
    let mut want: Vec<u8> = (0..100u8).collect();
    want.extend_from_slice(&(50u8..60).collect::<Vec<_>>());
    assert_eq!(decode(&data, CAP, None, false).unwrap(), want);
}

#[test]
fn bad_matches_are_refused() {
    let cases: Vec<Vec<E>> = vec![
        vec![E::Lit(1), E::Short(4, 0), E::End],      // distance 0
        vec![E::Lit(1), E::Short(4, 2), E::End],      // before the output's start
        vec![E::Lit(1), E::Long(4, 1 << 21), E::End], // past the buffer (1 MiB)
        vec![E::Lit(1), E::Long(3 << 20, 1), E::End], // longer than twice the buffer
    ];
    for elems in cases {
        let data = byte_stream(4, 1 << 20, &elems);
        let err = decode(&data, CAP, None, false).unwrap_err().to_string();
        assert!(err.contains("damaged tor data"), "{err}");
    }
}

#[test]
fn headers_and_caps() {
    let ok = byte_stream(4, 1 << 20, &[E::Lit(7), E::End]);
    for coder in [0u8, 5, 255] {
        let mut d = ok.clone();
        d[0] = coder;
        assert!(decode(&d, CAP, None, false).is_err());
    }
    for cut in 0..HEADER_LEN {
        let err = decode(&ok[..cut], CAP, None, false)
            .unwrap_err()
            .to_string();
        assert!(err.contains("header"), "{err}");
    }
    // the window is the header's buffer, or the output wanted when that is smaller
    assert!(decode(&ok, (1 << 20) - 1, None, false).is_err());
    assert_eq!(decode(&ok, 16, Some(1), true).unwrap(), [7]);
    let big = byte_stream(4, u32::MAX, &[E::Lit(7), E::End]);
    assert!(decode(&big, CAP, None, false).is_err());
}

#[test]
fn a_cut_stream_is_refused() {
    let data = byte_stream(4, 1 << 20, &[E::Lit(1), E::Lit(2), E::Short(6, 1), E::End]);
    for cut in HEADER_LEN..data.len() {
        let err = decode(&data[..cut], CAP, None, false)
            .unwrap_err()
            .to_string();
        assert!(
            err.contains("ended") || err.contains("damaged"),
            "{cut}: {err}"
        );
    }
}

#[test]
fn huffman_start_tree_has_the_expected_lengths() {
    // with every counter at 1: 182 codes of 9 bits and 660 of 10
    let h = Huff::new();
    let mut lens = vec![0u32; NSYM];
    let mut stack = vec![(h_root(&h), 0u32)];
    while let Some((node, d)) = stack.pop() {
        if node < NSYM {
            lens[node] = d;
        } else {
            let [l, r] = h_kids(&h, node);
            stack.push((l, d + 1));
            stack.push((r, d + 1));
        }
    }
    assert_eq!(lens.iter().filter(|&&l| l == 9).count(), 182);
    assert_eq!(lens.iter().filter(|&&l| l == 10).count(), 660);
}

fn h_root(h: &Huff) -> usize {
    h.root_id()
}

fn h_kids(h: &Huff, node: usize) -> [usize; 2] {
    h.kids_of(node)
}

#[test]
fn fixtures_of_every_coder() {
    for (data, coder) in [(TEXT_C1, 1), (TEXT_C2, 2), (TEXT_C3, 3), (TEXT_C4, 4)] {
        assert_eq!(parse_header(data).unwrap().coder, coder);
        assert_eq!(decode(data, CAP, None, false).unwrap(), TEXT);
        assert_eq!(
            decode(data, CAP, Some(TEXT.len() as u64), true).unwrap(),
            TEXT
        );
        assert_eq!(pieces(data, 100, None, false).unwrap(), TEXT);
        // the whole stream is used, up to its end code
        let mut s = Stream::new(CAP, 1 << 20, None, false);
        let mut src = SliceInput::new(data);
        while s.next_piece(&mut src).unwrap().is_some() {}
        assert_eq!(s.taken(), data.len() as u64);
    }
    assert_eq!(decode(EMPTY_C1, CAP, None, false).unwrap(), b"");
    assert_eq!(decode(RUNS_C3, CAP, None, false).unwrap().len(), 50_000);
}

#[test]
fn tables_give_the_same_bytes_whatever_the_pieces() {
    for data in [TABLE_C4, TABLE_C3] {
        let whole = decode(data, CAP, None, false).unwrap();
        assert_eq!(whole.len(), 140_000);
        for chunk in [1, 3, 1000, 65536] {
            assert_eq!(pieces(data, chunk, None, false).unwrap(), whole);
        }
        for cut in [1u64, 2, 3, 1001, 77_777, 139_999] {
            assert_eq!(
                pieces(data, 1000, Some(cut), false).unwrap(),
                whole[..cut as usize]
            );
        }
    }
}

#[test]
fn damaged_fixtures_never_panic() {
    let mut rng = Rng(0x5EED_70A0);
    let sources = [TEXT_C1, TEXT_C2, TEXT_C3, TEXT_C4];
    for i in 0..2000 {
        let src = sources[i % sources.len()];
        let mut d = src.to_vec();
        match rng.below(3) {
            0 => {
                for _ in 0..1 + rng.below(4) {
                    let at = rng.below(d.len() as u64) as usize;
                    d[at] ^= 1 << rng.below(8);
                }
            }
            1 => {
                let at = rng.below(d.len() as u64) as usize;
                d[at] = rng.next() as u8;
            }
            _ => d.truncate(rng.below(d.len() as u64) as usize),
        }
        // the output is never more than asked for
        if let Ok(out) = decode(&d, 1 << 22, Some(TEXT.len() as u64), true) {
            assert_eq!(out.len(), TEXT.len());
        }
        let _ = decode(&d, 1 << 22, Some(1 << 16), false).map(|o| assert!(o.len() <= 1 << 16));
    }
}

/// Runs `f` on its own thread and fails the test if it takes over 5 s (a hang is caught here;
/// the thread is left behind and ends with the test process).
fn within_5s<T: Send + 'static>(f: impl FnOnce() -> T + Send + 'static) -> T {
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let _ = tx.send(f());
    });
    rx.recv_timeout(std::time::Duration::from_secs(5))
        .expect("the decoder did not finish within 5 s")
}

/// Bits in stream order (each char '0' or '1'), packed first bit in bit 0.
fn pack_bits(bits: &str) -> Vec<u8> {
    let mut out = vec![0u8; bits.len().div_ceil(8)];
    for (i, c) in bits.bytes().enumerate() {
        if c == b'1' {
            out[i / 8] |= 1 << (i % 8);
        }
    }
    out
}

#[test]
fn hostile_coder3_stream_of_only_eobs_is_refused() {
    // EOB is 010101100 in the starting tree; m = 000 keeps every counter at 1, so the tree and
    // the code stay the same: a million EOBs, each a full rebuild if allowed
    let body = pack_bits(&"010101100000".repeat(1 << 20));
    let mut data = vec![3, 4];
    data.extend_from_slice(&(8u32 << 20).to_le_bytes());
    data.extend(body);
    let err = within_5s(move || decode(&data, CAP, Some(1000), false))
        .unwrap_err()
        .to_string();
    assert!(err.contains("rebuilds"), "{err}");
}

#[test]
fn hostile_skewed_counters_still_give_a_complete_code() {
    // Fibonacci counters give the deepest tree 842 counters can; the code must stay complete
    // (Kraft sum exactly 1: neither oversubscribed nor with gaps) and every lookup-table
    // entry must be a leaf or an internal node
    let mut cnt = vec![u32::MAX / 2; NSYM];
    let (mut a, mut b) = (1u32, 1u32);
    for c in cnt.iter_mut().take(46) {
        *c = a;
        (a, b) = (b, a.saturating_add(b));
    }
    for cnt in [
        cnt,
        vec![1; NSYM],
        (0..NSYM as u32).map(|i| 1 + i * i).collect(),
    ] {
        let h = Huff::with_counts(&cnt);
        let mut kraft = 0u128;
        let mut stack = vec![(h_root(&h), 0u32)];
        while let Some((node, d)) = stack.pop() {
            assert!(d < 100);
            if node < NSYM {
                kraft += 1u128 << (100 - d);
            } else {
                let [l, r] = h_kids(&h, node);
                stack.push((l, d + 1));
                stack.push((r, d + 1));
            }
        }
        assert_eq!(kraft, 1u128 << 100);
        for &e in h.table_entries() {
            assert!(e & Huff::leaf_flag() != 0 || (e as usize) >= NSYM, "{e:#x}");
        }
    }
    // random bits through coder 3 end in an error or output, within the time
    let mut rng = Rng(77);
    for _ in 0..200 {
        let mut data = vec![3, 4];
        data.extend_from_slice(&(1u32 << 20).to_le_bytes());
        data.extend((0..4000).map(|_| rng.next() as u8));
        let r = within_5s(move || decode(&data, CAP, Some(1 << 16), false));
        if let Ok(out) = r {
            assert!(out.len() <= 1 << 16);
        }
    }
}
