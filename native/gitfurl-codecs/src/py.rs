//! The Python module `gitfurl._codecs`: the cm-stage and rolz-stage decoders for gitfurl's
//! farc_codecs, and LZ4 1.8.3's block compressors for the precomp stage.
//!
//! rolz: `rolz_block(read, size, budget, chunk, limit, stop)` gives an iterator of the block's
//! output pieces; it decodes with the interpreter released and calls `read(offset, n)` (one
//! packet at a time) and `stop()` with it held. Refusals raise `RolzError` with the same text
//! as gitfurl.farc_rolz; an exception from `read` or `stop` is raised as it is.
//!
//! tor: `tor_stream(read, window_cap, chunk, limit, exact)` gives an iterator of a Tornado
//! stream's output pieces; it decodes with the interpreter released and calls `read(n)` (which
//! returns up to n bytes, b"" at the end of the input) with it held. Refusals raise
//! `TorError`; an exception from `read` is raised as it is.
//!
//! grzip: `grzip_header(head)` checks a 28-byte block header and gives (decoded size,
//! payload length); `grzip_block(data)` decodes one whole block (header and payload) with the
//! interpreter released. Refusals raise `GrzipError`.
//!
//! mpz: `mpz_header(head, total)` checks a stream's container and gives (stored, file
//! size); `mpz_decode(data, size)` decodes one whole stream (one FreeArc block) to exactly
//! `size` bytes with the interpreter released. Refusals raise `MpzError`.
//!
//! bz3: `Bz3Decoder(head, cap)` checks bzip3's 9-byte file header and makes a decoder for
//! blocks of up to `cap` bytes (at most the header's block size); `begin(head)` checks a
//! chunk header and gives (compressed size, decoded size), `feed(piece)` copies the block's
//! compressed bytes a piece at a time (it gives how many are still wanted), and `finish()`
//! decodes the block with the interpreter released. `bz3_decode(data, cap, limit)` decodes a
//! stream held in memory. Refusals raise `Bz3Error`.
//!
//! crc: `crc32_poly(data, poly_reflected, crc=0)` is zlib.crc32(data, crc) with another
//! reflected polynomial (0xEDB88320 is zlib's own); long inputs are hashed with the
//! interpreter released.
//!
//! lz4: `lz4hc_compress(data, level, bound)` and `lz4_compress_fast(data, accel, bound=None)`
//! are LZ4 1.8.3's `LZ4_compress_HC` and `LZ4_compress_fast` (one block) with the destination
//! capacity `bound` (default for lz4_compress_fast: `lz4f_frame_bound(len(data))`, the
//! capacity XTool 0.7.9 passes), run with the interpreter released. A capacity out of range,
//! or an output that does not fit, raises `Lz4Error`.
//!
//! cm:
//! Decoding runs with the interpreter released, on up to `threads` threads (one job each).
//! The compressed bytes come either from a `bytes` object, or through a Python callable
//! `read(offset, n) -> bytes` that each worker calls (with the interpreter held) a chunk at a
//! time, so a job's compressed data is never held whole. `stop()` is called between chunks
//! and every few segments; an exception from it, or from `read`, ends the decode and is
//! raised as it is. Damaged data and variants this decoder does not cover raise `CmError`.

use std::sync::Mutex;

use pyo3::create_exception;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use crate::cm::input::Fetch;
use crate::cm::{self, CmError as Error, JobSpan};
use crate::rolz::{self, RolzError as RzError};
use crate::{bz3, crc, grzip, lz4, mpz, tor};

create_exception!(
    _codecs,
    CmError,
    PyValueError,
    "Damaged cm-stage data, or a variant gitfurl does not decode."
);

create_exception!(
    _codecs,
    RolzError,
    PyValueError,
    "Damaged rolz-stage data, or more than gitfurl allows (the text says which)."
);

create_exception!(
    _codecs,
    TorError,
    PyValueError,
    "Damaged tor-stage data, or more than gitfurl allows (the text says which)."
);

create_exception!(
    _codecs,
    GrzipError,
    PyValueError,
    "Damaged grzip-stage data, or more than gitfurl allows (the text says which)."
);

create_exception!(
    _codecs,
    MpzError,
    PyValueError,
    "Damaged mpz-stage data, or more than gitfurl allows (the text says which)."
);

