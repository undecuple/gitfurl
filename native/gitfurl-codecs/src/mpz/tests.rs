//! The range coder, the bit models, the Huffman writer and the container against values
//! from the specification and the ISO tables; round trips of synthetic Layer III frames
//! through the test encoder (testkit.rs); and damaged or cut streams, which must be refused,
//! never panic.

use super::coder::*;
use super::huff_data as h;
use super::rebuild::{crc16, Canvas};
use super::spectral::predict_for_test;
use super::tables::{big_table, count1_table, CAND, LINBITS, SFB};
use super::testkit::{build, encode, header, random_frame, stored, Kind, Rng};
use super::*;

fn crc32(data: &[u8]) -> u32 {
    crate::crc::crc32_poly(data, 0xEDB8_8320, 0)
}

// --- rate tables, cells, SSE -------------------------------------------------------------------

#[test]
fn rate_tables_match_the_specification() {
    // (A, N, T[N-1], CRC-32 of the N entries as little-endian u16), from the spec's table
    let cases = [
        (999, 5000, 34, 0x98d52074u32),
        (700, 4096, 49, 0x7add8aef),
        (512, 3200, 68, 0xe24f4106),
        (450, 2750, 77, 0xd27d56b0),
        (400, 2400, 86, 0xa071e526),
        (350, 2050, 99, 0x2df07a15),
        (250, 1400, 139, 0x8277bbb3),
        (200, 1050, 174, 0xa8595bcd),
        (175, 950, 199, 0xfe348d26),
        (150, 800, 232, 0xdd453d39),
        (120, 600, 291, 0xc9375f01),
        (100, 460, 349, 0xb397d940),
        (64, 300, 545, 0x78e89df2),
        (45, 200, 775, 0xf67475d6),
        (40, 200, 872, 0xcbb2611c),
        (28, 128, 1245, 0x21300566),
        (20, 100, 1741, 0xd044a781),
    ];
    for (a, n, last, crc) in cases {
        let t = rate_table(a, n);
        assert_eq!(t.len(), n);
        assert_eq!(t[n - 1], last, "R{a}");
        let bytes: Vec<u8> = t.iter().flat_map(|v| v.to_le_bytes()).collect();
        assert_eq!(crc32(&bytes), crc, "R{a}");
    }
    assert_eq!(
        &rate_table(28, 128)[..6],
        &[127, 32768, 16912, 11650, 8886, 7281]
    );
    let r = rates();
    assert_eq!(r.r28, rate_table(28, 128));
    assert_eq!(r.r999.len(), 5000);
}

#[test]
fn cell_update_by_hand() {
    // p = 0x4000, n = 1, R28, bias 16: n becomes 2, r = 16912, q = 7928, d = 8
    let t = &rates().r28;
    let mut c = Cell::NEW;
    update(&mut c, 0, t, 16);
    assert_eq!(c, Cell { p: 24832, n: 2 });
    let mut c = Cell::NEW;
    update(&mut c, 1, t, 16);
    assert_eq!(c, Cell { p: 7936, n: 2 });
    // the count stops at T[0]; p stays within 1..=32767
    let mut c = Cell::NEW;
    for _ in 0..1000 {
        update(&mut c, 1, t, 0);
    }
    assert_eq!(c.n, 127);
    assert!(c.p >= 1);
    let mut c = Cell::NEW;
    for _ in 0..1000 {
        update(&mut c, 0, t, 0);
    }
    assert!(c.p <= 32767);
}

