//! CRC-32 in its reflected form (as zlib computes it: initial value and final xor 0xFFFFFFFF)
//! with any reflected polynomial, eight bytes at a time. `crc32_poly(data, poly, crc)` works
//! like zlib.crc32(data, crc): a value returned for one piece continues over the next.
//! Some FreeArc archives seal their index and files with a polynomial other than zlib's.

#![forbid(unsafe_code)]

use std::sync::{Arc, Mutex, OnceLock};

/// zlib's polynomial, reflected (0x04C11DB7 in normal form).
pub const STANDARD: u32 = 0xEDB8_8320;

/// Polynomials whose tables are kept between calls; more than this clears the cache.
const CACHE: usize = 8;

/// Slice-by-8 tables for one reflected polynomial.
pub struct Crc32 {
    poly: u32,
    t: Box<[[u32; 256]; 8]>,
}

impl Crc32 {
    pub fn new(poly: u32) -> Self {
        let mut t = Box::new([[0u32; 256]; 8]);
        for i in 0..256 {
            let mut c = i as u32;
            for _ in 0..8 {
                c = if c & 1 != 0 { (c >> 1) ^ poly } else { c >> 1 };
            }
            t[0][i] = c;
        }
        for i in 0..256 {
            for k in 1..8 {
                let p = t[k - 1][i];
                t[k][i] = (p >> 8) ^ t[0][(p & 0xFF) as usize];
            }
        }
        Crc32 { poly, t }
    }

    pub fn poly(&self) -> u32 {
        self.poly
    }

    /// The CRC of `data` continued from `crc` (0 to start), as zlib.crc32(data, crc).
    pub fn update(&self, crc: u32, data: &[u8]) -> u32 {
        let t = &self.t;
        let mut c = !crc;
        let (words, rest) = data.as_chunks::<8>();
        for p in words {
            let a = c ^ u32::from_le_bytes([p[0], p[1], p[2], p[3]]);
            c = t[7][(a & 0xFF) as usize]
                ^ t[6][((a >> 8) & 0xFF) as usize]
                ^ t[5][((a >> 16) & 0xFF) as usize]
                ^ t[4][(a >> 24) as usize]
                ^ t[3][p[4] as usize]
                ^ t[2][p[5] as usize]
                ^ t[1][p[6] as usize]
                ^ t[0][p[7] as usize];
        }
        for &b in rest {
            c = t[0][((c ^ b as u32) & 0xFF) as usize] ^ (c >> 8);
        }
        !c
    }
}

/// The tables for `poly`, made once and kept (up to CACHE polynomials).
pub fn tables_for(poly: u32) -> Arc<Crc32> {
    static KEPT: OnceLock<Mutex<Vec<Arc<Crc32>>>> = OnceLock::new();
    let kept = KEPT.get_or_init(|| Mutex::new(Vec::new()));
    let mut kept = kept.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(t) = kept.iter().find(|t| t.poly == poly) {
        return Arc::clone(t);
    }
    if kept.len() >= CACHE {
        kept.clear();
    }
    let t = Arc::new(Crc32::new(poly));
    kept.push(Arc::clone(&t));
    t
}

/// zlib.crc32(data, crc) with the reflected polynomial `poly`.
pub fn crc32_poly(data: &[u8], poly: u32, crc: u32) -> u32 {
    tables_for(poly).update(crc, data)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A bit at a time, straight from the definition.
    fn bitwise(data: &[u8], poly: u32, crc: u32) -> u32 {
        let mut c = !crc;
        for &b in data {
            c ^= b as u32;
            for _ in 0..8 {
                c = if c & 1 != 0 { (c >> 1) ^ poly } else { c >> 1 };
            }
        }
        !c
    }

    fn sample(n: usize) -> Vec<u8> {
        let mut x = 0x1234_5678u32;
        (0..n)
            .map(|_| {
                x ^= x << 13;
                x ^= x >> 17;
                x ^= x << 5;
                (x >> 24) as u8
            })
            .collect()
    }

    #[test]
    fn standard_polynomial_is_zlibs() {
        assert_eq!(crc32_poly(b"123456789", STANDARD, 0), 0xCBF4_3926);
        assert_eq!(crc32_poly(b"", STANDARD, 0), 0);
        let data = sample(10_000);
        for n in [0, 1, 7, 8, 9, 63, 64, 65, 1000, 10_000] {
            assert_eq!(
                crc32_poly(&data[..n], STANDARD, 0),
                crate::rolz::crc32(0, &data[..n])
            );
        }
    }

    #[test]
    fn known_values_of_the_variant() {
        const ALT: u32 = 0x8E09_2638; // 0x1C649071 in normal form
        assert_eq!(crc32_poly(b"123456789", ALT, 0), 0x3706_3D48);
        assert_eq!(crc32_poly(b"", ALT, 0), 0);
        assert_eq!(crc32_poly(b"a", ALT, 0), 0xC3EB_9283);
        assert_eq!(bitwise(b"123456789", ALT, 0), 0x3706_3D48);
    }

    #[test]
    fn table_form_equals_bitwise_and_streams() {
        let data = sample(5000);
        for poly in [STANDARD, 0x8E09_2638, 0x82F6_3B78, 0xEB31_D82E, 1] {
            let whole = crc32_poly(&data, poly, 0);
            assert_eq!(whole, bitwise(&data, poly, 0));
            for cut in [0, 1, 3, 8, 13, 2500, 4999, 5000] {
                let a = crc32_poly(&data[..cut], poly, 0);
                assert_eq!(crc32_poly(&data[cut..], poly, a), whole);
            }
        }
    }

    #[test]
    fn many_polynomials_reuse_and_clear_the_cache() {
        for round in 0..3u32 {
            for p in 0..(CACHE as u32 + 3) {
                let poly = 0x8000_0001 | (p << 4) | round;
                assert_eq!(crc32_poly(b"xyz", poly, 0), bitwise(b"xyz", poly, 0));
            }
        }
    }
}
