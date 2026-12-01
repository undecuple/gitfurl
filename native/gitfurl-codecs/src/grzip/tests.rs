//! The inverse transforms against forward ones written here from their definitions, hand-built
//! blocks, and the committed fixtures (tests/fixtures/tor_grzip; their SHA-256 checks are in
//! tests/test_farc_tor_grzip.py). Damaged and cut blocks must be refused, never panic.

use super::transforms::{inverse_bwt, inverse_st4, unfilter, unlzp};
use super::*;

const TEXT: &[u8] = include_bytes!("../../../../tests/fixtures/tor_grzip/st4_1000_text.txt");
const TEXT_GRZ: &[u8] =
    include_bytes!("../../../../tests/fixtures/tor_grzip/st4_1000_text__grzip_8mb_m1_l32_h15.cmp");
const RUNS_M1: &[u8] =
    include_bytes!("../../../../tests/fixtures/tor_grzip/runs_50k__grzip_m1.cmp");
const RUNS_M1S: &[u8] =
    include_bytes!("../../../../tests/fixtures/tor_grzip/runs_50k__grzip_m1_s.cmp");
const RUNS_M4: &[u8] =
    include_bytes!("../../../../tests/fixtures/tor_grzip/runs_50k__grzip_m4.cmp");
const REP_64K: &[u8] =
    include_bytes!("../../../../tests/fixtures/tor_grzip/rep_100k__grzip_64kb_m1.cmp");
const REC_D: &[u8] =
    include_bytes!("../../../../tests/fixtures/tor_grzip/rec_u16walk__grzip_m1_d.cmp");
const ZEROS: &[u8] = include_bytes!("../../../../tests/fixtures/tor_grzip/zeros_4k__grzip_m1.cmp");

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
    fn bytes(&mut self, n: usize, alphabet: u64) -> Vec<u8> {
        (0..n).map(|_| self.below(alphabet) as u8).collect()
    }
}

fn samples() -> Vec<Vec<u8>> {
    let mut rng = Rng(99);
    let mut v = vec![
        b"a".to_vec(),
        b"banana".to_vec(),
        b"abababababab".to_vec(),
        vec![7; 40],
        TEXT[..300].to_vec(),
    ];
    for n in [2, 3, 5, 17, 64, 200, 1000] {
        v.push(rng.bytes(n, 3));
        v.push(rng.bytes(n, 256));
    }
    v
}

fn fwd_bwt_fast(s: &[u8]) -> (Vec<u8>, u32) {
    let n = s.len();
    let mut rows: Vec<usize> = (0..n).collect();
    rows.sort_by(|&a, &b| {
        let ra = s[a..].iter().chain(&s[..a]);
        let rb = s[b..].iter().chain(&s[..b]);
        ra.cmp(rb)
    });
    let l = rows.iter().map(|&i| s[(i + n - 1) % n]).collect();
    let p = rows.iter().position(|&i| i == 0).unwrap();
    (l, p as u32)
}

fn fwd_bwt_strong(s: &[u8]) -> (Vec<u8>, u32) {
    let n = s.len();
    // suffixes of s + sentinel (smaller than every byte); the sentinel's own row is dropped
    let mut rows: Vec<usize> = (0..=n).collect();
    rows.sort_by(|&a, &b| s[a..].cmp(&s[b..]));
    let mut l = Vec::new();
    let mut p = 0;
    for (r, &i) in rows.iter().enumerate() {
        if i == 0 {
            p = r;
        } else {
            l.push(s[i - 1]);
        }
    }
    (l, p as u32 | 0x4000_0000)
}

fn fwd_st4(s: &[u8]) -> (Vec<u8>, u32) {
    let n = s.len();
    let ctx = |i: usize| -> [u8; 4] { [1, 2, 3, 4].map(|k| s[(i + 4 * n - k) % n]) };
    let mut rows: Vec<usize> = (0..n).collect();
    rows.sort_by_key(|&i| (ctx(i), i));
    let l = rows.iter().map(|&i| s[i]).collect();
    let p = rows.iter().position(|&i| i == n - 1).unwrap();
    (l, p as u32)
}