#[test]
fn sse_start_values_match_the_specification() {
    fn v<const P: usize>(s: &Sse<P>) -> Vec<u16> {
        // read the values through a probe: a stage's interpolation at f = 0 gives v[j]
        let mut out = Vec::new();
        for j in 0..P {
            out.push(sse_value(s, j));
        }
        out
    }
    assert_eq!(
        v(&Sse::<6>::new()),
        [0x2000, 0x3999, 0x5333, 0x6CCC, 0x8666, 0xA000]
    );
    assert_eq!(
        v(&Sse::<7>::new()),
        [0x2000, 0x3555, 0x4AAA, 0x6000, 0x7555, 0x8AAA, 0xA000]
    );
    assert_eq!(
        v(&Sse::<8>::new()),
        [0x2000, 0x3249, 0x4492, 0x56DB, 0x6924, 0x7B6D, 0x8DB6, 0xA000]
    );
    assert_eq!(
        v(&Sse::<9>::new()),
        [0x2000, 0x3000, 0x4000, 0x5000, 0x6000, 0x7000, 0x8000, 0x9000, 0xA000]
    );
    assert_eq!(
        v(&Sse::<10>::new()),
        [0x2000, 0x2E38, 0x3C71, 0x4AAA, 0x58E3, 0x671C, 0x7555, 0x838E, 0x91C7, 0xA000]
    );
}

// --- the range coder ------------------------------------------------------------------------------

#[test]
fn range_coder_round_trip() {
    let mut rng = Rng(7);
    let items: Vec<(u32, u32)> = (0..20000)
        .map(|_| {
            let p = 1 + rng.below(32767) as u32;
            // bits that mostly follow p, sometimes not
            let bit = (rng.below(32768) as u32 >= p) as u32;
            (p, bit)
        })
        .collect();
    let mut enc = RangeEncoder::new();
    for &(p, b) in &items {
        enc.code(p, b).unwrap();
    }
    let data = enc.finish();
    assert_eq!(data[0], 0, "the first byte is always 0");
    let mut dec = RangeDecoder::new(&data).unwrap();
    for &(p, b) in &items {
        assert_eq!(dec.code(p, 0).unwrap(), b);
    }
    assert_eq!(
        dec.taken(),
        data.len(),
        "the decoder reads exactly the bytes written"
    );
    // one byte less: the decoder needs a byte past the end
    let mut dec = RangeDecoder::new(&data[..data.len() - 1]).unwrap();
    let mut failed = false;
    for &(p, _) in &items {
        if dec.code(p, 0).is_err() {
            failed = true;
            break;
        }
    }
    assert!(failed);
    assert!(RangeDecoder::new(&data[..4]).is_err());
}

#[test]
fn range_coder_uses_both_bound_forms() {
    // after enough decisions the range drops below 2^28 as well as staying above it
    let mut enc = RangeEncoder::new();
    let mut seen_low = false;
    let mut rng = Rng(3);
    for _ in 0..5000 {
        let p = 1 + rng.below(32767) as u32;
        enc.code(p, rng.below(2) as u32).unwrap();
        seen_low |= range_of(&enc) < 1 << 28;
    }
    assert!(seen_low);
}

#[test]
fn bounded_tree_skips_forced_bits() {
    // values 0..=288 in 9 bits: for v >= 256 the low bits above 288 are forced, never coded
    for v in [0, 1, 255, 256, 288] {
        let mut enc = RangeEncoder::new();
        let mut cs = cells(512);
        let mut coded = 0;
        let got = tree_with(9, -1, 289, v, |n, x| {
            coded += 1;
            bit(&mut enc, &mut cs[n], &rates().r250, 32, x)
        })
        .unwrap();
        assert_eq!(got, v);
        if v == 288 {
            // 1 0010 0000: after "1001" every further 1 would exceed 288
            assert!(coded < 9, "{coded}");
        }
        let data = enc.finish();
        let mut dec = RangeDecoder::new(&data).unwrap();
        let mut cs = cells(512);
        let back = tree(&mut dec, &mut cs, 9, -1, 289, &rates().r250, 32, 0).unwrap();
        assert_eq!(back, v);
    }
    // a lower bound forces leading 1 bits: lo = 8, hi = 512 gives 9..=511
    let got = tree_with(9, 8, 512, 9, |_, x| Ok(x)).unwrap();
    assert_eq!(got, 9);
    let mut n = 0;
    let got = tree_with(14, 511, 8207, 8206, |_, x| {
        n += 1;
        Ok(x)
    })
    .unwrap();
    assert_eq!(got, 8206);
}

