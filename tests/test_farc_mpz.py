"""The mpz stage: its method string (read from farc's method table), the plan's memory and
note, the refusal without gitfurl's native module, and, when the module is built, the decoder
on streams from tests/mpz_writer.py (stored and literal-only modelled forms, written from the
specification), hand-built damaged streams, the stage itself, and a full extraction of an
archive with one mpz block per file, each file's CRC-32 checked.

The decoder's frame model (MP3 frames re-coded and rebuilt) is tested in Rust
(native/gitfurl-codecs/src/mpz/tests.rs, with a test encoder for synthetic frames) and by the
vector check in docs/testing.md.
"""

from __future__ import annotations

import random
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

try:
    import farc_writer
    import mpz_writer as mw
    from farc_writer import F, make_archive
except ImportError:  # run from the repository root
    from tests import farc_writer
    from tests import mpz_writer as mw
    from tests.farc_writer import F, make_archive

from gitfurl import extract, farc
from gitfurl import farc_codecs as fc
from gitfurl.farc_codecs import CodecError, StartError

NAME = next(iter(farc.MPZ_NAMES))  # the archive's text for the stage, from farc's table
NATIVE = fc.mpz_native()
MiB = 1 << 20


class Src:
    """read(n) over bytes, at most `step` bytes at a time."""

    def __init__(self, data: bytes, step: int = 1 << 16):
        self.data, self.at, self.step = data, 0, step

    def read(self, n: int) -> bytes:
        out = self.data[self.at:self.at + min(n, self.step)]
        self.at += len(out)
        return out


def drain(stage) -> bytes:
    out = bytearray()
    while piece := stage.read(1 << 16):
        out += piece
    return bytes(out)


class MethodStrings(unittest.TestCase):
    def test_the_table_holds_one_name(self):
        self.assertEqual(len(farc.MPZ_NAMES), 1)

    def test_accepted_alone_and_as_the_first_method(self):
        m = farc.parse_method(NAME)
        self.assertTrue(m.supported)
        self.assertEqual(m.kind, "mpz")
        m = farc.parse_method(f"{NAME}+lzma")
        self.assertTrue(m.supported)
        self.assertEqual(m.kind, "mpz+lzma")

    def test_refused_forms(self):
        for text, reason in ((f"{NAME}:x", "mpz settings"),
                             (f"lzma+{NAME}", "first method"),
                             (f"{NAME}+{NAME}", "first method")):
            m = farc.parse_method(text)
            self.assertFalse(m.supported, text)
            self.assertIn(reason, m.reason)


class Plan(unittest.TestCase):
    def test_memory_counts_the_stream_the_file_and_the_models(self):
        m = farc.parse_method(f"{NAME}+lzma")
        plans = fc.stage_plan(m, 5 * MiB)
        self.assertEqual(plans[0].stage.name, "mpz")
        self.assertEqual(plans[0].budget, 5 * MiB)
        self.assertEqual(plans[0].memory, fc.mpz_memory(5 * MiB))
        self.assertEqual(fc.mpz_memory(0), 4 * fc.MPZ_SLACK + fc.MPZ_MODEL_MEMORY)
        self.assertGreater(fc.chain_memory(m, 5 * MiB, extract.CHUNK), 4 * 5 * MiB)

    def test_the_plan_note(self):
        m = farc.parse_method(NAME)
        arc = farc.Archive(Path("a.arc"), 100, 0, False, [farc.DataBlock(m, 0, 10, 3 * MiB)], [])
        memory, notes = extract._budget([extract.ArchivePlan(Path("a.arc"), arc, [], [])])
        self.assertEqual(memory, fc.chain_memory(m, 3 * MiB, extract.CHUNK))
        note = next(n for n in notes if n.startswith("mpz: "))
        self.assertIn("ISO Layer III Huffman tables", note)
        self.assertIn(farc._size(fc.mpz_memory(3 * MiB)), note)