#[test]
fn inverse_transforms_undo_the_forward_ones() {
    for s in samples() {
        let (l, p) = fwd_bwt_fast(&s);
        assert_eq!(inverse_bwt(&l, p).unwrap(), s, "fast {s:?}");
        let (l, p) = fwd_bwt_strong(&s);
        assert_eq!(inverse_bwt(&l, p).unwrap(), s, "strong {s:?}");
        let (l, p) = fwd_st4(&s);
        assert_eq!(inverse_st4(&l, p).unwrap(), s, "st4 {s:?}");
    }
}

#[test]
fn bad_transform_indexes_are_refused() {
    let l = b"annb$aa".to_vec();
    let n = l.len() as u32;
    assert!(inverse_bwt(&l, n).is_err());
    assert!(inverse_bwt(&l, 0x4000_0000 | (n + 1)).is_err());
    assert!(inverse_bwt(&l, 0x4000_0000).is_err()); // the walk lands on the sentinel's row
    assert!(inverse_st4(&l, n).is_err());
    assert!(inverse_bwt(&[], 0).is_err());
    assert!(inverse_st4(&[], 0).is_err());
    // any index within range gives some output, never a panic
    let mut rng = Rng(5);
    for _ in 0..300 {
        let n = 1 + rng.below(50) as usize;
        let l = rng.bytes(n, 4);
        let p = rng.below(l.len() as u64 + 1) as u32;
        let _ = inverse_bwt(&l, p);
        let _ = inverse_bwt(&l, p | 0x4000_0000);
        let _ = inverse_st4(&l, p);
    }
}

fn hash(out: &[u8], mask: u32) -> usize {
    let t = out.len();
    let ctx = u32::from_be_bytes([out[t - 4], out[t - 3], out[t - 2], out[t - 1]]);
    (((ctx >> 15) ^ ctx ^ (ctx >> 3)) & mask) as usize
}

/// LZP as the decoder reads it (one table update per step).
fn fwd_lzp(s: &[u8], ml: usize, hb: u32) -> Vec<u8> {
    let mask = (1u32 << hb) - 1;
    let mut table = vec![0usize; 1 << hb];
    let mut out = s[..s.len().min(4)].to_vec();
    let mut i = out.len();
    while i < s.len() {
        let h = hash(&s[..i], mask);
        let rf = table[h];
        table[h] = i;
        if rf != 0 {
            let len = (0..s.len() - i)
                .take_while(|&k| s[rf + k] == s[i + k])
                .count();
            if len >= ml {
                out.push(0xF2);
                let mut total = len - ml + 1;
                while total >= 255 {
                    out.push(0xF3);
                    total -= 255;
                }
                out.push(total as u8 ^ 0x0C);
                i += len;
                continue;
            }
            if s[i] == 0xF2 {
                out.extend([0xF2, 0x0C]);
                i += 1;
                continue;
            }
        }
        out.push(s[i]);
        i += 1;
    }
    out
}

#[test]
fn lzp_round_trips() {
    let mut rng = Rng(11);
    let mut inputs = samples();
    inputs.push(vec![0; 4096]);
    inputs.push([0xF2u8, 0xF2, 1, 2].repeat(300));
    inputs.push(rng.bytes(5000, 2));
    for s in inputs {
        for (ml, hb) in [(32, 15), (4, 10), (1, 0), (300, 12)] {
            let u = fwd_lzp(&s, ml, hb);
            assert_eq!(
                unlzp(&u, ml as u32, hb, s.len()).unwrap(),
                s,
                "ml {ml} hb {hb}"
            );
            // a size that does not match is refused
            assert!(unlzp(&u, ml as u32, hb, s.len() + 1).is_err());
            if !s.is_empty() {
                assert!(unlzp(&u, ml as u32, hb, s.len() - 1).is_err());
            }
        }
    }
    assert!(unlzp(&[0; 10], 32, MAX_HASH_BITS + 1, 10).is_err());
}

