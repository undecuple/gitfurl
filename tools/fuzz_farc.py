"""Bounded FreeArc fuzz targets; deterministic smoke mode or optional Atheris coverage mode.

Run from the repository with PYTHONPATH=src:tests. No user archives are needed.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
from pathlib import Path

INPUT_CAP = 16 << 10
INDEX_CAP = 64 << 10
OUTPUT_CAP = 64 << 10
WINDOW_CAP = 64 << 10
CHUNK = 4096
TARGETS = ("index", "directory", "footer", "rolz", "rolz-packet")


def archive_target(farc, data):
    """Exercise the normal read-only reader without writing archives to the filesystem."""
    fd = os.memfd_create("gitfurl-fuzz", os.MFD_CLOEXEC)
    try:
        with os.fdopen(fd, "wb", closefd=False) as stream:
            stream.write(data)
        try:
            arc = farc.read_fd(fd, Path("synthetic"), index_limit=INDEX_CAP)
        except farc.FarcError:
            return "refused"
        farc.summarise(arc)
        return "accepted"
    finally:
        os.close(fd)


def rolz_target(rolz, codecs, data):
    """Exercise both implementations when installed, comparing output and refusal behavior."""
    def read(off, n):
        assert 0 <= off and 0 <= n and off + n <= len(data), "decoder read outside input"
        return data[off:off + n]

    def collect(pieces, error):
        out = bytearray()
        try:
            for piece in pieces:
                assert 0 < len(piece) <= CHUNK, "invalid output chunk"
                out.extend(piece)
                assert len(out) <= OUTPUT_CAP, "decoder exceeded output limit"
        except error:
            return "refused", bytes(out)
        return "accepted", bytes(out)

    reference = collect(rolz.decode_block(read, len(data), WINDOW_CAP, None, CHUNK,
                                          OUTPUT_CAP), rolz.RolzError)
    if codecs.rolz_native():
        native = codecs._codecs
        actual = collect(native.rolz_block(read, len(data), WINDOW_CAP, CHUNK, OUTPUT_CAP),
                         native.RolzError)
        assert actual == reference, "Python/native ROLZ output or refusal mismatch"
    return reference[0]


def fixture_blocks(writer):
    return [("storing", [writer.F("a", b"abc"), writer.F("b", b"hello")])]


def make_target(name):
    # Imports happen here, inside Atheris's instrument_imports context in coverage mode.
    from gitfurl import farc, farc_rolz
    from gitfurl import farc_codecs as fc

    if name not in TARGETS:
        raise ValueError("unknown target")
    if name in ("directory", "footer"):
        import farc_writer
    if name == "rolz-packet":
        import rolz_writer

    def target(data):
        if len(data) > INPUT_CAP:
            return "skipped"
        if name == "index":
            return archive_target(farc, data)
        if name == "directory":
            return archive_target(farc, farc_writer.make_archive(fixture_blocks(farc_writer), dir_raw=data))
        if name == "footer":
            return archive_target(farc, farc_writer.make_archive(fixture_blocks(farc_writer), footer_raw=data))
        if name == "rolz-packet":
            # Keep the packet and container checksums valid to reach the inner coder.
            data = rolz_writer.record(rolz_writer.container([(0, rolz_writer.packet(data))]))
        return rolz_target(farc_rolz, fc, data)

    return target


def seeds(name):
    """Small synthetic seeds, generated only on request and never from user files."""
    if name in ("index", "directory", "footer"):
        import farc_writer as w
        blocks = fixture_blocks(w)
        if name == "index":
            return [b"", w.make_archive(blocks), w.make_archive(blocks, index="lzma:1mb"),
                    w.make_archive(blocks, bad_desc_crc=True),
                    w.make_archive(blocks, sfx=b"MZ" + b"\0" * 32)]
        if name == "directory":
            return [b"", b"\0\0", w.encode_dir(blocks, ("",), [8], [8])]
        from gitfurl import farc
        whole = w.make_archive(blocks)
        at, _, _, _, comp, _ = farc._footer_descriptor(whole)
        return [b"", b"\0", whole[at - comp:at], w.varint(100_000)]
    if name == "rolz":
        import rolz_writer as w
        record = w.stored_file(b"abc" * 100)
        return [b"", record, record + record, record[:-1]]
    import rolz_writer as w
    directory = w.directory(1024, 0, 0)
    ops, _ = w.lz_ops(w.literals(directory), len(directory))
    return [b"", w.encode(ops), b"\0" * 8, b"\xff" * 8]


def mutated_cases(corpus, count, seed):
    rng = random.Random(seed)
    yield from corpus
    for _ in range(count):
        data = bytearray(rng.choice(corpus))
        op = rng.randrange(4)
        if op == 0 and data:
            for _ in range(rng.randint(1, 4)):
                at = rng.randrange(len(data))
                data[at] ^= 1 << rng.randrange(8)
        elif op == 1:
            del data[rng.randrange(len(data) + 1):]
        elif op == 2:
            at = rng.randrange(len(data) + 1)
            data[at:at] = rng.randbytes(rng.randint(1, 16))
        else:
            data = bytearray(rng.randbytes(rng.randint(0, 256)))
        yield bytes(data[:INPUT_CAP])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=TARGETS, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--smoke", type=int, metavar="MUTATIONS")
    mode.add_argument("--seed-dir", type=Path, metavar="NEW_DIR")
    parser.add_argument("--seed", type=int, default=17)
    args, remaining = parser.parse_known_args(argv)
    if args.smoke is not None:
        if remaining or not 0 <= args.smoke <= 10_000:
            parser.error("smoke mode accepts 0-10000 mutations and no fuzzer flags")
        callback = make_target(args.target)
        results = {"accepted": 0, "refused": 0, "skipped": 0}
        for data in mutated_cases(seeds(args.target), args.smoke, args.seed):
            results[callback(data)] += 1
        print(json.dumps({"target": args.target, "seed": args.seed, **results}))
        return 0
    if args.seed_dir is not None:
        if remaining:
            parser.error("seed generation accepts no fuzzer flags")
        corpus = seeds(args.target)
        args.seed_dir.mkdir(mode=0o700)  # refuse an existing directory; never overwrite files
        for i, data in enumerate(corpus):
            (args.seed_dir / f"seed-{i}").write_bytes(data)
        return 0
    try:
        import atheris  # optional development-only dependency
    except ImportError:
        parser.error("coverage mode needs Atheris; use --smoke without it")
    with atheris.instrument_imports():
        callback = make_target(args.target)
    atheris.instrument_func(archive_target)
    atheris.instrument_func(rolz_target)
    atheris.instrument_func(callback)
    atheris.Setup([sys.argv[0], *remaining, f"-max_len={INPUT_CAP}"], callback)
    atheris.Fuzz()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