create_exception!(
    _codecs,
    Bz3Error,
    PyValueError,
    "Damaged bz3-stage data, or more than gitfurl allows (the text says which)."
);

create_exception!(
    _codecs,
    Lz4Error,
    PyValueError,
    "An lz4 input or capacity out of range, or an output that did not fit."
);

/// Jobs one cm_decode_jobs call may decode (each holds up to 512 MiB of output).
const MAX_JOBS_AT_ONCE: usize = 64;

fn to_py(e: Error) -> PyErr {
    CmError::new_err(e.to_string())
}

/// Compressed bytes read through Python callables, with the first Python error kept.
struct PyFetch<'a> {
    read: &'a Py<PyAny>,
    stop: Option<&'a Py<PyAny>>,
    err: &'a Mutex<Option<PyErr>>,
}

impl PyFetch<'_> {
    fn keep(&self, e: PyErr) -> Error {
        if let Ok(mut slot) = self.err.lock() {
            slot.get_or_insert(e);
        }
        Error::External
    }
}

impl Fetch for PyFetch<'_> {
    fn fetch(&mut self, off: u64, n: usize, buf: &mut Vec<u8>) -> Result<(), Error> {
        Python::attach(|py| {
            let got = self.read.call1(py, (off, n)).map_err(|e| self.keep(e))?;
            let got = got.bind(py);
            let b = got
                .cast::<PyBytes>()
                .map_err(|e| self.keep(PyErr::from(e)))?;
            let data = b.as_bytes();
            if data.len() != n {
                return Err(Error::Corrupt("a short read"));
            }
            buf.extend_from_slice(data);
            Ok(())
        })
    }

    fn check(&mut self) -> Result<(), Error> {
        match self.stop {
            None => Ok(()),
            Some(stop) => Python::attach(|py| stop.call0(py).map(|_| ()).map_err(|e| self.keep(e))),
        }
    }
}

/// One job's decoded bytes, handed out a piece at a time.
#[pyclass(module = "gitfurl._codecs")]
struct CmOutput {
    data: Vec<u8>,
    len: usize,
    at: usize,
}

#[pymethods]
impl CmOutput {
    fn __len__(&self) -> usize {
        self.len
    }

    /// Bytes not taken yet.
    #[getter]
    fn left(&self) -> usize {
        self.len - self.at
    }

    /// The next 1 to n bytes, or b"" once all were taken; the memory is freed then.
    fn take<'py>(&mut self, py: Python<'py>, n: usize) -> Bound<'py, PyBytes> {
        let k = n.max(1).min(self.len - self.at);
        let Some(piece) = self.data.get(self.at..self.at + k) else {
            return PyBytes::new(py, b"");
        };
        let out = PyBytes::new(py, piece);
        self.at += k;
        if self.at == self.len {
            self.data = Vec::new();
        }
        out
    }
}

/// Checks the stream header; returns (job size, window size) in bytes.
#[pyfunction]
fn cm_header(head: &[u8]) -> PyResult<(usize, u64)> {
    let p = cm::parse_header(head).map_err(to_py)?;
    Ok((p.job_size, p.window))
}

/// Decodes a whole stream held in memory.
#[pyfunction]
#[pyo3(signature = (data, threads = 1))]
fn cm_decode<'py>(
    py: Python<'py>,
    data: Bound<'py, PyBytes>,
    threads: usize,
) -> PyResult<Bound<'py, PyBytes>> {
    let bytes = data.as_bytes();
    let out = py.detach(|| cm::decode(bytes, threads)).map_err(to_py)?;
    Ok(PyBytes::new(py, &out))
}

