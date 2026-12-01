"""The tor and grzip stages (and tor inside 4x4): their method strings, the plan, the refusal
without gitfurl's native decoder module, and, when that module is built, the stages' wiring on
the committed fixtures (tests/fixtures/tor_grzip: synthetic streams with the size and SHA-256
of what each decodes to), an extraction, and damaged or cut streams.

With GITFURL_TOR_GRZIP_VECTORS naming a vectors folder (its manifest.json lists each stream,
its method and its input's size and SHA-256; see docs/testing.md), the vector test decodes
every stream listed there through the stages and compares; decoded bytes are only
checksummed, never written. Otherwise it is skipped.
"""

from __future__ import annotations

import collections
import hashlib
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    import farc_writer
    from farc_writer import F, make_archive
except ImportError:  # run from the repository root
    from tests import farc_writer
    from tests.farc_writer import F, make_archive

from gitfurl import extract, farc
from gitfurl import farc_codecs as fc
from gitfurl.farc_codecs import CodecError, StartError

FIXTURES = Path(__file__).with_name("fixtures") / "tor_grzip"
INDEX = json.loads((FIXTURES / "index.json").read_text())["streams"]
TEXT = (FIXTURES / "st4_1000_text.txt").read_bytes()
TOR = fc.tor_native()
GRZIP = fc.grzip_native()
VECTORS = os.environ.get("GITFURL_TOR_GRZIP_VECTORS")
MiB = 1 << 20


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


class MethodStrings(unittest.TestCase):
    def test_real_strings_are_supported(self):
        cases = {
            "rep:96mb:256+4x4:tor:3:8mb": ("rep+4x4", 8 * MiB),
            "rep:96mb+4x4:tor:16mb:c3": ("rep+4x4", 16 * MiB),
            "4x4:tor:3:8mb": ("4x4", 8 * MiB),
            "tor:16mb:c3": ("tor", 16 * MiB),
            "tor:3:8mb": ("tor", 8 * MiB),
            "grzip:8mb:m1:l32:h15": ("grzip", 0),
            "grzip": ("grzip", 0),
            "tor": ("tor", 16 * MiB),
        }
        for text, (kind, size) in cases.items():
            m = farc.parse_method(text)
            self.assertTrue(m.supported, text)
            self.assertEqual(m.kind, kind, text)
            last = m.stages[-1]
            self.assertEqual(last.size, size, text)
            if last.name == "4x4":
                self.assertEqual(last.inner, "tor")
                self.assertIsNone(last.lzma)

    def test_presets_and_fields_left_to_right(self):
        size = lambda t: farc.parse_method(t).stages[0].size  # noqa: E731
        self.assertEqual(size("tor:8mb:3"), 4 * MiB)  # the preset replaces the buffer
        self.assertEqual(size("tor:3:8mb"), 8 * MiB)
        self.assertEqual(size("tor:1"), 1 * MiB)
        self.assertEqual(size("tor:24"), 16 * MiB)  # 24 is no preset: a buffer of 2^24
        self.assertEqual(size("tor:b1mb"), 1 * MiB)
        self.assertEqual(size("tor:5:1kb"), 32 << 10)  # raised to 32 KiB, as the encoder does
        self.assertEqual(size("tor:100000b"), 102400)  # rounded up to 4 KiB
        self.assertEqual(size("tor:10:64mb:h64mb:c2"), 64 * MiB)
        self.assertEqual(size("tor:16:c1"), 128 * MiB)
        self.assertEqual(size("tor:8mq"), 8 * MiB)  # only the first unit letter counts
        for t in ("tor:7:ah1mb:al4:fb32:p2:x1:s1:u2:t0:l8", "tor:=5", "tor:c=3"):
            self.assertTrue(farc.parse_method(t).supported, t)

    def test_grzip_fields(self):
        for t in ("grzip:m2", "grzip:m3:s", "grzip:m4:a:d", "grzip:p", "grzip:l", "grzip:64kb",
                  "grzip:b1mb", "grzip:24", "grzip:m1:l8:h10:t2:i1", "grzip:h24"):
            self.assertTrue(farc.parse_method(t).supported, t)

    def test_unsupported_stays_other_and_shows_no_text(self):
        for t in ("tor:0", "tor:c0", "tor:5:c5", "tor:zz", "tor:c", "tor:b", "tor::3",
                  "tor:2gb", "grzip:m5", "grzip:m0", "grzip:mx", "grzip:h25", "grzip:q",
                  "4x4:tor:0", "4x4:grzip", "4x4:tor:c9"):
            m = farc.parse_method(t)
            self.assertFalse(m.supported, t)
            self.assertNotIn(t, m.reason)
            self.assertEqual(m.kind, farc.KIND_OTHER)

    def test_lzma_inside_4x4_is_unchanged(self):
        m = farc.parse_method("4x4:lzma:8mb")
        self.assertEqual(m.stages[0].inner, "lzma")
        self.assertEqual(m.stages[0].lzma["dict_size"], 8 * MiB)

    def test_the_plan(self):
        plans = fc.stage_plan(farc.parse_method("rep:96mb+4x4:tor:16mb:c3"), 10 * MiB)
        self.assertEqual(plans[1].budget, 16 * MiB)
        self.assertEqual(plans[1].memory, fc.tor_memory(16 * MiB))
        (p,) = fc.stage_plan(farc.parse_method("tor:16mb:c3"), 1000)
        self.assertEqual(p.budget, 1000)  # the window never needs more than the output
        (p,) = fc.stage_plan(farc.parse_method("grzip"), 1000)
        self.assertEqual(p.memory, fc.GRZIP_MEMORY)
        self.assertLess(fc.GRZIP_MEMORY, 256 * MiB)