#[test]
fn run_state_bit_counts_repeats() {
    let mut enc = RangeEncoder::new();
    let mut r = RunBit::new();
    let bits = [0, 0, 0, 1, 1, 0, 1, 1, 1, 1, 0];
    for &b in &bits {
        r.code(&mut enc, &rates().r28, 16, b).unwrap();
    }
    let data = enc.finish();
    let mut dec = RangeDecoder::new(&data).unwrap();
    let mut r = RunBit::new();
    for &b in &bits {
        assert_eq!(r.code(&mut dec, &rates().r28, 16, 0).unwrap(), b);
    }
}

#[test]
fn refined_bits_round_trip() {
    let mut rng = Rng(11);
    let bits: Vec<u32> = (0..4000)
        .map(|i| ((rng.below(10) < 8) as u32) ^ (i as u32 & 1))
        .collect();
    let r = rates();
    let mut enc = RangeEncoder::new();
    let (mut c, mut s, mut h4) = (Cell::NEW, Sse::<9>::new(), Sse4h::new());
    for &b in &bits {
        refined(&mut enc, &mut c, &r.r100, 0x1555, &mut s, &r.r400, b).unwrap();
        refined4h(&mut enc, &mut c, &r.r20, 0x1364, &mut h4, &r.r120, b).unwrap();
    }
    let data = enc.finish();
    let mut dec = RangeDecoder::new(&data).unwrap();
    let (mut c, mut s, mut h4) = (Cell::NEW, Sse::<9>::new(), Sse4h::new());
    for &b in &bits {
        assert_eq!(
            refined(&mut dec, &mut c, &r.r100, 0x1555, &mut s, &r.r400, 0).unwrap(),
            b
        );
        assert_eq!(
            refined4h(&mut dec, &mut c, &r.r20, 0x1364, &mut h4, &r.r120, 0).unwrap(),
            b
        );
    }
}

// --- Huffman tables and the writer ----------------------------------------------------------

#[test]
fn huffman_tables_are_complete_prefix_codes() {
    let mut all: Vec<(&str, &[(u32, u8)])> = vec![
        ("1", &h::T1),
        ("2", &h::T2),
        ("3", &h::T3),
        ("5", &h::T5),
        ("6", &h::T6),
        ("7", &h::T7),
        ("8", &h::T8),
        ("9", &h::T9),
        ("10", &h::T10),
        ("11", &h::T11),
        ("12", &h::T12),
        ("13", &h::T13),
        ("15", &h::T15),
        ("16", &h::T16),
        ("24", &h::T24),
    ];
    all.push(("A", count1_table(0)));
    all.push(("B", count1_table(1)));
    for (name, t) in all {
        let kraft: f64 = t.iter().map(|&(_, l)| 0.5f64.powi(l as i32)).sum();
        assert!((kraft - 1.0).abs() < 1e-12, "table {name}: {kraft}");
        for (i, &(c, l)) in t.iter().enumerate() {
            assert!(c < 1 << l);
            for &(c2, l2) in &t[i + 1..] {
                let (short, long) = if l <= l2 {
                    ((c, l), (c2, l2))
                } else {
                    ((c2, l2), (c, l))
                };
                assert_ne!(
                    long.0 >> (long.1 - short.1),
                    short.0,
                    "table {name}: a prefix"
                );
            }
        }
    }
    // ISO 11172-3 Annex B, table 1 and count1 table A by hand
    assert_eq!(h::T1, [(1, 1), (1, 3), (1, 2), (0, 3)]);
    assert_eq!(count1_table(0)[0], (1, 1));
    assert_eq!(count1_table(0)[15], (1, 6));
    assert_eq!(count1_table(1)[0], (15, 4));
    assert_eq!(big_table(4), None);
    assert_eq!(big_table(14), None);
    assert_eq!(big_table(23).unwrap().1, 16);
    assert_eq!(LINBITS[23], 13);
    assert_eq!(LINBITS[31], 13);
}