fn fwd_filter(out: &[u8], r: i32) -> Vec<u8> {
    let size = out.len();
    let mut buf = Vec::new();
    match r {
        1 | 2 => {
            let stride = if r == 1 { 2 } else { 4 };
            for lane in 0..stride {
                buf.extend(out.iter().skip(lane).step_by(stride));
            }
        }
        3 => {
            let n = size / 2;
            let (mut hi, mut lo) = (vec![], vec![]);
            let mut prev = 0u16;
            for k in 0..n {
                let x = u16::from_le_bytes([out[2 * k], out[2 * k + 1]]);
                let d = x.wrapping_sub(prev);
                prev = x;
                let v = if d & 0x8000 != 0 {
                    (!d) << 1 | 1
                } else {
                    d << 1
                };
                hi.push((v >> 8) as u8);
                lo.push(v as u8);
            }
            buf.extend(hi);
            buf.extend(lo);
            buf.extend(&out[2 * n..]);
        }
        _ => {
            let n = size / 4;
            let mut lanes = [vec![], vec![], vec![], vec![]];
            let mut prev = 0u32;
            for k in 0..n {
                let x = u32::from_le_bytes(out[4 * k..4 * k + 4].try_into().unwrap());
                let d = x.wrapping_sub(prev);
                prev = x;
                let v = if d & 0x8000_0000 != 0 {
                    (!d) << 1 | 1
                } else {
                    d << 1
                };
                lanes[0].push((v >> 24) as u8);
                lanes[1].push(v as u8);
                lanes[2].push((v >> 8) as u8);
                lanes[3].push((v >> 16) as u8);
            }
            for l in lanes {
                buf.extend(l);
            }
            buf.extend(&out[4 * n..]);
        }
    }
    buf
}

#[test]
fn filters_round_trip() {
    let mut rng = Rng(3);
    for size in [0, 1, 2, 3, 4, 5, 7, 1025, 4099] {
        let s = rng.bytes(size, 256);
        for r in 1..=4 {
            assert_eq!(
                unfilter(&fwd_filter(&s, r), r).unwrap(),
                s,
                "r {r} size {size}"
            );
        }
    }
    assert!(unfilter(b"abc", 5).is_err());
}

fn header(orig: usize, mode: i32, f8: i32, f12: i32, plen: usize) -> Vec<u8> {
    let mut h = Vec::new();
    for v in [orig as i32, mode, f8, f12, plen as i32, 0, 0] {
        h.extend_from_slice(&v.to_le_bytes());
    }
    h
}

fn stored(data: &[u8]) -> Vec<u8> {
    let mut b = header(data.len(), -1, 0, 0, data.len());
    b.extend_from_slice(data);
    b
}

#[test]
fn stored_lzp_and_split_blocks() {
    assert_eq!(decode(&stored(b"hello"), usize::MAX).unwrap(), b"hello");
    assert_eq!(
        decode(
            &[stored(b"ab"), stored(b""), stored(b"cd")].concat(),
            usize::MAX
        )
        .unwrap(),
        b"abcd"
    );
    assert_eq!(decode(b"", usize::MAX).unwrap(), b"");
    // stored after LZP
    let s = [b"xyzw".as_slice(), &[0u8; 3000]].concat();
    let u = fwd_lzp(&s, 32, 15);
    let mut b = header(s.len(), -1, 32 << 16 | 15 << 8, 0, u.len());
    b.extend(&u);
    assert_eq!(decode(&b, usize::MAX).unwrap(), s);
    // split and filtered: sub-blocks of the filtered bytes
    let mut rng = Rng(8);
    let s = rng.bytes(3001, 256);
    for r in 1..=4 {
        let f = fwd_filter(&s, r);
        let o = s.len();
        let sizes = if r % 2 == 1 {
            vec![o / 2, o - o / 2]
        } else {
            vec![o / 4, o / 4, o / 4, o - 3 * (o / 4)]
        };
        let mut pay = Vec::new();
        let mut at = 0;
        for n in sizes {
            pay.extend(stored(&f[at..at + n]));
            at += n;
        }
        let mut b = header(o, -2, r, 0x1234, pay.len());
        b.extend(&pay);
        assert_eq!(decode(&b, usize::MAX).unwrap(), s, "r {r}");
        // a split block inside a split block is refused
        let mut outer = header(o, -2, r, 0, b.len() + 28);
        outer.extend(&b);
        outer.extend(stored(&[]));
        assert!(decode(&outer, usize::MAX).is_err());
    }
}

