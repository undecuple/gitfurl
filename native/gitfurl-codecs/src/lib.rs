//! gitfurl's native decoders (the cm, rolz, tor and grzip stages) and a CRC-32 with any
//! polynomial (crc). Those modules forbid `unsafe`; only the Python bindings (py.rs, built
//! with the `python` feature) use PyO3, whose macros need it.

// Index loops mirror the specification's formulas; models are made with new() on purpose.
#![allow(clippy::needless_range_loop, clippy::new_without_default)]

pub mod cm;
pub mod crc;
pub mod grzip;
pub mod rolz;
pub mod tor;

#[cfg(feature = "python")]
mod py;
