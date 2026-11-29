"""Read-only verification and timing of a FreeArc block against an independent oracle."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import statistics
import time
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from gitfurl import farc
from gitfurl import farc_codecs as fc

MIB = 1 << 20


class CheckError(ValueError):
    """A block cannot be checked or does not match its oracle."""


@dataclass(frozen=True)
class Oracle:
    size: int
    crc32: int
    sha256: str

    def __post_init__(self):
        if self.size < 0 or not 0 <= self.crc32 <= 0xFFFFFFFF:
            raise CheckError("invalid oracle size or CRC")
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise CheckError("invalid oracle SHA-256")


@contextmanager
def open_block(path: Path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise CheckError("not a regular file")
        yield fd
    finally:
        os.close(fd)


def fingerprint(fd):
    st = os.fstat(fd)
    return st.st_size, st.st_mtime_ns, st.st_ctime_ns


def backends(method, backend, threads):
    if backend not in ("auto", "python", "native", "both"):
        raise CheckError("unknown backend")
    if not 1 <= threads <= 4:
        raise CheckError("choose one to four cm threads")
    if method.kind != "cm" and threads != 1:
        raise CheckError("thread selection applies to a single cm stage only")
    if backend != "auto" and method.kind != "rolz":
        raise CheckError("backend selection applies to a single rolz stage only")
    if backend in ("native", "both") and not fc.rolz_native():
        raise CheckError("native rolz module is unavailable")
    if any(stage.name == "cm" for stage in method.stages) and not fc.cm_available():
        raise CheckError("native cm module is unavailable")
    if backend == "both":
        return ("python", "native")
    if method.kind == "rolz" and backend == "auto":
        return ("native" if fc.rolz_native() else "python",)
    return (backend,)


def check_block(fd, method_text, offset, packed_size, oracle, *, backend="auto",
                threads=1, chunk=MIB, repeat=1, memory_mib=768):
    """Return timings only after each run matches size, CRC and SHA; retain no decoded data."""
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        raise CheckError("not a regular file")
    before = fingerprint(fd)
    if offset < 0 or packed_size < 0 or offset + packed_size > before[0]:
        raise CheckError("block lies outside the file")
    if not 1 <= repeat <= 10 or not 1 <= chunk <= 8 * MIB or not 1 <= memory_mib <= 4096:
        raise CheckError("invalid repeat, chunk or memory cap")
    method = farc.parse_method(method_text)
    if not method.supported:
        raise CheckError("unsupported method chain")
    choices = backends(method, backend, threads)
    planned = fc.chain_memory(method, oracle.size, chunk) + chunk
    if method.kind == "cm":
        planned = threads * fc.CM_JOB_MEMORY + 3 * chunk
    if planned > memory_mib * MIB:
        raise CheckError("estimated decoder memory exceeds the requested cap")
    results = []
    for choice in choices:
        times, cpu_times = [], []
        for _ in range(repeat):
            if fingerprint(fd) != before:
                raise CheckError("input changed during verification")
            start = time.perf_counter()
            cpu_start = time.process_time()
            if method.kind == "rolz":
                stage = fc.RolzStage(fd, offset, packed_size, fc.rolz_window(oracle.size),
                                     chunk, oracle.size, native=choice == "native")
            elif method.kind == "cm":
                stage = fc.CmStage(fd, offset, packed_size, threads, chunk, oracle.size)
            else:
                stage = fc.open_chain(method, fd, offset, packed_size, oracle.size, chunk,
                                      lambda: None)
            digest, crc, size = hashlib.sha256(), 0, 0
            while piece := stage.read(chunk):
                size += len(piece)
                if len(piece) > chunk or size > oracle.size:
                    raise CheckError("decoded output exceeds the oracle size")
                crc = zlib.crc32(piece, crc)
                digest.update(piece)
            elapsed = time.perf_counter() - start
            cpu_elapsed = time.process_time() - cpu_start
            if fingerprint(fd) != before:
                raise CheckError("input changed during verification")
            if (size, crc, digest.hexdigest()) != (oracle.size, oracle.crc32, oracle.sha256):
                raise CheckError("decoded size or checksum differs from the oracle")
            times.append(elapsed)
            cpu_times.append(cpu_elapsed)
            del stage
        median = statistics.median(times)
        results.append({"backend": choice, "output_bytes": oracle.size,
                        "cm_threads": threads if method.kind == "cm" else None,
                        "native_cm_available": fc.cm_available(),
                        "native_rolz_available": fc.rolz_native(),
                        "packed_bytes": packed_size, "planned_memory_bytes": planned,
                        "wall_seconds": times, "cpu_seconds": cpu_times, "median_seconds": median,
                        "median_mib_per_second": oracle.size / MIB / median if median else None,
                        "checksums_match": True})
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="local file containing the encoded block")
    parser.add_argument("--method", required=True)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--packed-size", type=int, required=True)
    parser.add_argument("--size", type=int, required=True)
    parser.add_argument("--crc32", type=lambda x: int(x, 16), required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--backend", choices=("auto", "python", "native", "both"), default="auto")
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--chunk", type=int, default=MIB)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--memory-mib", type=int, default=768)
    args = parser.parse_args(argv)
    try:
        oracle = Oracle(args.size, args.crc32, args.sha256.lower())
        with open_block(args.file) as fd:
            results = check_block(fd, args.method, args.offset, args.packed_size, oracle,
                                  backend=args.backend, threads=args.threads, chunk=args.chunk,
                                  repeat=args.repeat, memory_mib=args.memory_mib)
    except (OSError, CheckError, fc.CodecError, MemoryError):
        # Avoid paths, method strings and archive contents in shared benchmark output.
        print(json.dumps({"checksums_match": False, "error": "verification refused or failed"}))
        return 1
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
