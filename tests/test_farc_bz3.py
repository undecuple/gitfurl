"""The bz3 stage (bzip3's file format): its method strings, the plan and its memory cap, the
refusal without gitfurl's native decoder module, and, when that module is built, the stage on
the committed fixtures (tests/fixtures/bz3: synthetic streams made with bzip3's own library,
with the size and SHA-256 of what each decodes to), the test writer's stored small-block
streams (tests/farc_writer.py) alone and after srep, FreeArc's flag byte, output limits, Stop,
damaged or cut streams, and an extraction. Nothing here runs a bzip3 program.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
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

from gitfurl import extract, farc, route
from gitfurl import farc_codecs as fc
from gitfurl.farc_codecs import CodecError, StartError

FIXTURES = Path(__file__).with_name("fixtures") / "bz3"
INDEX = json.loads((FIXTURES / "index.json").read_text())["streams"]
BZ3 = fc.bz3_native()
KiB, MiB, GiB = 1 << 10, 1 << 20, 1 << 30


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def entry(name: str) -> dict:
    return next(e for e in INDEX if e["file"] == name)


def text(n: int, seed: int = 5) -> bytes:
    rnd = random.Random(seed)
    words = [b"north ", b"south ", b"east ", b"west\n", b"up ", b"down, "]
    out = bytearray()
    while len(out) < n:
        out += rnd.choice(words)
    return bytes(out[:n])


class MethodStrings(unittest.TestCase):
    def test_supported_strings(self):
        for t, kind in (("bz3", "bz3"), ("bz3:b64:j4", "bz3"), ("bz3:16", "bz3"),
                        ("srep+bz3", "srep+bz3"), ("srep:m3f+bz3", "srep+bz3"),
                        ("exe+delta+bz3", "exe+delta+bz3"), ("bz3+lzma", "bz3+lzma")):
            m = farc.parse_method(t)
            self.assertTrue(m.supported, t)
            self.assertEqual(m.kind, kind, t)

    def test_unsupported_settings_show_no_text(self):
        for t in ("bz3:", "bz3:b=64", "bz3:-j", "bz3:b64:"):
            m = farc.parse_method(t)
            self.assertFalse(m.supported, t)
            self.assertEqual(m.kind, farc.KIND_OTHER)
            self.assertEqual(m.reason, "bz3 settings gitfurl does not understand")
        # another program's name is not this stage
        self.assertFalse(farc.parse_method("bzip3x").supported)


class Plan(unittest.TestCase):
    def test_alone_the_cap_follows_the_files(self):
        (p,) = fc.stage_plan(farc.parse_method("bz3"), 1000)
        self.assertEqual(p.budget, fc.BZ3_MIN_BLOCK)  # the format's smallest block
        self.assertEqual(p.memory, fc.bz3_memory(fc.BZ3_MIN_BLOCK))
        (p,) = fc.stage_plan(farc.parse_method("bz3"), 20 * MiB)
        self.assertEqual(p.budget, 20 * MiB)
        (p,) = fc.stage_plan(farc.parse_method("bz3"), 10 * GiB)
        self.assertEqual(p.budget, fc.BZ3_MAX_BLOCK)

    def test_after_srep_the_cap_is_the_format_s_largest_block(self):
        srep, bz3 = fc.stage_plan(farc.parse_method("srep+bz3"), 1000)
        self.assertIsNone(bz3.limit)
        self.assertEqual(bz3.budget, fc.BZ3_MAX_BLOCK)
        self.assertEqual(bz3.memory, fc.bz3_memory(fc.BZ3_MAX_BLOCK))
        # block size times bzip3's working factor (about 7), plus its tables
        self.assertGreater(bz3.memory, 7 * fc.BZ3_MAX_BLOCK)
        self.assertLess(bz3.memory, 7.2 * fc.BZ3_MAX_BLOCK)
        self.assertEqual(fc.chain_memory(farc.parse_method("srep+bz3"), 1000, MiB),
                         srep.memory + bz3.memory + 3 * MiB)

    @unittest.skipUnless(BZ3, "gitfurl's native decoder module is not built")
    def test_the_estimate_matches_the_module(self):
        from gitfurl import _codecs
        for b in (fc.BZ3_MIN_BLOCK, 16 * MiB, fc.BZ3_MAX_BLOCK):
            self.assertEqual(fc.bz3_memory(b), _codecs.bz3_memory_for(b))
        self.assertEqual((_codecs.BZ3_MIN_BLOCK, _codecs.BZ3_MAX_BLOCK),
                         (fc.BZ3_MIN_BLOCK, fc.BZ3_MAX_BLOCK))
        self.assertEqual(_codecs.BZ3_VERSION, "1.5.5")


class Texts(unittest.TestCase):
    def test_the_plan_and_route_texts_list_bz3(self):
        self.assertIn(" bz3", route.METHODS_TEXT)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        src = base / "src"
        src.mkdir()
        (src / "setup.exe").write_bytes(b"MZ" + b"\0" * 100)
        (src / "a.arc").write_bytes(make_archive([("bz3", [F("a.txt", b"abc")])]))
        (base / "data" / "gitfurl" / "prefixes" / "p1" / "drive_c").mkdir(parents=True)
        with mock.patch.dict("os.environ", {"XDG_DATA_HOME": str(base / "data"),
                                            "HOME": str(base)}):
            if BZ3:
                text_ = "\n".join(extract.plan_extract(src / "setup.exe", "p1").describe())
                self.assertIn("grzip, bz3, precomp and mpz", text_)
            else:
                with self.assertRaises(extract.ExtractRefused) as cm:
                    extract.plan_extract(src / "setup.exe", "p1")
                self.assertIn("the bz3 stage needs", str(cm.exception))


class WithoutTheModule(unittest.TestCase):
    def test_refused_before_anything_is_read(self):
        with mock.patch.object(fc, "_codecs", None):
            for t in ("bz3", "srep+bz3"):
                m = farc.parse_method(t)
                self.assertEqual(fc.native_missing(m), fc.NATIVE_MISSING.format("bz3"))
                with self.assertRaises(StartError) as cm:
                    fc.open_chain(m, -1, 0, 10, 10, MiB, lambda: None)
                self.assertIn("the bz3 stage needs", str(cm.exception))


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


@unittest.skipUnless(BZ3, "gitfurl's native decoder module is not built")
class Fixtures(unittest.TestCase):
    def test_every_fixture_through_the_stage(self):
        for e in INDEX:
            data = fixture(e["file"])
            for chunk in (MiB, 777):
                out = _drain(_stage(self, "bz3", data, e["size"], chunk), 1000)
                self.assertEqual(len(out), e["size"], e["file"])
                self.assertEqual(hashlib.sha256(out).hexdigest(), e["sha256"], e["file"])
            # after srep the plan does not know the output's size
            from gitfurl import _codecs
            out = _codecs.bz3_decode(data, fc.BZ3_MAX_BLOCK, 1 << 40)
            self.assertEqual(hashlib.sha256(out).hexdigest(), e["sha256"], e["file"])

    def test_the_zeros_fixture_is_zeros(self):
        e = entry("zeros_300k.cmp")
        self.assertEqual(_drain(_stage(self, "bz3", fixture(e["file"]), e["size"])),
                         bytes(e["size"]))

    def test_freearc_s_flag_byte(self):
        e = entry("text_200k.cmp")
        data = fixture(e["file"])
        out = _drain(_stage(self, "bz3", b"\x01" + data, e["size"]))
        self.assertEqual(hashlib.sha256(out).hexdigest(), e["sha256"])
        # 0x00: the data was kept as it is
        raw = text(5000)
        self.assertEqual(_drain(_stage(self, "bz3", b"\x00" + raw, len(raw), 333)), raw)

    def test_a_limit_ends_the_output(self):
        e = entry("text_200k.cmp")
        data = fixture(e["file"])
        whole = _drain(_stage(self, "bz3", data, e["size"]))
        for cut in (1, 4097, 65 * KiB, 65 * KiB + 1, e["size"] - 3):
            out = _drain(_stage(self, "bz3", data, cut), 1000)
            self.assertEqual(out, whole[:cut])

    def test_a_block_larger_than_the_files_is_refused(self):
        # 128 KiB blocks; files of 70 KiB make the cap 70 KiB
        e = entry("repeats_400k.cmp")
        with self.assertRaises(CodecError) as cm:
            _drain(_stage(self, "bz3", fixture(e["file"]), 70 * KiB))
        self.assertIn("larger than the files it holds", str(cm.exception))

    def test_stop_is_seen(self):
        class Stopped(Exception):
            pass

        calls = []

        def stop():
            calls.append(1)
            if len(calls) > 3:
                raise Stopped

        e = entry("text_200k.cmp")
        with self.assertRaises(Stopped):
            _drain(_stage(self, "bz3", fixture(e["file"]), e["size"], 64, stop), 64)

    def test_refusals(self):
        e = entry("text_200k.cmp")
        data = fixture(e["file"])
        cases = {
            b"": "the data is empty",
            data[:5]: "ended inside its header",
            b"\x01" + data[:5]: "ended inside its header",
            b"BZ3v2" + data[5:]: "not bz3 data",
            data[:9] + (0).to_bytes(4, "little") + data[13:]: "bad bz3 block header",
            data[:12]: "ended inside a block header",
            data[:100]: "ended inside a block",
            data + b"\0": "ended inside a block header",
            data[:5] + (64 * KiB).to_bytes(4, "little") + data[9:]: "block size out of range",
        }
        for d, words in cases.items():
            with self.assertRaises(CodecError, msg=words) as cm:
                _drain(_stage(self, "bz3", d, 1 << 30))
            self.assertIn(words, str(cm.exception))
            self.assertTrue(str(cm.exception).startswith("bz3 stage: "))

    def test_a_frame_format_stream_is_refused(self):
        e = entry("text_200k.cmp")
        data = fixture(e["file"])
        frame = data[:9] + (4).to_bytes(4, "little") + data[9:]  # bz3_compress's block count
        with self.assertRaises(CodecError):
            _drain(_stage(self, "bz3", frame, 1 << 30))

    def test_damaged_and_cut_streams_fail_cleanly(self):
        """A thousand mutations of the fixtures, bounded in time: each gives its output or a
        CodecError, nothing else, and never more than the stream holds."""
        rnd = random.Random(20261201)
        cases = [e for e in INDEX if e["size"]]
        deadline = time.monotonic() + 60
        done = 0
        while done < 1000 and time.monotonic() < deadline:
            e = cases[done % len(cases)]
            d = bytearray(fixture(e["file"]))
            how = rnd.randrange(4)
            if how == 0:
                for _ in range(rnd.randint(1, 4)):
                    d[rnd.randrange(len(d))] ^= 1 << rnd.randrange(8)
            elif how == 1:
                d[rnd.randrange(len(d))] = rnd.randrange(256)
            elif how == 2:
                del d[rnd.randrange(len(d) + 1):]
            else:
                at = rnd.randrange(len(d) + 1)
                d[at:at] = bytes(rnd.randrange(256) for _ in range(rnd.randint(1, 8)))
            try:
                out = _drain(_stage(self, "bz3", bytes(d), 1 << 30))
            except CodecError:
                pass
            else:
                self.assertLessEqual(len(out), e["size"])
            done += 1
        self.assertGreater(done, 200)


@unittest.skipUnless(BZ3, "gitfurl's native decoder module is not built")
class WriterStreams(unittest.TestCase):
    """The test writer's streams: bzip3's file format with stored small blocks."""

    def test_round_trips(self):
        for data in (b"", b"x", text(63), text(64), text(10_000), os.urandom(3000)):
            s = farc_writer.bz3_stream(data)
            self.assertEqual(_drain(_stage(self, "bz3", s, len(data), 100)), data)

    def test_a_checksum_mismatch_is_refused(self):
        s = bytearray(farc_writer.bz3_stream(text(1000)))
        s[-1] ^= 0x20
        with self.assertRaises(CodecError) as cm:
            _drain(_stage(self, "bz3", bytes(s), 1000))
        self.assertIn("checksum does not match", str(cm.exception))

    def test_chained_after_srep(self):
        data = text(150_000) + text(150_000)  # long repeats for srep
        for method in ("srep+bz3", "srep:m3f+bz3", "srep:m1o+bz3", "exe+delta+bz3"):
            packed = farc_writer.pack(method, data)
            self.assertTrue(packed.startswith(b"BZ3v1"), method)
            self.assertEqual(_drain(_stage(self, method, packed, len(data))), data, method)


@unittest.skipUnless(BZ3, "gitfurl's native decoder module is not built")
class Extraction(unittest.TestCase):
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
        zeros = bytes(entry("zeros_300k.cmp")["size"])
        repeated = text(120_000) * 2
        real = fixture("zeros_300k.cmp")

        def enc(data, st):  # the zeros block gets bzip3's own compressed stream
            return real if data == zeros else farc_writer.bz3_stream(data)

        blocks = [("bz3", [F("zeros.bin", zeros)]),
                  ("bz3:b16:j4", [F("a.txt", text(5000)), F("b.txt", text(70_000, 9))]),
                  ("srep+bz3", [F("rep.txt", repeated)])]
        with mock.patch.dict(farc_writer.ENCODERS, {"bz3": enc}):
            (src / "a.arc").write_bytes(make_archive(blocks))
        with mock.patch.dict("os.environ", {"XDG_DATA_HOME": str(base / "data"),
                                            "HOME": str(base)}):
            plan = extract.plan_extract(setup, "p1")
            self.assertNotIn("b16", "\n".join(plan.describe()))
            # srep+bz3: the bz3 cap is the format's largest block
            self.assertGreaterEqual(plan.memory, fc.bz3_memory(fc.BZ3_MAX_BLOCK))
            res = extract.extract(plan)
        self.assertTrue(res.ok, res.lines())
        dest = prefix / "drive_c" / "Games" / "p1"
        self.assertEqual((dest / "zeros.bin").read_bytes(), zeros)
        self.assertEqual((dest / "a.txt").read_bytes(), text(5000))
        self.assertEqual((dest / "b.txt").read_bytes(), text(70_000, 9))
        self.assertEqual((dest / "rep.txt").read_bytes(), repeated)


if __name__ == "__main__":
    unittest.main()