#[test]
fn crc16_is_the_mpeg_audio_crc() {
    // CRC-16 with polynomial 0x8005, start 0xFFFF, MSB first, no final xor ("CRC-16/CMS")
    assert_eq!(crc16(b"123456789"), 0xAEE7);
    assert_eq!(crc16(b""), 0xFFFF);
}

#[test]
fn canvas_or_and_clears() {
    let mut c = Canvas::new();
    c.put(3, 5, 0b10111).unwrap();
    assert_eq!(c.byte(0), 0b0001_0111);
    c.put(6, 4, 0b1111).unwrap();
    assert_eq!((c.byte(0), c.byte(1)), (0b0001_0111, 0b1100_0000));
    c.clear(4, 4);
    assert_eq!(c.byte(0), 0b0001_0000);
    c.cut(1);
    assert_eq!(c.byte(1), 0);
    c.put(40, 1, 1).unwrap();
    c.drop_before(2);
    assert!(
        c.put(15, 1, 1).is_err(),
        "a write before the kept bytes is refused"
    );
    assert_eq!(c.byte(5), 0x80);
}

#[test]
fn band_rows_and_candidates() {
    assert_eq!(
        SFB[4][18], 330,
        "the 24 kHz row as the format has it (ISO: 332)"
    );
    for row in SFB {
        assert!(row.windows(2).all(|w| w[0] <= w[1]));
        assert_eq!(row[22], 576);
    }
    for list in CAND {
        for t in list {
            assert!(t == 0 || big_table(t as usize).is_some());
        }
    }
    // the prediction picks the cheaper table for small values
    let mut x = [0i32; 576];
    x[0] = 1;
    assert_eq!(predict_for_test(&x, 0, 4), 1);
    x[1] = -2;
    assert!([2, 3].contains(&predict_for_test(&x, 0, 4)));
    assert_eq!(predict_for_test(&x, 4, 4), 0, "an empty region");
}

// --- the container ---------------------------------------------------------------------------------

#[test]
fn container_forms_and_refusals() {
    let s = stored(b"hello");
    let h = parse_header(&s, s.len()).unwrap();
    assert_eq!((h.form, h.size), (Form::Stored, 5));
    assert_eq!(decode(&s, 5).unwrap(), b"hello");
    assert_eq!(decode(&stored(b""), 0).unwrap(), b"");
    let m = header(1234, 3, 0);
    let h = parse_header(&m, 99).unwrap();
    assert_eq!((h.form, h.size), (Form::Modelled, 1234));
    let refuse = |data: &[u8], size: u64, part: &str| {
        let e = decode(data, size).unwrap_err().to_string();
        assert!(e.contains(part), "{e}");
    };
    refuse(b"", 0, "fewer than 4 bytes");
    refuse(&[5, 4, 5], 0, "fewer than 4 bytes");
    refuse(&[0, 0, 0, 0], 0, "unknown magic");
    refuse(&[5, 4, 5, 2, 0, 0], 0, "unknown magic");
    refuse(&header(10, 0, 0)[..15], 10, "inside its header");
    refuse(&header(10, 0, 1), 10, "options");
    refuse(&header(10, 0, 0x8000_0000), 10, "options");
    refuse(&s, 4, "does not match");
    refuse(&header(10, 0, 0), 10, "ended too early");
    let big = stored(&[]);
    assert!(decode(&big, 0).is_ok());
}

// --- round trips -------------------------------------------------------------------------------------

fn round_trip(input: &[u8]) -> Vec<u8> {
    let (stream, _) = encode(input);
    let out = decode(&stream, input.len() as u64).unwrap_or_else(|e| panic!("{e}"));
    assert_eq!(out.len(), input.len());
    if out != input {
        let at = out.iter().zip(input).position(|(a, b)| a != b);
        panic!("output differs at {at:?}");
    }
    stream
}

