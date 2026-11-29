"""Time checksum-verified decoding of deterministic synthetic blocks (development only)."""
import argparse
import hashlib
import json
import lzma
import random
import tempfile
import zlib

from check_farc_block import CheckError, Oracle, check_block

from gitfurl import farc
from gitfurl import farc_codecs as fc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("method", choices=("lzma", "rolz", "cm"))
    parser.add_argument("--kib", type=int, default=64)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--chunk", type=int, default=1 << 20)
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--memory-mib", type=int, default=768)
    parser.add_argument("--backend", choices=("auto", "python", "native", "both"), default="auto")
    args = parser.parse_args(argv)
    if not 1 <= args.kib <= (256 if args.method == "rolz" else 8192):
        parser.error("choose 1-256 KiB for rolz or 1-8192 KiB for lzma/cm")
    # The fixed seed and repeated 1 KiB pattern are identical for every backend.
    pattern = random.Random(17).randbytes(1024)
    data = pattern * args.kib
    if args.method == "lzma":
        method = "lzma:1mb"
        encoded = lzma.compress(data, format=lzma.FORMAT_RAW,
                                filters=[{"id": lzma.FILTER_LZMA1, "dict_size": 1 << 20}])
    elif args.method == "rolz":
        import rolz_writer  # test-only literal-record writer, PYTHONPATH=src:tests
        method = next(iter(farc.ROLZ_NAMES))
        encoded = rolz_writer.stored_file(data)
    else:
        import cm_writer  # test-only stored-segment writer, PYTHONPATH=src:tests
        method = next(iter(farc.CM_NAMES))
        encoded = cm_writer.encode(data)
    oracle = Oracle(len(data), zlib.crc32(data), hashlib.sha256(data).hexdigest())
    try:
        with tempfile.TemporaryFile() as f:
            f.write(encoded)
            f.flush()
            results = check_block(f.fileno(), method, 0, len(encoded), oracle,
                                  backend=args.backend, threads=args.threads, chunk=args.chunk,
                                  repeat=args.repeat, memory_mib=args.memory_mib)
    except (CheckError, fc.CodecError, MemoryError, OSError) as exc:
        parser.exit(1, f"synthetic check failed: {exc}\n")
    print(json.dumps({"fixture": "synthetic", "codec": args.method, "seed": 17,
                      "runs": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