class WithoutTheModule(unittest.TestCase):
    def test_refused_before_anything_is_read(self):
        with mock.patch.object(fc, "_codecs", None):
            for t, name in (("tor:3:8mb", "tor"), ("4x4:tor:3:8mb", "tor"),
                            ("grzip", "grzip")):
                m = farc.parse_method(t)
                self.assertEqual(fc.native_missing(m), fc.NATIVE_MISSING.format(name))
                with self.assertRaises(StartError) as cm:
                    fc.open_chain(m, -1, 0, 10, 10, MiB, lambda: None)
                self.assertIn(f"the {name} stage needs", str(cm.exception))
            self.assertIsNone(fc.native_missing(farc.parse_method("4x4:lzma")))


def _stage(test, method: str, data: bytes, out_size: int, chunk: int = MiB, stop=None):
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    path = Path(tmp.name) / "blk"
    path.write_bytes(b"pad" + data)
    fd = os.open(path, os.O_RDONLY)
    test.addCleanup(os.close, fd)
    return fc.open_chain(farc.parse_method(method), fd, 3, len(data), out_size, chunk,
                         stop or (lambda: None))


def _drain(reader, n: int = MiB) -> bytes:
    out = bytearray()
    while piece := reader.read(n):
        out += piece
    return bytes(out)