/// Decodes the jobs `jobs` (each (a_offset, a_length, b_offset, b_length) in the compressed
/// data) on up to `threads` threads; returns one CmOutput per job, in order.
#[pyfunction]
#[pyo3(signature = (head, jobs, read, threads = 1, stop = None))]
fn cm_decode_jobs(
    py: Python<'_>,
    head: &[u8],
    jobs: Vec<(u64, u64, u64, u64)>,
    read: Py<PyAny>,
    threads: usize,
    stop: Option<Py<PyAny>>,
) -> PyResult<Vec<CmOutput>> {
    let p = cm::parse_header(head).map_err(to_py)?;
    if jobs.len() > MAX_JOBS_AT_ONCE {
        return Err(PyValueError::new_err("too many cm-stage jobs in one call"));
    }
    let spans: Vec<JobSpan> = jobs
        .iter()
        .map(|&(a_off, a_len, b_off, b_len)| JobSpan {
            a_off,
            a_len,
            b_off,
            b_len,
        })
        .collect();
    let errs: Vec<Mutex<Option<PyErr>>> = spans.iter().map(|_| Mutex::new(None)).collect();
    let mut bufs: Vec<Vec<u8>> = Vec::new();
    for _ in &spans {
        let mut b = Vec::new();
        b.try_reserve_exact(p.job_size).map_err(|_| {
            pyo3::exceptions::PyMemoryError::new_err("not enough memory for a cm-stage job")
        })?;
        b.resize(p.job_size, 0);
        bufs.push(b);
    }
    let results = py.detach(|| {
        let mut views: Vec<&mut [u8]> = bufs.iter_mut().map(|b| b.as_mut_slice()).collect();
        cm::decode_jobs(&p, &spans, &mut views, threads, |i| PyFetch {
            read: &read,
            stop: stop.as_ref(),
            err: &errs[i],
        })
    });
    let mut outs = Vec::new();
    for ((r, data), err) in results.into_iter().zip(bufs).zip(errs) {
        match r {
            Ok(len) => outs.push(CmOutput { data, len, at: 0 }),
            Err(Error::External) => {
                let kept = err.into_inner().ok().flatten();
                return Err(kept.unwrap_or_else(|| to_py(Error::External)));
            }
            Err(e) => return Err(to_py(e)),
        }
    }
    Ok(outs)
}

/// The number of jobs of a whole stream held in memory (its header and job list checked).
#[pyfunction]
fn cm_job_count(data: &[u8]) -> PyResult<usize> {
    let (_, spans) = cm::walk(data).map_err(to_py)?;
    Ok(spans.len())
}

// --- rolz ---------------------------------------------------------------------------------------

/// The block's bytes through Python callables, with the first Python error kept.
struct PySource<'a> {
    read: &'a Py<PyAny>,
    stop: Option<&'a Py<PyAny>>,
    err: &'a mut Option<PyErr>,
}

impl PySource<'_> {
    fn keep(&mut self, e: PyErr) -> RzError {
        self.err.get_or_insert(e);
        RzError::External
    }
}

impl rolz::Source for PySource<'_> {
    fn read(&mut self, off: u64, n: usize) -> Result<Vec<u8>, RzError> {
        let got = Python::attach(|py| -> PyResult<Vec<u8>> {
            let got = self.read.call1(py, (off, n))?;
            let b = got.bind(py).cast::<PyBytes>().map_err(PyErr::from)?;
            Ok(b.as_bytes().to_vec())
        });
        match got {
            Ok(v) if v.len() == n => Ok(v),
            Ok(_) => Err(RzError::Data("damaged data (a short read)".into())),
            Err(e) => Err(self.keep(e)),
        }
    }

    fn stop(&mut self) -> Result<(), RzError> {
        let Some(stop) = self.stop else {
            return Ok(());
        };
        match Python::attach(|py| stop.call0(py).map(|_| ())) {
            Ok(()) => Ok(()),
            Err(e) => Err(self.keep(e)),
        }
    }
}

fn rz_err(e: RzError, kept: Option<PyErr>) -> PyErr {
    match e {
        RzError::Data(m) => RolzError::new_err(m.into_owned()),
        RzError::Memory => {
            pyo3::exceptions::PyMemoryError::new_err("not enough memory for the rolz stage")
        }
        RzError::External => kept.unwrap_or_else(|| RolzError::new_err(e.to_string())),
    }
}

/// The output of one rolz block, a piece at a time (an iterator of bytes).
#[pyclass(module = "gitfurl._codecs")]
struct RolzBlock {
    inner: rolz::Block,
    read: Py<PyAny>,
    stop: Option<Py<PyAny>>,
}