#[test]
fn literal_only_streams() {
    for data in [&b""[..], b"x", b"no frame in here, just text", &[0u8; 300]] {
        round_trip(data);
    }
    let mut rng = Rng(5);
    let junk: Vec<u8> = (0..5000).map(|_| rng.below(255) as u8).collect();
    round_trip(&junk);
}

fn kinds() -> Vec<Kind> {
    let mut out = Vec::new();
    for version in 0..3 {
        for mode in 0..4 {
            for crc in [false, true] {
                out.push(Kind { version, mode, crc });
            }
        }
    }
    out
}

#[test]
fn synthetic_frames_round_trip() {
    let mut rng = Rng(0x5EED);
    let mut frames_total = 0;
    for (i, kind) in kinds().into_iter().enumerate() {
        let n = 3 + rng.below(6) as usize;
        let frames: Vec<_> = (0..n)
            .map(|_| random_frame(&mut rng, kind, i % 2 == 0))
            .collect();
        frames_total += n;
        let input = build(&mut rng, &[(frames, Vec::new())]);
        let (stream, count) = encode(&input);
        assert_eq!(count as usize, n);
        assert_eq!(
            decode(&stream, input.len() as u64).unwrap(),
            input,
            "kind {i}"
        );
    }
    assert!(frames_total > 100);
}

#[test]
fn runs_with_junk_tags_and_raw_frames() {
    let mut rng = Rng(42);
    for seed in 0..12u64 {
        let mut runs = Vec::new();
        for r in 0..3 {
            let kind = Kind {
                version: ((seed + r) % 3) as u8,
                mode: ((seed * 3 + r) % 4) as i32,
                crc: (seed + r) % 2 == 0,
            };
            let frames: Vec<_> = (0..2 + rng.below(5))
                .map(|_| random_frame(&mut rng, kind, true))
                .collect();
            // junk with no sync word, a tag-like block, or a header that is not Layer III
            let junk: Vec<u8> = match r {
                0 => b"TAG some text".to_vec(),
                1 => vec![0xFF, 0xFB, 0x00, 0x00, 1, 2, 3], // free format: not a frame
                _ => Vec::new(),
            };
            runs.push((frames, junk));
        }
        let mut input = b"ID3 start".to_vec();
        input.extend(build(&mut rng, &runs));
        round_trip(&input);
    }
}

#[test]
fn garbage_main_data_and_a_cut_last_frame() {
    let mut rng = Rng(99);
    for seed in 0..10 {
        let kind = Kind {
            version: seed % 3,
            mode: (seed % 4) as i32,
            crc: false,
        };
        let frames: Vec<_> = (0..4).map(|_| random_frame(&mut rng, kind, true)).collect();
        let mut input = build(&mut rng, &[(frames, Vec::new())]);
        // scramble some bytes past the first header (main data becomes garbage, frames may
        // become raw or literal bytes)
        for _ in 0..6 {
            let i = 40 + rng.below(input.len() as u64 - 40) as usize;
            input[i] = rng.below(256) as u8;
        }
        round_trip(&input);
        // cut inside the last frame
        let cut = input.len() - 1 - rng.below(20) as usize;
        round_trip(&input[..cut]);
    }
}

#[test]
fn the_encoder_rejects_items_e2_rejects() {
    // a frame whose side information gives table_select 4 goes through as literal bytes
    let mut rng = Rng(1);
    let kind = Kind {
        version: 0,
        mode: 3,
        crc: false,
    };
    let mut f = random_frame(&mut rng, kind, true);
    f.g[0][0].ws = 0;
    f.g[0][0].table_select = [4, 0, 0];
    f.g[0][0].big_values = 0;
    f.g[0][0].p23 = 0;
    let input = build(&mut rng, &[(vec![f], Vec::new())]);
    let (stream, count) = encode(&input);
    assert_eq!(count, 0);
    assert_eq!(decode(&stream, input.len() as u64).unwrap(), input);
}

// --- damage ---------------------------------------------------------------------------------------------