@unittest.skipUnless(TOR and GRZIP, "gitfurl's native decoder module is not built")
class Fixtures(unittest.TestCase):
    def test_every_fixture_through_its_stage(self):
        for e in INDEX:
            data = fixture(e["file"])
            for chunk in (MiB, 777):
                out = _drain(_stage(self, e["method"], data, e["size"], chunk), 1000)
                self.assertEqual(len(out), e["size"], e["file"])
                self.assertEqual(hashlib.sha256(out).hexdigest(), e["sha256"], e["file"])

    def test_text_fixtures_match_the_text(self):
        for e in INDEX:
            if e["file"].startswith("st4_1000_text"):
                out = _drain(_stage(self, e["method"], fixture(e["file"]), len(TEXT)))
                self.assertEqual(out, TEXT, e["file"])

    def test_a_limit_ends_the_output(self):
        for name in ("table16_mixed_120k__tor_7_64mb_h64mb.cmp", "runs_50k__4x4_tor_3_8mb.cmp",
                     "rep_100k__grzip_64kb_m1.cmp"):
            e = next(x for x in INDEX if x["file"] == name)
            data = fixture(name)
            whole = _drain(_stage(self, e["method"], data, e["size"]))
            # the files hold fewer bytes than the stream: the output ends there
            for cut in (1, 4097, e["size"] - 3):
                out = _drain(_stage(self, e["method"], data, cut), 1000)
                self.assertEqual(out, whole[:cut], name)

    def test_stop_is_seen(self):
        class Stopped(Exception):
            pass

        calls = []

        def stop():
            calls.append(1)
            if len(calls) > 3:
                raise Stopped

        e = next(x for x in INDEX if x["file"] == "runs_50k__4x4_tor_16mb_c3.cmp")
        with self.assertRaises(Stopped):
            _drain(_stage(self, e["method"], fixture(e["file"]), e["size"], 64, stop), 64)

    def test_4x4_piece_checks(self):
        data = bytearray(fixture("st4_1000_text__4x4_tor_3_8mb.cmp"))
        size = int.from_bytes(data[4:8], "little")
        self.assertEqual(size, len(TEXT))
        for bad, text in ((size - 1, "more data"), (size + 1, "less data")):
            d = bytearray(data)
            d[4:8] = bad.to_bytes(4, "little")
            with self.assertRaises(CodecError) as cm:
                _drain(_stage(self, "4x4:tor:3:8mb", bytes(d), 2 * size))
            self.assertIn(text, str(cm.exception))
        # a payload longer than the stream it holds (the files would hold more than this
        # piece, so the piece is decoded to its end)
        d = bytearray(data) + b"\0"
        d[8:12] = (int.from_bytes(d[8:12], "little") + 1).to_bytes(4, "little")
        with self.assertRaises(CodecError) as cm:
            _drain(_stage(self, "4x4:tor:3:8mb", bytes(d), 2 * size))
        self.assertIn("data after the end", str(cm.exception))

    def test_damaged_and_cut_streams_fail_cleanly(self):
        """A few thousand mutations of the small fixtures, bounded in time: each gives its
        output or a CodecError, nothing else, and never more than the block holds."""
        rnd = random.Random(20261130)
        cases = [e for e in INDEX if os.path.getsize(FIXTURES / e["file"]) < 2000]
        deadline = time.monotonic() + 60
        done = 0
        while done < 3000 and time.monotonic() < deadline:
            e = cases[done % len(cases)]
            d = bytearray(fixture(e["file"]))
            how = rnd.randrange(4)
            if how == 0 and d:
                for _ in range(rnd.randint(1, 4)):
                    d[rnd.randrange(len(d))] ^= 1 << rnd.randrange(8)
            elif how == 1 and d:
                d[rnd.randrange(len(d))] = rnd.randrange(256)
            elif how == 2:
                del d[rnd.randrange(len(d) + 1):]
            else:
                at = rnd.randrange(len(d) + 1)
                d[at:at] = bytes(rnd.randrange(256) for _ in range(rnd.randint(1, 8)))
            try:
                out = _drain(_stage(self, e["method"], bytes(d), e["size"]))
            except CodecError:
                pass
            else:
                self.assertLessEqual(len(out), e["size"])
            done += 1
        self.assertGreater(done, 500)

    def test_an_extraction(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        src = base / "src"
        src.mkdir()
        setup = src / "setup.exe"
        setup.write_bytes(b"MZ" + b"\0" * 100)
        prefix = base / "data" / "gitfurl" / "prefixes" / "p1"
        (prefix / "drive_c").mkdir(parents=True)
        streams = {e["method"]: fixture(e["file"]) for e in INDEX
                   if e["file"].startswith("st4_1000_text")}

        def enc(data, st):
            self.assertEqual(data, TEXT)
            return streams[st]

        methods = ["tor:3:8mb", "tor:5", "4x4:tor:3:8mb", "grzip:8mb:m1:l32:h15"]
        with mock.patch.dict(farc_writer.ENCODERS, {"tor": enc, "4x4": enc, "grzip": enc}):
            blocks = [(m, [F(f"f{i}.txt", TEXT)]) for i, m in enumerate(methods)]
            (src / "a.arc").write_bytes(make_archive(blocks))
        with mock.patch.dict("os.environ", {"XDG_DATA_HOME": str(base / "data"),
                                            "HOME": str(base)}):
            plan = extract.plan_extract(setup, "p1")
            text = "\n".join(plan.describe())
            for m in methods:
                self.assertNotIn(m, text)
            res = extract.extract(plan)
        self.assertTrue(res.ok, res.lines())
        dest = prefix / "drive_c" / "Games" / "p1"
        for i in range(len(methods)):
            self.assertEqual((dest / f"f{i}.txt").read_bytes(), TEXT)


_CHILD = """
import os, resource, sys, time
from gitfurl import farc, farc_codecs as fc
method, size = sys.argv[1], int(sys.argv[2])
for path in sys.argv[3:]:
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    t = time.monotonic()
    fd = os.open(path, os.O_RDONLY)
    try:
        r = fc.open_chain(farc.parse_method(method), fd, 0, os.path.getsize(path), size,
                          1 << 20, lambda: None)
        n = 0
        while p := r.read(1 << 20):
            n += len(p)
        res = f"ok {n}"
    except fc.CodecError as e:
        res = f"error {e}"
    finally:
        os.close(fd)
    grow = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before
    print(f"{grow} {time.monotonic() - t:.3f} {res}", flush=True)
"""


def _grz_header(orig: int, mode: int, f8: int, f12: int, plen: int) -> bytes:
    return b"".join(v.to_bytes(4, "little", signed=True) for v in (orig, mode, f8, f12, plen, 0, 0))


def _pack_bits(bits: str) -> bytes:
    """Bits in stream order, the first in bit 0 of the first byte."""
    return int(bits[::-1] or "0", 2).to_bytes((len(bits) + 7) // 8, "little")


@unittest.skipUnless(TOR and GRZIP, "gitfurl's native decoder module is not built")
class HostileStreams(unittest.TestCase):
    """Streams built to hang or to cost much memory, each decoded through its stage in a child
    process that is killed after a timeout (a native decoder cannot be interrupted). The child
    reports, per stream, its peak RSS growth in KiB, the seconds taken and the outcome."""

    TIMEOUT = 20

    def _run(self, method: str, size: int,
             streams: list[bytes]) -> list[tuple[int, float, str]]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        paths = []
        for i, data in enumerate(streams):
            p = Path(tmp.name) / f"s{i}"
            p.write_bytes(data)
            paths.append(str(p))
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
        try:
            done = subprocess.run([sys.executable, "-c", _CHILD, method, str(size), *paths],
                                  capture_output=True, text=True, env=env,
                                  timeout=self.TIMEOUT)
        except subprocess.TimeoutExpired:  # subprocess.run kills its own child
            self.fail(f"{method}: no result within {self.TIMEOUT} s")
        self.assertEqual(done.returncode, 0, done.stderr)
        rows = [line.split(" ", 2) for line in done.stdout.splitlines()]
        self.assertEqual(len(rows), len(streams))
        return [(int(kib), float(secs), res) for kib, secs, res in rows]

    def test_lzp_minimum_length_zero(self):
        u = bytes([0, 0, 0, 0, 0, 0xF2, 0x0D, 0xF2, 0x0E])
        ((_, _, res),) = self._run("grzip", 6, [_grz_header(6, -1, 15 << 8, 0, len(u)) + u])
        self.assertTrue(res.startswith("error"), res)

    def test_many_tiny_lzp_blocks_with_big_hash_tables(self):
        block = _grz_header(5, -1, 32 << 16 | 24 << 8, 0, 5) + b"abcde"
        ((grow_kib, secs, res),) = self._run("grzip", 5 * 3000, [block * 3000])
        self.assertEqual(res, f"ok {5 * 3000}")
        # a 2^24-entry table would be 64 MiB, zeroed for every block
        self.assertLess(grow_kib, 16 * 1024)
        self.assertLess(secs, 5)

    def test_tor_coder3_stream_of_only_eobs(self):
        # EOB (010101100 in the starting tree) with m = 000, a million times
        data = bytes([3, 4]) + (8 << 20).to_bytes(4, "little") \
            + _pack_bits("010101100000" * 2) * (1 << 19)
        ((_, secs, res),) = self._run("tor:3:8mb", 1000, [data])
        self.assertIn("too many Huffman rebuilds", res)
        self.assertLess(secs, 5)

    def test_tor_coder3_random_bits(self):
        # the code is built from counters, so it is always complete (never oversubscribed);
        # random bits after a coder-3 header decode or fail, within the time
        rnd = random.Random(31)
        head = bytes([3, 4]) + (1 << 20).to_bytes(4, "little")
        streams = [head + rnd.randbytes(4000) for _ in range(100)]
        for _, _, res in self._run("tor:3:1mb", 1 << 16, streams):
            self.assertTrue(res.startswith("error") or int(res.split()[1]) <= 1 << 16, res)

    def test_grzip_trailing_data(self):
        data = _grz_header(3, -1, 0, 0, 3) + b"abc" + b"junk!"
        # the files end with the block: the bytes after it are never read
        ((_, _, whole),) = self._run("grzip", 3, [data])
        self.assertEqual(whole, "ok 3")
        ((_, _, more),) = self._run("grzip", 8, [data])
        self.assertTrue(more.startswith("error"), more)


@unittest.skipUnless(VECTORS, "GITFURL_TOR_GRZIP_VECTORS is not set")
@unittest.skipUnless(TOR and GRZIP, "gitfurl's native decoder module is not built")
class Vectors(unittest.TestCase):
    """GITFURL_TOR_GRZIP_VECTORS names a folder holding manifest.json ("vectors": each with its
    stream `file`, `method`, `input_size` and `input_sha256`) and the streams."""

    def test_every_vector(self):
        root = Path(VECTORS)
        vectors = json.loads((root / "manifest.json").read_text())["vectors"]
        passed, total = collections.Counter(), collections.Counter()
        failed = []
        for v in vectors:
            kind = v["method"].split(":")[0]
            total[kind] += 1
            data = (root / v["file"]).read_bytes()
            try:
                out = _drain(_stage(self, v["method"], data, v["input_size"]))
            except CodecError as exc:
                failed.append((v["file"], str(exc)))
                continue
            if len(out) == v["input_size"] \
                    and hashlib.sha256(out).hexdigest() == v["input_sha256"]:
                passed[kind] += 1
            else:
                failed.append((v["file"], f"{len(out)} bytes, a different SHA-256"))
        print(f"\ntor/grzip vectors: {sum(passed.values())} of {len(vectors)} passed "
              f"({', '.join(f'{k} {passed[k]}/{total[k]}' for k in sorted(total))})")
        self.assertEqual(failed, [])


if __name__ == "__main__":
    unittest.main()