#[pymethods]
impl RolzBlock {
    fn __iter__(slf: PyRef<'_, Self>) -> PyRef<'_, Self> {
        slf
    }

    fn __next__<'py>(&mut self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyBytes>>> {
        let mut kept = None;
        let inner = &mut self.inner;
        let (read, stop) = (&self.read, self.stop.as_ref());
        let r = py.detach(|| {
            let mut src = PySource {
                read,
                stop,
                err: &mut kept,
            };
            inner.next_piece(&mut src)
        });
        match r {
            Ok(Some(piece)) => Ok(Some(PyBytes::new(py, &piece))),
            Ok(None) => Ok(None),
            Err(e) => Err(rz_err(e, kept)),
        }
    }

    /// (window, size, crc, main LZ bytes, table LZ bytes) of the last finished record.
    #[getter]
    fn last_record(&self) -> Option<(u64, u64, u32, u64, u64)> {
        self.inner
            .last
            .map(|r| (r.window, r.size, r.crc, r.main, r.tables))
    }
}

/// The rolz block of `size` bytes read through `read(offset, n)`; `budget` is the largest
/// window accepted, `limit` the most output accepted.
#[pyfunction]
#[pyo3(signature = (read, size, budget, chunk = 1 << 20, limit = None, stop = None))]
fn rolz_block(
    read: Py<PyAny>,
    size: u64,
    budget: u64,
    chunk: usize,
    limit: Option<u64>,
    stop: Option<Py<PyAny>>,
) -> RolzBlock {
    RolzBlock {
        inner: rolz::Block::new(size, budget, chunk, limit),
        read,
        stop,
    }
}

/// The whole output of a rolz block held in memory.
#[pyfunction]
#[pyo3(signature = (data, budget, chunk = 1 << 20, limit = None))]
fn rolz_decode<'py>(
    py: Python<'py>,
    data: &[u8],
    budget: u64,
    chunk: usize,
    limit: Option<u64>,
) -> PyResult<Bound<'py, PyBytes>> {
    let out = py
        .detach(|| rolz::decode(data, budget, chunk, limit))
        .map_err(|e| rz_err(e, None))?;
    Ok(PyBytes::new(py, &out))
}

/// Bytes one rolz record may hold at most, for a window of `window` bytes.
#[pyfunction]
fn rolz_memory_for(window: u64) -> u64 {
    rolz::memory_for(window)
}

// --- tor ----------------------------------------------------------------------------------------

/// The stream's compressed bytes through a Python callable, with the first Python error kept.
struct PyInput<'a> {
    read: &'a Py<PyAny>,
    n: usize,
    err: &'a mut Option<PyErr>,
}

impl tor::Input for PyInput<'_> {
    fn more(&mut self) -> Result<Vec<u8>, tor::TorError> {
        let got = Python::attach(|py| -> PyResult<Vec<u8>> {
            let got = self.read.call1(py, (self.n,))?;
            let b = got.bind(py).cast::<PyBytes>().map_err(PyErr::from)?;
            Ok(b.as_bytes().to_vec())
        });
        got.map_err(|e| {
            self.err.get_or_insert(e);
            tor::TorError::External
        })
    }
}

fn tor_err(e: tor::TorError, kept: Option<PyErr>) -> PyErr {
    match e {
        tor::TorError::Data(m) => TorError::new_err(m.into_owned()),
        tor::TorError::Memory => {
            pyo3::exceptions::PyMemoryError::new_err("not enough memory for the tor stage")
        }
        tor::TorError::External => kept.unwrap_or_else(|| TorError::new_err(e.to_string())),
    }
}

/// The output of one Tornado stream, a piece at a time (an iterator of bytes).
#[pyclass(module = "gitfurl._codecs")]
struct TorStream {
    inner: tor::Stream,
    read: Py<PyAny>,
    n: usize,
}

#[pymethods]
impl TorStream {
    fn __iter__(slf: PyRef<'_, Self>) -> PyRef<'_, Self> {
        slf
    }

    fn __next__<'py>(&mut self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyBytes>>> {
        let mut kept = None;
        let inner = &mut self.inner;
        let (read, n) = (&self.read, self.n);
        let r = py.detach(|| {
            let mut src = PyInput {
                read,
                n,
                err: &mut kept,
            };
            inner.next_piece(&mut src)
        });
        match r {
            Ok(Some(piece)) => Ok(Some(PyBytes::new(py, &piece))),
            Ok(None) => Ok(None),
            Err(e) => Err(tor_err(e, kept)),
        }
    }

