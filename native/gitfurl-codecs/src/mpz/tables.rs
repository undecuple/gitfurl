//! MPEG audio Layer III constants (ISO/IEC 11172-3, 13818-3 and the usual MPEG-2.5
//! extension), with the one band boundary where the mpz method differs from ISO (24 kHz,
//! index 18: 330), and the Huffman tables as (code, length) pairs.

use super::huff_data as h;

/// Layer III bit rates in bit/s by bitrate_index (0: free format, 15: not allowed).
pub(crate) const BITRATE_V1: [u32; 16] = [
    0, 32000, 40000, 48000, 56000, 64000, 80000, 96000, 112000, 128000, 160000, 192000, 224000,
    256000, 320000, 0,
];
pub(crate) const BITRATE_V2: [u32; 16] = [
    0, 8000, 16000, 24000, 32000, 40000, 48000, 56000, 64000, 80000, 96000, 112000, 128000, 144000,
    160000, 0,
];

/// Sample rates in Hz by row (sampling_frequency + 3 for MPEG-2, + 6 for MPEG-2.5).
pub(crate) const SAMPLE_RATE: [u32; 9] =
    [44100, 48000, 32000, 22050, 24000, 16000, 11025, 12000, 8000];

/// Long-block band boundaries by sample-rate row (C.6, D.4.1, E.10).
pub(crate) const SFB: [[u16; 23]; 9] = [
    [
        0, 4, 8, 12, 16, 20, 24, 30, 36, 44, 52, 62, 74, 90, 110, 134, 162, 196, 238, 288, 342,
        418, 576,
    ],
    [
        0, 4, 8, 12, 16, 20, 24, 30, 36, 42, 50, 60, 72, 88, 106, 128, 156, 190, 230, 276, 330,
        384, 576,
    ],
    [
        0, 4, 8, 12, 16, 20, 24, 30, 36, 44, 54, 66, 82, 102, 126, 156, 194, 240, 296, 364, 448,
        550, 576,
    ],
    [
        0, 6, 12, 18, 24, 30, 36, 44, 54, 66, 80, 96, 116, 140, 168, 200, 238, 284, 336, 396, 464,
        522, 576,
    ],
    [
        0, 6, 12, 18, 24, 30, 36, 44, 54, 66, 80, 96, 114, 136, 162, 194, 232, 278, 330, 394, 464,
        540, 576,
    ],
    [
        0, 6, 12, 18, 24, 30, 36, 44, 54, 66, 80, 96, 116, 140, 168, 200, 238, 284, 336, 396, 464,
        522, 576,
    ],
    [
        0, 6, 12, 18, 24, 30, 36, 44, 54, 66, 80, 96, 116, 140, 168, 200, 238, 284, 336, 396, 464,
        522, 576,
    ],
    [
        0, 6, 12, 18, 24, 30, 36, 44, 54, 66, 80, 96, 116, 140, 168, 200, 238, 284, 336, 396, 464,
        522, 576,
    ],
    [
        0, 12, 24, 36, 48, 60, 72, 88, 108, 132, 160, 192, 232, 280, 336, 400, 476, 566, 568, 570,
        572, 574, 576,
    ],
];

/// The fixed band of a line for the spectral contexts (C.4): 44.1 kHz MPEG-1 band starts.
pub(crate) const BAND_START: [u16; 22] = [
    0, 4, 8, 12, 16, 20, 24, 30, 36, 44, 52, 62, 74, 90, 110, 134, 162, 196, 238, 288, 342, 576,
];

/// band(i) for i in 0..576.
pub(crate) fn band_of_line() -> [u8; 576] {
    let mut t = [0u8; 576];
    for b in 0..21 {
        for i in BAND_START[b]..BAND_START[b + 1] {
            t[i as usize] = b as u8;
        }
    }
    t
}

/// MPEG-1 (slen1, slen2) by scalefac_compress.
pub(crate) const SLEN1: [u8; 16] = [0, 0, 0, 0, 3, 1, 1, 1, 2, 2, 2, 3, 3, 3, 4, 4];
pub(crate) const SLEN2: [u8; 16] = [0, 1, 2, 3, 0, 1, 2, 3, 1, 2, 3, 1, 2, 3, 2, 3];

