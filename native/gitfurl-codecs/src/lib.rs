//! gitfurl's native decoders (the cm, rolz, tor, grzip and mpz stages), a CRC-32 with any
//! polynomial (crc) and LZ4 1.8.3's block compressors (lz4, the vendored C library, for the
//! precomp stage). The decoders and crc forbid `unsafe`; lz4.rs uses it only for its calls
//! into the C library, and the Python bindings (py.rs, built with the `python` feature) use
//! PyO3, whose macros need it.

// Index loops mirror the specification's formulas; models are made with new() on purpose.
#![allow(clippy::needless_range_loop, clippy::new_without_default)]

pub mod cm;
pub mod crc;
pub mod grzip;
pub mod lz4;
pub mod mpz;
pub mod rolz;
pub mod tor;

#[cfg(feature = "python")]
mod py;