    /// Compressed bytes taken so far (up to the end code, once the stream has ended).
    #[getter]
    fn taken(&self) -> u64 {
        self.inner.taken()
    }
}

/// The Tornado stream read through `read(n)`; `window_cap` is the largest window accepted,
/// `limit` the most output wanted (with `exact`, the stream must give exactly that much).
#[pyfunction]
#[pyo3(signature = (read, window_cap, chunk = 1 << 20, limit = None, exact = false))]
fn tor_stream(
    read: Py<PyAny>,
    window_cap: u64,
    chunk: usize,
    limit: Option<u64>,
    exact: bool,
) -> TorStream {
    TorStream {
        inner: tor::Stream::new(window_cap, chunk, limit, exact),
        read,
        n: chunk.clamp(1, 1 << 26),
    }
}

/// The output of a Tornado stream held in memory: at most `limit` bytes (exactly that many
/// with `exact`).
#[pyfunction]
#[pyo3(signature = (data, window_cap, limit, exact = false))]
fn tor_decode<'py>(
    py: Python<'py>,
    data: &[u8],
    window_cap: u64,
    limit: u64,
    exact: bool,
) -> PyResult<Bound<'py, PyBytes>> {
    let out = py
        .detach(|| tor::decode(data, window_cap, Some(limit), exact))
        .map_err(|e| tor_err(e, None))?;
    Ok(PyBytes::new(py, &out))
}

// --- grzip --------------------------------------------------------------------------------------

fn grz_err(e: grzip::GrzipError) -> PyErr {
    match e {
        grzip::GrzipError::Data(m) => GrzipError::new_err(m.into_owned()),
        grzip::GrzipError::Memory => {
            pyo3::exceptions::PyMemoryError::new_err("not enough memory for the grzip stage")
        }
    }
}

/// Checks a block header; returns (decoded size, payload length).
#[pyfunction]
fn grzip_header(head: &[u8]) -> PyResult<(usize, usize)> {
    let h = grzip::parse_header(head).map_err(grz_err)?;
    Ok((h.orig, h.plen))
}

/// Decodes one whole block (its header and payload, nothing more).
#[pyfunction]
fn grzip_block<'py>(py: Python<'py>, data: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    let out = py.detach(|| grzip::decode_block(data)).map_err(grz_err)?;
    Ok(PyBytes::new(py, &out))
}

/// Decodes a stream held in memory, giving at most `limit` bytes (no block is decoded once
/// that much was output).
#[pyfunction]
fn grzip_decode<'py>(py: Python<'py>, data: &[u8], limit: usize) -> PyResult<Bound<'py, PyBytes>> {
    let out = py.detach(|| grzip::decode(data, limit)).map_err(grz_err)?;
    Ok(PyBytes::new(py, &out))
}

// --- mpz ----------------------------------------------------------------------------------------

fn mpz_err(e: mpz::MpzError) -> PyErr {
    match e {
        mpz::MpzError::Data(m) => MpzError::new_err(m.into_owned()),
        mpz::MpzError::Memory => {
            pyo3::exceptions::PyMemoryError::new_err("not enough memory for the mpz stage")
        }
    }
}

// --- bz3 ----------------------------------------------------------------------------------------

fn bz3_err(e: bz3::Bz3Error) -> PyErr {
    match e {
        bz3::Bz3Error::Data(m) => Bz3Error::new_err(m.into_owned()),
        bz3::Bz3Error::Memory => {
            pyo3::exceptions::PyMemoryError::new_err("not enough memory for the bz3 stage")
        }
    }
}

/// Checks a stream's container (`head`: its first bytes, `total`: its whole length);
/// returns (stored form, file size).
#[pyfunction]
fn mpz_header(head: &[u8], total: usize) -> PyResult<(bool, u64)> {
    let h = mpz::parse_header(head, total).map_err(mpz_err)?;
    Ok((h.form == mpz::Form::Stored, h.size))
}

/// Decodes one whole stream to exactly `size` bytes.
#[pyfunction]
fn mpz_decode<'py>(py: Python<'py>, data: &[u8], size: u64) -> PyResult<Bound<'py, PyBytes>> {
    let out = py.detach(|| mpz::decode(data, size)).map_err(mpz_err)?;
    Ok(PyBytes::new(py, &out))
}

