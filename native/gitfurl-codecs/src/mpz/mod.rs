//! The mpz stage: a decoder for the mpz method, a lossless recompressor of MPEG audio
//! Layer III files. It re-codes the MP3 syntax (headers, side information, scale factors,
//! quantised values) with an adaptive binary range coder and context models; the decoder
//! rebuilds the original bytes exactly with a Layer III bitstream writer and the public
//! ISO/IEC 11172-3 Huffman tables. No audio is decoded and nothing uses floating point.
//!
//! Written from a behaviour-only specification (clean room: the person who wrote this code
//! never saw the original program or its notes) and its synthetic test vectors.
//!
//! A stream is a 4-byte magic and then either the stored form (the file, each byte inverted)
//! or the modelled form (a 16-byte header: magic, the file's size, a frame count that is not
//! used, flags that must be 0; then the coded body). One FreeArc data block holds one
//! stream, which decodes to exactly the block's size. Everything the specification lists
//! as damage is refused with `MpzError::Data`; nothing here panics on bad data.
#![forbid(unsafe_code)]

mod coder;
mod frame;
#[rustfmt::skip]
mod huff_data;
mod rebuild;
mod spectral;
mod stream;
mod tables;

#[cfg(test)]
mod testkit;
#[cfg(test)]
mod tests;

use std::borrow::Cow;
use std::fmt;

/// The stored form's magic (05 04 05 00).
pub const MAGIC_STORED: u32 = 0x0005_0405;
/// The modelled form's magic (05 04 05 01).
pub const MAGIC_MODELLED: u32 = 0x0105_0405;
/// Bytes of the modelled form's header.
pub const HEADER_LEN: usize = 16;
/// The largest file accepted.
pub const MAX_OUTPUT: u64 = 1 << 30;
/// Bytes the models of one stream take (cells, SSE stages, histories), rounded up.
pub const MODEL_MEMORY: u64 = 16 << 20;

#[derive(Debug)]
pub enum MpzError {
    Data(Cow<'static, str>),
    Memory,
}

impl fmt::Display for MpzError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            MpzError::Data(s) => f.write_str(s),
            MpzError::Memory => f.write_str("not enough memory for the mpz stage"),
        }
    }
}

impl std::error::Error for MpzError {}

pub(crate) type R<T> = Result<T, MpzError>;

#[inline]
pub(crate) fn bad(s: &'static str) -> MpzError {
    MpzError::Data(Cow::Borrowed(s))
}

/// The container's form.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Form {
    Stored,
    Modelled,
}

/// A checked stream header: its form and the size of the file it decodes to.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Header {
    pub form: Form,
    pub size: u64,
}

/// Checks a stream's container (the whole stream, or at least its first 16 bytes for the
/// modelled form); `total` is the whole stream's length.
pub fn parse_header(data: &[u8], total: usize) -> Result<Header, MpzError> {
    let w = |i: usize| -> Option<u32> {
        data.get(i..i + 4)
            .map(|b| u32::from_le_bytes([b[0], b[1], b[2], b[3]]))
    };
    let magic = w(0).ok_or_else(|| bad("not an mpz stream (fewer than 4 bytes)"))?;
    match magic {
        MAGIC_STORED => Ok(Header {
            form: Form::Stored,
            size: (total.max(4) - 4) as u64,
        }),
        MAGIC_MODELLED => {
            let (Some(size), Some(_count), Some(flags)) = (w(4), w(8), w(12)) else {
                return Err(bad("the mpz stream ended inside its header"));
            };
            if flags != 0 {
                return Err(bad("an mpz stream with options gitfurl does not decode"));
            }
            Ok(Header {
                form: Form::Modelled,
                size: size as u64,
            })
        }
        _ => Err(bad("not an mpz stream (an unknown magic number)")),
    }
}

/// Decodes a whole stream; it must give exactly `size` bytes (the file's size), at most
/// MAX_OUTPUT.
pub fn decode(data: &[u8], size: u64) -> Result<Vec<u8>, MpzError> {
    let h = parse_header(data, data.len())?;
    if h.size != size {
        return Err(bad("an mpz stream whose size does not match the file"));
    }
    if size > MAX_OUTPUT {
        return Err(bad("an mpz stream larger than gitfurl decodes"));
    }
    match h.form {
        Form::Stored => {
            let mut out = Vec::new();
            out.try_reserve_exact(data.len() - 4)
                .map_err(|_| MpzError::Memory)?;
            out.extend(data[4..].iter().map(|b| b ^ 0xFF));
            Ok(out)
        }
        Form::Modelled => stream::decode_body(&data[HEADER_LEN..], size as usize),
    }
}