class Setup:
    """An installer folder with one archive, a prefix, and the environment for both."""

    def __init__(self, test: unittest.TestCase):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.src = self.base / "src"
        self.src.mkdir()
        self.setup = self.src / "setup.exe"
        self.setup.write_bytes(b"MZ" + b"\0" * 100)
        self.prefix = self.base / "data" / "gitfurl" / "prefixes" / "p1"
        (self.prefix / "drive_c").mkdir(parents=True)
        self.env = mock.patch.dict("os.environ", {"XDG_DATA_HOME": str(self.base / "data"),
                                                  "HOME": str(self.base)})

    def archive(self, blocks, encoder) -> None:
        """Write an archive of `blocks` [(method, files)]; `encoder(data)` gives the mpz
        stage's stream for a block's data."""
        with mock.patch.dict(farc_writer.ENCODERS, {NAME: lambda data, st: encoder(data)}):
            (self.src / "a.arc").write_bytes(make_archive(blocks))

    @property
    def dest(self) -> Path:
        return self.prefix / "drive_c" / "Games" / "p1"


class WithoutTheModule(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(fc, "_codecs", None)
        p.start()
        self.addCleanup(p.stop)

    def test_the_stage_refuses_with_a_plain_reason(self):
        self.assertFalse(fc.mpz_native())
        with self.assertRaises(StartError) as cm:
            fc.MpzStage(Src(b""), MiB, 10)
        self.assertEqual(str(cm.exception), fc.NATIVE_MISSING.format("mpz"))
        self.assertEqual(fc.native_missing(farc.parse_method(NAME)),
                         fc.NATIVE_MISSING.format("mpz"))

    def test_the_plan_is_refused_before_anything_is_written(self):
        s = Setup(self)
        s.archive([(NAME, [F("x.mp3", b"abc")])], mw.stored)
        with s.env, self.assertRaises(extract.ExtractRefused) as cm:
            extract.plan_extract(s.setup, "p1")
        self.assertIn(fc.NATIVE_MISSING.format("mpz"), str(cm.exception))
        self.assertFalse(any(s.prefix.rglob("*.mp3")))


@unittest.skipUnless(NATIVE, "gitfurl's native decoder module is not built")
class Decoder(unittest.TestCase):
    def test_writer_rate_tables_match_the_specification(self):
        self.assertEqual(mw.R28[:6], [127, 32768, 16912, 11650, 8886, 7281])
        self.assertEqual(mw.R250[-1], 139)

    def test_stored_and_literal_streams(self):
        from gitfurl import _codecs

        rnd = random.Random(3)
        for data in (b"", b"x", b"plain text, no frame", bytes(rnd.getrandbits(8)
                                                               for _ in range(20000))):
            for stream in (mw.stored(data), mw.literal_stream(data)):
                stored, size = _codecs.mpz_header(stream[:16], len(stream))
                self.assertEqual(stored, stream[3] == 0)
                self.assertEqual(size, len(data))
                self.assertEqual(_codecs.mpz_decode(stream, len(data)), data)

    def test_damaged_streams_are_refused(self):
        from gitfurl import _codecs

        data = b"some bytes that are not MP3 frames " * 20
        good = mw.literal_stream(data)
        cases = {
            "fewer than 4 bytes": (good[:3], 0),
            "unknown magic": (b"\0\0\0\0" + good[4:], len(data)),
            "unknown magic ": (bytes([5, 4, 5, 2]) + good[4:], len(data)),
            "inside its header": (good[:15], len(data)),
            "options": (mw.literal_stream(data, flags=1), len(data)),
            "ended too early": (good[:-7], len(data)),
            "ended too early ": (good[:16], len(data)),
            "ended too early  ": (mw.literal_stream(data, size=len(data) + 1), len(data) + 1),
            "more data than its header": (mw.literal_stream(data, size=len(data) - 1),
                                          len(data) - 1),
            "more data than its header ": (good + b"junk", len(data)),
            "does not match": (good, len(data) + 1),
        }
        for want, (stream, size) in cases.items():
            with self.assertRaises(_codecs.MpzError, msg=want) as cm:
                _codecs.mpz_decode(stream, size)
            self.assertIn(want.strip(), str(cm.exception))

    def test_random_bodies_never_crash(self):
        from gitfurl import _codecs

        rnd = random.Random(9)
        for i in range(200):
            body = bytes(rnd.getrandbits(8) for _ in range(20 + i * 5))
            try:
                _codecs.mpz_decode(mw.header(3000) + body, 3000)
            except _codecs.MpzError:
                pass

    def test_work_is_bounded_by_the_output_size(self):
        from gitfurl import _codecs

        stream = mw.empty_runs(100_000, 10)
        self.assertLess(len(stream), 2000)  # many items in few bytes
        with self.assertRaises(_codecs.MpzError) as cm:
            _codecs.mpz_decode(stream, 10)
        self.assertIn("more items than its header's size allows", str(cm.exception))


@unittest.skipUnless(NATIVE, "gitfurl's native decoder module is not built")
class Stage(unittest.TestCase):
    def test_output_in_chunks(self):
        data = bytes(random.Random(1).choice(b"mp3 ") for _ in range(70000))
        for stream in (mw.stored(data), mw.literal_stream(data)):
            self.assertLessEqual(len(stream), len(data) + fc.MPZ_SLACK)
            st = fc.MpzStage(Src(stream, 1000), 4096, len(data))
            self.assertEqual(drain(st), data)
            self.assertEqual(st.made, len(data))

    def test_an_empty_file_is_not_read(self):
        src = Src(b"never read")
        self.assertEqual(drain(fc.MpzStage(src, 4096, 0)), b"")
        self.assertEqual(src.at, 0)

    def test_refusals(self):
        data = b"abc" * 100
        for stream, why in ((mw.literal_stream(data)[:-3], "ended too early"),
                            (mw.stored(data) + b"x" * 40, "larger than its file"),
                            (mw.stored(data[:-1]), "does not match"),
                            (b"\1\2\3\4" + data, "unknown magic")):
            with self.assertRaises(CodecError) as cm:
                drain(fc.MpzStage(Src(stream), 4096, len(data)))
            self.assertTrue(str(cm.exception).startswith("mpz stage: "), cm.exception)
            self.assertIn(why, str(cm.exception))
        with self.assertRaises(StartError):
            fc.MpzStage(Src(b""), 4096, None)

    def test_a_file_over_the_cap_is_refused_before_it_is_read(self):
        src = Src(b"x" * 100)
        with mock.patch.object(fc, "MPZ_MAX_FILE", 50), self.assertRaises(CodecError) as cm:
            drain(fc.MpzStage(src, 4096, 60))
        self.assertIn("larger than gitfurl decodes", str(cm.exception))
        self.assertEqual(src.at, 0)

    def test_open_chain_with_lzma_after_it(self):
        data = b"hello mpz " * 300
        stream = mw.literal_stream(data)
        packed = farc_writer._lzma(stream, "lzma")
        m = farc.parse_method(f"{NAME}+lzma")
        with tempfile.TemporaryFile() as fh:
            fh.write(packed)
            fh.flush()
            reader = fc.open_chain(m, fh.fileno(), 0, len(packed), len(data), 4096,
                                   lambda: None)
            self.assertIsInstance(reader, fc.MpzStage)
            self.assertEqual(drain(reader), data)


@unittest.skipUnless(NATIVE, "gitfurl's native decoder module is not built")
class Extraction(unittest.TestCase):
    def test_one_block_per_file_full_extraction(self):
        s = Setup(self)
        rnd = random.Random(5)
        files = [F("music", is_dir=True)]
        blocks = []
        for i in range(4):
            data = bytes(rnd.choice(b"ab c") for _ in range(rnd.randint(100, 5000)))
            f = F(f"music/track{i}.mp3", data)
            files.append(f)
            blocks.append((NAME if i % 2 else f"{NAME}+lzma", [f]))
        # the encoder writes the stored form only when the modelled one would be larger
        s.archive([("storing", [files[0]])] + blocks,
                  lambda data: min(mw.literal_stream(data), mw.stored(data), key=len))
        with s.env:
            plan = extract.plan_extract(s.setup, "p1")
            text = "\n".join(plan.describe())
            self.assertIn("tor, grzip, bz3, precomp and mpz", text)
            self.assertIn("mpz: MP3 files are rebuilt exactly", text)
            res = extract.extract(plan)
        self.assertTrue(res.ok, res.lines())
        for f in files[1:]:
            got = (s.dest / f[1]).read_bytes()
            self.assertEqual(zlib.crc32(got), zlib.crc32(f[2]), f[1])

    def test_a_damaged_block_stops_with_an_error(self):
        s = Setup(self)
        data = b"x" * 3000
        s.archive([(NAME, [F("a.mp3", data)])], lambda d: mw.literal_stream(d)[:-5])
        with s.env:
            plan = extract.plan_extract(s.setup, "p1")
            res = extract.extract(plan)
        self.assertFalse(res.ok)
        lines = "\n".join(res.lines())
        self.assertIn("mpz stage: the mpz stream ended too early", lines)
        self.assertIn("incomplete file (kept): a.mp3", lines)


if __name__ == "__main__":
    unittest.main()