/// A bzip3 file-format stream's decoder (see the module text).
#[pyclass(module = "gitfurl._codecs")]
struct Bz3Decoder {
    dec: bz3::Decoder,
}

#[pymethods]
impl Bz3Decoder {
    #[new]
    fn new(py: Python<'_>, head: &[u8], cap: usize) -> PyResult<Self> {
        let dec = py
            .detach(|| bz3::Decoder::new(head, cap))
            .map_err(bz3_err)?;
        Ok(Bz3Decoder { dec })
    }

    /// The largest decoded block accepted.
    #[getter]
    fn block(&self) -> usize {
        self.dec.block()
    }

    /// Checks a chunk header; gives (compressed size, decoded size).
    fn begin(&mut self, head: &[u8]) -> PyResult<(usize, usize)> {
        self.dec.begin(head).map_err(bz3_err)
    }

    /// Copies the next piece of the block's compressed bytes; gives how many are still wanted.
    fn feed(&mut self, piece: &[u8]) -> PyResult<usize> {
        self.dec.feed(piece).map_err(bz3_err)
    }

    /// Decodes the block that was fed.
    fn finish<'py>(&mut self, py: Python<'py>) -> PyResult<Bound<'py, PyBytes>> {
        let dec = &mut self.dec;
        py.detach(|| dec.finish().map(|_| ())).map_err(bz3_err)?;
        Ok(PyBytes::new(py, self.dec.last()))
    }
}

/// Decodes a stream held in memory: at most `limit` bytes, blocks of up to `cap` bytes.
#[pyfunction]
fn bz3_decode<'py>(
    py: Python<'py>,
    data: &[u8],
    cap: usize,
    limit: usize,
) -> PyResult<Bound<'py, PyBytes>> {
    let out = py
        .detach(|| bz3::decode(data, cap, limit))
        .map_err(bz3_err)?;
    Ok(PyBytes::new(py, &out))
}

/// Bytes a bz3 decoder for blocks of up to `block` bytes holds (with one block given back).
#[pyfunction]
fn bz3_memory_for(block: usize) -> usize {
    bz3::memory_for(block)
}

/// Inputs at least this long are hashed with the interpreter released.
const CRC_DETACH: usize = 1 << 16;

/// zlib.crc32(data, crc) with the reflected polynomial `poly_reflected`.
#[pyfunction]
#[pyo3(signature = (data, poly_reflected, crc = 0))]
fn crc32_poly(py: Python<'_>, data: &[u8], poly_reflected: u32, crc: u32) -> u32 {
    if data.len() < CRC_DETACH {
        return crc::crc32_poly(data, poly_reflected, crc);
    }
    py.detach(|| crc::crc32_poly(data, poly_reflected, crc))
}

fn lz4_err(e: lz4::Lz4Error) -> PyErr {
    Lz4Error::new_err(e.to_string())
}

/// LZ4 1.8.3's LZ4_compress_HC: one block at `level`, destination capacity `bound`.
#[pyfunction]
fn lz4hc_compress<'py>(
    py: Python<'py>,
    data: &[u8],
    level: i32,
    bound: usize,
) -> PyResult<Bound<'py, PyBytes>> {
    let out = py
        .detach(|| lz4::compress_hc(data, level, bound))
        .map_err(lz4_err)?;
    Ok(PyBytes::new(py, &out))
}

/// LZ4 1.8.3's LZ4_compress_fast: one block with `accel`, destination capacity `bound`
/// (default: lz4f_frame_bound(len(data))).
#[pyfunction]
#[pyo3(signature = (data, accel, bound = None))]
fn lz4_compress_fast<'py>(
    py: Python<'py>,
    data: &[u8],
    accel: i32,
    bound: Option<usize>,
) -> PyResult<Bound<'py, PyBytes>> {
    let cap = bound.unwrap_or_else(|| lz4::frame_bound(data.len()));
    let out = py
        .detach(|| lz4::compress_fast(data, accel, cap))
        .map_err(lz4_err)?;
    Ok(PyBytes::new(py, &out))
}

/// LZ4F_compressFrameBound(n, NULL): the destination capacity XTool 0.7.9 passes.
#[pyfunction]
fn lz4f_frame_bound(n: usize) -> usize {
    lz4::frame_bound(n)
}