#[test]
fn bad_headers_are_refused() {
    let good = stored(b"abc");
    assert!(decode(&good[..27], usize::MAX).is_err());
    assert!(decode(&good[..30], usize::MAX).is_err());
    for at in [20, 24] {
        let mut b = good.clone();
        b[at] = 1;
        assert!(decode(&b, usize::MAX).is_err());
    }
    for (orig, mode, plen) in [
        (-1, -1, 3),
        (3, -3, 3),
        (3, -1, -1),
        (MAX_BLOCK as i32 + 1, -1, 3),
    ] {
        let mut b = Vec::new();
        for v in [orig, mode, 0, 0, plen, 0, 0] {
            b.extend_from_slice(&v.to_le_bytes());
        }
        b.extend(b"abc");
        assert!(decode(&b, usize::MAX).is_err(), "{orig} {mode} {plen}");
    }
    // a stored block whose payload is not its size
    let mut b = header(4, -1, 0, 0, 3);
    b.extend(b"abc");
    assert!(decode(&b, usize::MAX).is_err());
    // decode_block takes exactly one block
    assert!(decode_block(&[stored(b"a"), stored(b"b")].concat()).is_err());
}

#[test]
fn fixtures_decode() {
    assert_eq!(decode(TEXT_GRZ, usize::MAX).unwrap(), TEXT);
    assert_eq!(decode_block(TEXT_GRZ).unwrap(), TEXT);
    let runs = decode(RUNS_M1, usize::MAX).unwrap();
    assert_eq!(runs.len(), 50_000);
    assert_eq!(decode(RUNS_M1S, usize::MAX).unwrap(), runs);
    assert_eq!(decode(RUNS_M4, usize::MAX).unwrap(), runs);
    assert_eq!(decode(REP_64K, usize::MAX).unwrap().len(), 100_000);
    assert_eq!(decode(REC_D, usize::MAX).unwrap().len(), 60_000);
    assert_eq!(decode(ZEROS, usize::MAX).unwrap(), vec![0; 4096]);
}

#[test]
fn damaged_fixtures_never_panic() {
    let mut rng = Rng(0x6A21_9000);
    let sources = [TEXT_GRZ, RUNS_M1, RUNS_M4, REP_64K, ZEROS];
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
        if let Ok(out) = decode(&d, usize::MAX) {
            assert!(out.len() <= 2 * MAX_BLOCK);
        }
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

/// A stored-after-LZP block of `orig` bytes: LZP data `u`, minimum length `ml`, `hb` bits.
fn lzp_block(orig: usize, ml: i32, hb: i32, u: &[u8]) -> Vec<u8> {
    let mut b = header(orig, -1, ml << 16 | hb << 8, 0, u.len());
    b.extend_from_slice(u);
    b
}

#[test]
fn hostile_lzp_minimum_length_zero_is_refused() {
    // four zeros, a literal zero (its context now has a position), a match of total 1 (no
    // bytes with ml 0, yet the position is stored), then a match of total 2 from there
    let u = [0, 0, 0, 0, 0, 0xF2, 0x0D, 0xF2, 0x0E];
    let b = lzp_block(6, 0, 15, &u);
    assert!(within_5s(move || decode(&b, usize::MAX)).is_err());
    assert!(within_5s(move || unlzp(&u, 0, 15, 6)).is_err());
}

#[test]
fn hostile_tiny_lzp_blocks_with_big_hash_tables_are_cheap() {
    // 3000 blocks of 5 bytes, each naming 2^24 hash entries (a 64 MiB table if allocated
    // whole): each block's table follows its size, so this ends well within the time
    let one = lzp_block(5, 32, 24, b"abcde");
    let data = one.repeat(3000);
    let out = within_5s(move || decode(&data, usize::MAX)).unwrap();
    assert_eq!(out, b"abcde".repeat(3000));
    // with a limit, no block is decoded after it: the junk after three blocks is not read
    let mut data = one.repeat(3);
    data.extend_from_slice(&[0xEE; 40]);
    assert_eq!(decode(&data, 10).unwrap(), b"abcdeabcde");
    assert_eq!(decode(&data, 7).unwrap(), b"abcdeab");
    assert!(decode(&data, usize::MAX).is_err());
}

#[test]
fn hostile_trailing_data_after_the_last_block() {
    let mut data = stored(b"abc");
    data.extend_from_slice(b"junk!");
    assert!(within_5s({
        let d = data.clone();
        move || decode(&d, usize::MAX)
    })
    .is_err());
    assert!(decode(&data, 4).is_err());
    // the output wanted ends with the block: the bytes after it are never read
    assert_eq!(decode(&data, 3).unwrap(), b"abc");
    // one block is exactly its header and payload
    assert!(decode_block(&data).is_err());
    let mut two = stored(b"abc");
    two.extend(stored(b"d"));
    assert!(decode_block(&two).is_err());
}