fn sample_stream() -> (Vec<u8>, Vec<u8>) {
    let mut rng = Rng(77);
    let kind = Kind {
        version: 0,
        mode: 1,
        crc: true,
    };
    let frames: Vec<_> = (0..6).map(|_| random_frame(&mut rng, kind, true)).collect();
    let input = build(&mut rng, &[(frames, b"tail".to_vec())]);
    let (stream, _) = encode(&input);
    (input, stream)
}

#[test]
fn cut_streams_are_refused() {
    let (input, stream) = sample_stream();
    let n = input.len() as u64;
    for cut in [1usize, 2, 5, 17, 100, stream.len() - 16] {
        let short = &stream[..stream.len() - cut];
        let r = decode(short, n);
        // a stream cut by a byte or two is not always noticed by the coder (the file's
        // CRC catches it then); it must never give the full file back
        if let Ok(out) = r {
            assert_ne!(out, input, "cut {cut}");
        }
    }
    assert!(decode(&stream[..stream.len() - 100], n).is_err());
    assert!(decode(&stream[..16], n).is_err());
}

#[test]
fn size_mismatches_and_trailing_data_are_refused() {
    let (input, mut stream) = sample_stream();
    let n = input.len() as u64;
    assert!(decode(&stream, n + 1).is_err(), "the caller's size differs");
    // a header one byte larger: more data is asked for than the body gives
    let mut big = stream.clone();
    big[4..8].copy_from_slice(&(n as u32 + 1).to_le_bytes());
    assert!(decode(&big, n + 1).is_err());
    // one byte smaller: the last frame byte is dropped (6.3)
    let mut small = stream.clone();
    small[4..8].copy_from_slice(&(n as u32 - 1).to_le_bytes());
    if let Ok(out) = decode(&small, n - 1) {
        assert_eq!(out, input[..input.len() - 1]);
    }
    // bytes after the coded body
    stream.extend_from_slice(b"xyz");
    assert!(decode(&stream, n).is_err());
}

#[test]
fn damaged_streams_never_panic() {
    let (input, stream) = sample_stream();
    let n = input.len() as u64;
    let mut rng = Rng(2024);
    let mut refused = 0;
    for i in 0..400 {
        let mut s = stream.clone();
        let flips = 1 + i % 4;
        for _ in 0..flips {
            let at = 16 + rng.below((s.len() - 16) as u64) as usize;
            s[at] ^= 1 << rng.below(8);
        }
        match decode(&s, n) {
            Ok(out) => assert_eq!(out.len() as u64, n),
            Err(_) => refused += 1,
        }
    }
    assert!(refused > 100, "{refused}");
    // random bodies behind a valid header
    for i in 0..200 {
        let mut s = header(5000, 1, 0);
        s.extend((0..(50 + i * 7)).map(|_| rng.below(256) as u8));
        let _ = decode(&s, 5000);
    }
}

// --- work bounded by the output size -----------------------------------------------------------

#[test]
fn empty_runs_past_the_size_are_refused() {
    // run ends with no literal and no frame between them cost a fraction of a bit each, so
    // the loop would run long on a short stream; the item cap stops it
    let mut io = RangeEncoder::new();
    let mut md = super::stream::Models::new();
    for _ in 0..200_000 {
        md.body.item(&mut io, 1).unwrap();
        md.body.literal(&mut io, 256).unwrap();
    }
    let body = io.finish();
    let mut stream = header(10, 0, 0);
    stream.extend_from_slice(&body);
    let err = decode(&stream, 10).unwrap_err().to_string();
    assert!(
        err.contains("more items than its header's size allows"),
        "{err}"
    );
}

#[test]
fn frames_past_the_size_are_refused() {
    let (input, stream) = sample_stream();
    assert!(input.len() > 64);
    let mut small = stream.clone();
    small[4..8].copy_from_slice(&5u32.to_le_bytes());
    let err = decode(&small, 5).unwrap_err().to_string();
    assert!(
        err.contains("more frames than its header's size allows"),
        "{err}"
    );
}
