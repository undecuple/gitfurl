//! Decodes raw tor, 4x4-with-tor and grzip method streams and compares each with its
//! original, without writing any decoded byte anywhere.
//!
//!     streamcheck < LIST
//!
//! Each line of LIST is `KIND<TAB>STREAM<TAB>ORIGINAL` with KIND one of `tor`, `4x4` or
//! `grzip`. Prints one line per stream (ok or the reason, the sizes and MB/s of the decode)
//! and exits 1 on any mismatch.

use std::io::BufRead;
use std::time::Instant;

use gitfurl_codecs::{grzip, tor};

const CAP: u64 = 1 << 30;

fn x4(data: &[u8]) -> Result<Vec<u8>, String> {
    if data.is_empty() {
        return Ok(Vec::new());
    }
    let u32at = |i: usize| -> Result<u32, String> {
        data.get(i..i + 4)
            .map(|b| u32::from_le_bytes([b[0], b[1], b[2], b[3]]))
            .ok_or_else(|| "4x4 data ended early".to_string())
    };
    if u32at(0)? != 0 {
        return Err("4x4 version".into());
    }
    let mut at = 4;
    let mut out = Vec::new();
    while at < data.len() {
        let (size, pay) = (u32at(at)?, u32at(at + 4)? as usize);
        at += 8;
        let body = data.get(at..at + pay).ok_or("4x4 piece past the end")?;
        if size == u32::MAX {
            out.extend_from_slice(body);
        } else {
            let mut s = tor::Stream::new(CAP, 1 << 22, Some(size as u64), true);
            let mut src = tor::SliceInput::new(body);
            while let Some(p) = s.next_piece(&mut src).map_err(|e| e.to_string())? {
                out.extend_from_slice(&p);
            }
            let left = pay as u64 - s.taken().min(pay as u64);
            if left > 0 {
                eprintln!("  piece leaves {left} bytes after its end code");
            }
        }
        at += pay;
    }
    Ok(out)
}

fn main() {
    let mut bad = 0;
    for line in std::io::stdin().lock().lines() {
        let line = line.expect("stdin");
        let f: Vec<&str> = line.split('\t').collect();
        let [kind, stream, orig] = f[..] else {
            panic!("bad line {line}");
        };
        let data = std::fs::read(stream).expect("stream");
        let want = std::fs::read(orig).expect("original");
        let t = Instant::now();
        let got = match kind {
            "tor" => {
                let mut s = tor::Stream::new(CAP, 1 << 22, None, false);
                let mut src = tor::SliceInput::new(&data);
                let mut out = Vec::new();
                let mut r = Ok(());
                loop {
                    match s.next_piece(&mut src) {
                        Ok(Some(p)) => out.extend_from_slice(&p),
                        Ok(None) => break,
                        Err(e) => {
                            r = Err(e.to_string());
                            break;
                        }
                    }
                }
                let left = data.len() as u64 - s.taken().min(data.len() as u64);
                if left > 0 && r.is_ok() {
                    eprintln!("  {stream}: {left} bytes after the end code");
                }
                r.map(|_| out)
            }
            "4x4" => x4(&data),
            "grzip" => grzip::decode(&data, usize::MAX).map_err(|e| e.to_string()),
            _ => panic!("kind {kind}"),
        };
        let secs = t.elapsed().as_secs_f64();
        let mbs = want.len() as f64 / 1e6 / secs.max(1e-9);
        match got {
            Ok(g) if g == want => println!("ok\t{kind}\t{stream}\t{}\t{mbs:.1}", want.len()),
            Ok(g) => {
                bad += 1;
                let at = g.iter().zip(&want).position(|(a, b)| a != b);
                println!(
                    "MISMATCH\t{kind}\t{stream}\tgot {} want {} first diff {at:?}",
                    g.len(),
                    want.len()
                );
            }
            Err(e) => {
                bad += 1;
                println!("ERROR\t{kind}\t{stream}\t{e}");
            }
        }
    }
    std::process::exit(i32::from(bad > 0));
}