/// ISO 13818-3 nr_of_sfb_block[block index][row][group].
pub(crate) const NR_SFB: [[[u8; 4]; 6]; 3] = [
    [
        [6, 5, 5, 5],
        [6, 5, 7, 3],
        [11, 10, 0, 0],
        [7, 7, 7, 0],
        [6, 6, 6, 3],
        [8, 8, 5, 0],
    ],
    [
        [9, 9, 9, 9],
        [9, 9, 12, 6],
        [18, 18, 0, 0],
        [12, 12, 12, 0],
        [12, 9, 9, 6],
        [15, 12, 9, 0],
    ],
    [
        [6, 9, 9, 9],
        [6, 9, 12, 6],
        [15, 18, 0, 0],
        [6, 15, 12, 0],
        [6, 12, 9, 6],
        [6, 18, 9, 0],
    ],
];

/// MPEG-2/2.5 scale-factor lengths, table row and preflag (B.6.2, E.8.2).
pub(crate) fn lsf_slen(sfc: i32, is_right: bool) -> ([i32; 4], usize, i32) {
    if is_right {
        let isc = sfc >> 1;
        if isc < 180 {
            ([isc / 36, (isc % 36) / 6, isc % 6, 0], 3, 0)
        } else if isc < 244 {
            let t = isc - 180;
            ([t >> 4, (t & 15) >> 2, t & 3, 0], 4, 0)
        } else {
            let t = isc - 244;
            ([t / 3, t % 3, 0, 0], 5, 0)
        }
    } else if sfc < 400 {
        (
            [(sfc >> 4) / 5, (sfc >> 4) % 5, (sfc & 15) >> 2, sfc & 3],
            0,
            0,
        )
    } else if sfc < 500 {
        let t = sfc - 400;
        ([(t >> 2) / 5, (t >> 2) % 5, t & 3, 0], 1, 0)
    } else {
        let t = sfc - 500;
        ([t / 3, t % 3, 0, 0], 2, 1)
    }
}

/// The candidate tables of predict_table (C.6) by idx (0..28); 0 ends a list.
pub(crate) const CAND: [[u8; 3]; 29] = [
    [0, 0, 0],
    [1, 0, 0],
    [2, 3, 0],
    [5, 6, 0],
    [7, 8, 9],
    [7, 8, 9],
    [10, 11, 12],
    [10, 11, 12],
    [13, 15, 0],
    [13, 15, 0],
    [13, 15, 0],
    [13, 15, 0],
    [13, 15, 0],
    [13, 15, 0],
    [13, 15, 0],
    [13, 15, 0],
    [16, 24, 0],
    [17, 24, 0],
    [18, 24, 0],
    [19, 24, 0],
    [20, 25, 0],
    [20, 26, 0],
    [21, 28, 0],
    [22, 29, 0],
    [22, 30, 0],
    [23, 30, 0],
    [23, 31, 0],
    [23, 31, 0],
    [23, 31, 0],
];

/// linbits of big-value table t (0..31).
pub(crate) const LINBITS: [u8; 32] = [
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 6, 8, 10, 13, 4, 5, 6, 7, 8, 9, 11,
    13,
];

/// The codes of big-value table t (None for 0, 4 and 14) and its dimension.
pub(crate) fn big_table(t: usize) -> Option<(&'static [(u32, u8)], usize)> {
    Some(match t {
        1 => (&h::T1[..], 2),
        2 => (&h::T2[..], 3),
        3 => (&h::T3[..], 3),
        5 => (&h::T5[..], 4),
        6 => (&h::T6[..], 4),
        7 => (&h::T7[..], 6),
        8 => (&h::T8[..], 6),
        9 => (&h::T9[..], 6),
        10 => (&h::T10[..], 8),
        11 => (&h::T11[..], 8),
        12 => (&h::T12[..], 8),
        13 => (&h::T13[..], 16),
        15 => (&h::T15[..], 16),
        16..=23 => (&h::T16[..], 16),
        24..=31 => (&h::T24[..], 16),
        _ => return None,
    })
}

/// The count1 table A (0) or B (1).
pub(crate) fn count1_table(s: i32) -> &'static [(u32, u8); 16] {
    if s == 0 {
        &h::C1A
    } else {
        &h::C1B
    }
}

/// bitlen(x): the smallest k >= 0 with x < 2^k (x >= 0).
#[inline]
pub(crate) fn bitlen(x: i32) -> i32 {
    32 - (x.max(0) as u32).leading_zeros() as i32
}