/// LZ4_compressBound(n) (0 above LZ4_MAX_INPUT_SIZE).
#[pyfunction]
fn lz4_compress_bound(n: usize) -> usize {
    lz4::compress_bound(n)
}

#[pymodule]
fn _codecs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(crc32_poly, m)?)?;
    m.add("Lz4Error", m.py().get_type::<Lz4Error>())?;
    m.add("LZ4_VERSION", lz4::version())?;
    m.add("LZ4_MAX_INPUT", lz4::MAX_INPUT)?;
    m.add_function(wrap_pyfunction!(lz4hc_compress, m)?)?;
    m.add_function(wrap_pyfunction!(lz4_compress_fast, m)?)?;
    m.add_function(wrap_pyfunction!(lz4f_frame_bound, m)?)?;
    m.add_function(wrap_pyfunction!(lz4_compress_bound, m)?)?;
    m.add("TorError", m.py().get_type::<TorError>())?;
    m.add("TOR_HEADER_LEN", tor::HEADER_LEN)?;
    m.add_class::<TorStream>()?;
    m.add_function(wrap_pyfunction!(tor_stream, m)?)?;
    m.add_function(wrap_pyfunction!(tor_decode, m)?)?;
    m.add("MpzError", m.py().get_type::<MpzError>())?;
    m.add("MPZ_HEADER_LEN", mpz::HEADER_LEN)?;
    m.add("MPZ_MAX_OUTPUT", mpz::MAX_OUTPUT)?;
    m.add("MPZ_MODEL_MEMORY", mpz::MODEL_MEMORY)?;
    m.add_function(wrap_pyfunction!(mpz_header, m)?)?;
    m.add_function(wrap_pyfunction!(mpz_decode, m)?)?;
    m.add("Bz3Error", m.py().get_type::<Bz3Error>())?;
    m.add("BZ3_VERSION", bz3::version())?;
    m.add("BZ3_HEADER_LEN", bz3::HEADER_LEN)?;
    m.add("BZ3_CHUNK_HEADER_LEN", bz3::CHUNK_HEADER_LEN)?;
    m.add("BZ3_MIN_BLOCK", bz3::MIN_BLOCK)?;
    m.add("BZ3_MAX_BLOCK", bz3::MAX_BLOCK)?;
    m.add_class::<Bz3Decoder>()?;
    m.add_function(wrap_pyfunction!(bz3_decode, m)?)?;
    m.add_function(wrap_pyfunction!(bz3_memory_for, m)?)?;
    m.add("GrzipError", m.py().get_type::<GrzipError>())?;
    m.add("GRZIP_HEADER_LEN", grzip::HEADER_LEN)?;
    m.add("GRZIP_MAX_BLOCK", grzip::MAX_BLOCK)?;
    m.add("GRZIP_MAX_PAYLOAD", grzip::MAX_PAYLOAD)?;
    m.add_function(wrap_pyfunction!(grzip_header, m)?)?;
    m.add_function(wrap_pyfunction!(grzip_block, m)?)?;
    m.add_function(wrap_pyfunction!(grzip_decode, m)?)?;
    m.add("CmError", m.py().get_type::<CmError>())?;
    m.add("RolzError", m.py().get_type::<RolzError>())?;
    m.add("ROLZ_WINDOW_CAP", rolz::WINDOW_CAP)?;
    m.add_class::<RolzBlock>()?;
    m.add_function(wrap_pyfunction!(rolz_block, m)?)?;
    m.add_function(wrap_pyfunction!(rolz_decode, m)?)?;
    m.add_function(wrap_pyfunction!(rolz_memory_for, m)?)?;
    m.add("HEADER_LEN", cm::HEADER_LEN)?;
    m.add("MAX_JOB", cm::MAX_JOB)?;
    m.add_class::<CmOutput>()?;
    m.add_function(wrap_pyfunction!(cm_header, m)?)?;
    m.add_function(wrap_pyfunction!(cm_decode, m)?)?;
    m.add_function(wrap_pyfunction!(cm_decode_jobs, m)?)?;
    m.add_function(wrap_pyfunction!(cm_job_count, m)?)?;
    Ok(())
}
