"""The precomp stage: its method string (read from farc's method table, never spelled out here),
the plan's rows and memory line (with srep's larger cap when srep feeds it), the refusal without
gitfurl's native module, and, when the module is built, the stage itself on synthetic streams
from tests/xtool_writer.py whose pieces are real LZ4 blocks: exact output, duplicates, threads,
a small in-flight window, Stop, every refusal, damage, and a full extraction of a
precomp+lzma archive with each file's CRC-32 checked.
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
    import xtool_writer as xw
    from farc_writer import F, make_archive
except ImportError:  # run from the repository root
    from tests import farc_writer
    from tests import xtool_writer as xw
    from tests.farc_writer import F, make_archive

from gitfurl import activity, extract, farc, xtool
from gitfurl import farc_codecs as fc
from gitfurl.farc_codecs import CodecError, StartError

NAME = next(iter(farc.PRECOMP_NAMES))  # the archive's text for the stage, from farc's table
NATIVE = xtool.lz4_available()
MiB = 1 << 20
GiB = 1 << 30


def sample(n: int, seed: int) -> bytes:
    """Compressible bytes: words from a small alphabet with some noise."""
    rnd = random.Random(seed)
    words = [bytes(rnd.choice(b"abcdefgh ") for _ in range(rnd.randint(3, 9)))
             for _ in range(40)]
    out = bytearray()
    while len(out) < n:
        out += rnd.choice(words) if rnd.random() < 0.9 else bytes([rnd.getrandbits(8)])
    return bytes(out[:n])


class Src:
    """read(n) over bytes, at most `step` bytes at a time."""

    def __init__(self, data: bytes, step: int = 1 << 16):
        self.data, self.at, self.step = data, 0, step
        self.made, self.busy = 0, 0.0

    def read(self, n: int) -> bytes:
        out = self.data[self.at:self.at + min(n, self.step)]
        self.at += len(out)
        self.made += len(out)
        return out


class MethodStrings(unittest.TestCase):
    def test_the_table_holds_one_name(self):
        self.assertEqual(len(farc.PRECOMP_NAMES), 1)

    def test_accepted_alone_and_as_the_first_method(self):
        m = farc.parse_method(NAME)
        self.assertTrue(m.supported)
        self.assertEqual(m.kind, "precomp")
        m = farc.parse_method(f"{NAME}+srep+lzma")
        self.assertTrue(m.supported)
        self.assertEqual(m.kind, "precomp+srep+lzma")

    def test_refused_forms_never_show_the_text(self):
        for text, reason in ((f"{NAME}:t8", "precomp settings"),
                             (f"lzma+{NAME}", "first method"),
                             (f"{NAME}+{NAME}", "first method")):
            m = farc.parse_method(text)
            self.assertFalse(m.supported, text)
            self.assertIn(reason, m.reason)
            self.assertNotIn(NAME, m.reason)
            self.assertNotIn(NAME, m.kind)


class Plan(unittest.TestCase):
    def test_the_stage_counts_its_window_and_threads(self):
        m = farc.parse_method(f"{NAME}+lzma")
        plans = fc.stage_plan(m, 100 * MiB)
        pre = plans[0]
        self.assertEqual(pre.stage.name, "precomp")
        self.assertEqual(pre.budget, fc.PRECOMP_THREADS)
        self.assertEqual(pre.limit, 100 * MiB)  # its output is the files: exact
        self.assertEqual(pre.memory, fc.precomp_memory(fc.PRECOMP_THREADS))
        self.assertEqual(fc.precomp_memory(4), fc.PRECOMP_RECORD_CAP + fc.PRECOMP_WINDOW
                         + fc.PRECOMP_DUP_CAP + 4 * fc.PRECOMP_THREAD_MEMORY)
        self.assertIsNone(plans[1].limit)  # lzma to its right: the size is not known

    def test_srep_feeding_it_has_the_files_size_as_its_cap(self):
        m = farc.parse_method(f"{NAME}+srep+lzma")
        for size, budget in ((100 * MiB, fc.SREP_MEMORY_CAP),
                             (10_795_987_605, 10_795_987_605),
                             (40 * GiB, fc.SREP_PRECOMP_CAP)):
            srep = fc.stage_plan(m, size)[1]
            self.assertEqual(srep.budget, budget, size)
            self.assertEqual(srep.memory, budget + fc.srep_block_memory(srep.stage.size))
        # elsewhere srep keeps its usual cap
        other = fc.stage_plan(farc.parse_method("delta+srep+lzma"), 10 * GiB)[1]
        self.assertEqual(other.budget, fc.SREP_MEMORY_CAP)
        # the real block's chain: about 11 GiB in the memory line, srep's 3.6 GiB need inside
        total = fc.chain_memory(m, 10_795_987_605, extract.CHUNK)
        self.assertGreater(total, 10_795_987_605 + fc.precomp_memory(fc.PRECOMP_THREADS))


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

    def archive(self, method: str, files, stream: bytes) -> None:
        """Write an archive whose one block holds `files`, stored as `method` (its first
        method the precomp stage), with `stream` as the precomp stage's data."""
        with mock.patch.dict(farc_writer.ENCODERS, {NAME: lambda data, st: stream}):
            (self.src / "a.arc").write_bytes(make_archive([(method, files)]))

    @property
    def dest(self) -> Path:
        return self.prefix / "drive_c" / "Games" / "p1"


class WithoutTheModule(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(xtool, "_codecs", None)
        p.start()
        self.addCleanup(p.stop)

    def test_the_stage_refuses_with_a_plain_reason(self):
        self.assertFalse(xtool.lz4_available())
        with self.assertRaises(StartError) as cm:
            fc.PrecompStage(Src(b""), 1, MiB)
        self.assertEqual(str(cm.exception), fc.PRECOMP_MISSING)
        self.assertEqual(fc.native_missing(farc.parse_method(NAME)), fc.PRECOMP_MISSING)

    def test_the_plan_is_refused_before_anything_is_written(self):
        s = Setup(self)
        s.archive(f"{NAME}+lzma", [F("x.bin", b"abc")], xw.stream([xw.R(tail=b"abc")]))
        with s.env, self.assertRaises(extract.ExtractRefused) as cm:
            extract.plan_extract(s.setup, "p1")
        self.assertIn(fc.PRECOMP_MISSING, str(cm.exception))
        self.assertNotIn(NAME, str(cm.exception))
        self.assertFalse((s.prefix / "drive_c" / "Games").exists())


def build(parts_per_record, level: int = 12):
    """A precomp stream of lz4 records and the bytes it stands for."""
    records, data = [], []
    for parts, tail in parts_per_record:
        r, d = xw.lz4_record(parts, level, tail)
        records.append(r)
        data.append(d)
    return records, b"".join(data)


@unittest.skipUnless(NATIVE, "gitfurl's native module with LZ4 is not built")
class Stage(unittest.TestCase):
    def run_stage(self, stream: bytes, limit=None, threads: int = 2, chunk: int = 4096,
                  stop=None, step: int = 1 << 16) -> tuple[bytes, fc.PrecompStage]:
        st = fc.PrecompStage(Src(stream, step), threads, chunk, limit, stop)
        out = []
        while piece := st.read(chunk):
            out.append(piece)
        return b"".join(out), st

    def refused(self, stream: bytes, text: str, limit=None, **kw) -> None:
        with self.assertRaises(CodecError) as cm:
            self.run_stage(stream, limit, **kw)
        self.assertIn(text, str(cm.exception))
        self.assertTrue(str(cm.exception).startswith("precomp stage: "))
        self.assertNotIn("lz4hc", str(cm.exception))  # never the stream's codec list

    def test_pieces_gaps_and_tails_in_order(self):
        recs, want = build([([(b"head", sample(5000, 1)), (b"", sample(70_000, 2)),
                              (b"x" * 9000, sample(300, 3))], b"tail"),
                            ([(b"g", sample(131_072, 4))], b""),
                            ([], b"only plain data in this record")])
        stream = xw.stream(recs)
        for threads in (1, 3):
            for step in (7, 1 << 16):
                out, st = self.run_stage(stream, len(want), threads=threads, step=step)
                self.assertEqual(out, want, (threads, step))
        self.assertEqual((st.records, st.pieces_done, st.kept), (3, 4, 0))
        self.assertEqual(st.pool, None)  # the threads were let go at the end

    def test_levels_and_the_fast_variant(self):
        for level in (1, 9, 12):
            recs, want = build([([(b"a", sample(20_000, level))], b"z")], level)
            self.assertEqual(self.run_stage(xw.stream(recs), len(want))[0], want)
        original = sample(20_000, 5)
        from gitfurl import _codecs
        block = _codecs.lz4_compress_fast(original, 3)
        rec = xw.R([xw.P(payload=original, old_size=len(block), option=3 << 7)])
        self.assertEqual(self.run_stage(xw.stream([rec]))[0], block)

    def test_duplicates_repeat_the_restored_piece(self):
        recs, _ = build([([(b"1", sample(9000, 1)), (b"2", sample(8000, 2))], b"t"),
                         ([(b"3", sample(7000, 3))], b"")])
        first = recs[0].pieces[0]
        recs[0].pieces.append(xw.P(gap=b"dup", kind=xtool.KIND_DUPLICATED, option=0))
        recs[1].pieces.append(xw.P(gap=b"", kind=xtool.KIND_DUPLICATED, option=0))
        recs[1].pieces.append(xw.P(gap=b"!", kind=xtool.KIND_DUPLICATED, option=1))
        stream = xw.stream(recs, store=xtool.STORE_LIST, dups=[(0, 2), (1, 1)],
                           dd_memory=17_000)
        out, st = self.run_stage(stream, threads=4)
        from gitfurl import _codecs
        blocks = [_codecs.lz4hc_compress(p.payload, 12, _codecs.lz4f_frame_bound(
            len(p.payload))) for p in (first, recs[0].pieces[1], recs[1].pieces[0])]
        want = (b"1" + blocks[0] + b"2" + blocks[1] + b"dup" + blocks[0] + b"t"
                + b"3" + blocks[2] + blocks[0] + b"!" + blocks[1])
        self.assertEqual(out, want)
        self.assertEqual(st.kept, 0)  # each kept piece was dropped after its last copy

    def test_a_small_window_still_gives_the_same_bytes(self):
        recs, want = build([([(b"%d" % i, sample(3000 + i, i)) for i in range(40)], b"e")])
        with mock.patch.object(fc, "PRECOMP_WINDOW", 1):
            out, st = self.run_stage(xw.stream(recs), len(want), threads=4)
        self.assertEqual(out, want)
        self.assertEqual(st.inflight, 0)

    def test_stop_ends_the_stage_with_the_callers_exception(self):
        recs, _ = build([([(b"", sample(4000, i))], b"") for i in range(6)])

        class Halt(Exception):
            pass

        calls = []

        def stop():
            calls.append(1)
            if len(calls) > 5:
                raise Halt

        with self.assertRaises(Halt):
            self.run_stage(xw.stream(recs), stop=stop)

    def test_refusals_with_gitfurls_own_words(self):
        base, want = build([([(b"g", sample(2000, 1))], b"t")])
        piece = base[0].pieces[0]

        def one(**changes) -> bytes:
            p = xw.P(**{**piece.__dict__, **changes})
            return xw.stream([xw.R([p], b"t")])

        cases = [
            (one(codec=3), "made by a plugin gitfurl does not have"),
            (one(codec=0), "made by a plugin gitfurl does not have"),
            (one(codec=4), "made by a plugin gitfurl does not have"),
            (one(codec=5), "an encrypted precomp piece"),
            (one(codec=10), "a closed codec"),
            (one(codec=6), "a codec gitfurl does not handle"),
            (one(codec=13), "a codec gitfurl does not handle"),
            (one(kind=xtool.KIND_EXTENDED), "with extra data"),
            (one(kind=xtool.KIND_NESTED), "nested inside other pieces"),
            (one(option=xw.lz4hc_word() | 1 << 31), "a patched precomp piece"),
            (one(option=xw.lz4hc_word() | 64 << 15), "split into blocks"),
            (one(option=2 | 12 << 3), "a framed form"),
            (one(old_size=piece.old_size + 1), "does not rebuild to its size"),
            (xw.stream(base, trailer=b"more"), "does not know (data after its end)"),
            (xw.stream(base, layout="0.6.9"), "a precomp stream with too much resource data"),
            (xw.stream(base, compressed=1), "compressed again inside"),
            (xw.stream(base, store=3), "its own srep pass"),
            (xw.stream(base + [xw.R([xw.P(kind=xtool.KIND_DUPLICATED, option=0)])]),
             "a precomp duplicate of an unknown piece"),
            (xw.stream(base, store=xtool.STORE_LIST, dups=[(0, 1)],
                       dd_memory=fc.PRECOMP_DUP_CAP + 1), "more repeated pieces"),
            (b"XTL1" + b"\0" * 20, "made by another version of its precompressor"),
            (b"PK\3\4" + b"\0" * 20, "not a precomp stream"),
        ]
        for stream, text in cases:
            with self.subTest(text=text):
                self.refused(stream, text, len(want))
        good = xw.stream(base)
        self.refused(good, "does not match the size", len(want) + 1)
        self.refused(good, "more data than the block's files hold", len(want) - 1)
        with mock.patch.object(fc, "PRECOMP_RECORD_CAP", 100):
            self.refused(good, "a precomp record larger than gitfurl reads", len(want))
        with mock.patch.object(fc, "PRECOMP_PIECE_CAP", 100):
            self.refused(good, "a precomp piece larger than gitfurl rebuilds", len(want))
        dup = xw.stream(base + [xw.R([xw.P(kind=xtool.KIND_DUPLICATED, option=0)])],
                        store=xtool.STORE_LIST, dups=[(0, 1)])
        with mock.patch.object(fc, "PRECOMP_DUP_CAP", 10):
            self.refused(dup, "more repeated pieces", None)

    def output_until_refused(self, stream: bytes) -> tuple[bytes, str]:
        """The bytes the stage gave before it refused `stream`, and its refusal."""
        st = fc.PrecompStage(Src(stream), 2, 4096)
        out = []
        with self.assertRaises(CodecError) as cm:
            while piece := st.read(4096):
                out.append(piece)
        self.assertEqual(st.pool, None)  # the threads were let go
        return b"".join(out), str(cm.exception)

    def test_layouts_gitfurl_does_not_read_are_refused_before_any_output(self):
        # Nothing in the stream names its version, so any field outside the 0.7.9 layout
        # is refused before the block (header fields) or the record (piece fields) gives
        # a byte.
        base, want = build([([(b"gap before", sample(2000, 1))], b"t")])
        piece = base[0].pieces[0]

        def one(**changes) -> bytes:
            p = xw.P(**{**piece.__dict__, **changes})
            return xw.stream([xw.R([p], b"t")], method="lz4hc:l12+" + NAME)

        good = xw.stream(base)
        dup = xw.stream(base + [xw.R([xw.P(kind=xtool.KIND_DUPLICATED, option=0)])],
                        store=xtool.STORE_LIST, dups=[(0, 1)])
        plain_dup = xw.P(kind=xtool.KIND_DUPLICATED, option=0).header()
        self.assertEqual(dup.count(plain_dup), 1)
        cases = [
            (b"XTL1" + good[4:], "made by another version of its precompressor"),
            (b"XTL\xff" + good[4:], "made by another version of its precompressor"),
            (xw.stream(base, depth=11), "an unknown nesting depth"),
            (xw.stream(base, store=10), "an unknown deduplication mode"),
            (xw.stream(base, compressed=3), "an unknown compression mode"),
            (one(codec=15), "a piece of an unknown codec group"),  # 15 groups from 0.8.8
            (one(codec=255), "a piece of an unknown codec group"),
            (one(kind=3), "a piece of an unknown kind"),
            (one(kind=8), "a piece of an unknown kind"),
            (one(kind=0x80), "a piece of an unknown kind"),
            (one(option=xw.lz4hc_word() | 1 << 28),
             "an lz4 piece with option bits gitfurl does not know"),
            (one(option=xw.lz4hc_word() | 1 << 30),
             "an lz4 piece with option bits gitfurl does not know"),
            (one(option=3 | 12 << 3), "an lz4 piece of an unknown variant"),
            (dup.replace(plain_dup, plain_dup[:13] + b"\7" + plain_dup[14:]),
             "a repeated piece with fields gitfurl does not know"),
            (dup.replace(plain_dup, plain_dup[:9] + xw.i32(-1) + plain_dup[13:]),
             "a repeated piece with fields gitfurl does not know"),
        ]
        for stream, text in cases:
            with self.subTest(text=text):
                out, error = self.output_until_refused(stream)
                self.assertEqual(error, "precomp stage: a precomp stream gitfurl does not "
                                        "read: " + text)
                self.assertNotIn(NAME, error)  # never the stream's own text
                self.assertNotIn("lz4hc", error)
                # nothing given for the block; the repeats are in a second record, so only
                # the first record's bytes come before them
                self.assertEqual(out, want if "repeated" in text else b"")
        # A later record outside the layout: refused before any byte of that record.
        bad = xw.stream(base + [xw.R([xw.P(**{**piece.__dict__, "kind": 8})], b"after")])
        out, error = self.output_until_refused(bad)
        self.assertIn("a piece of an unknown kind", error)
        self.assertEqual(out, want)
        # The valid 0.7.9 stream still gives its bytes exactly.
        self.assertEqual(self.run_stage(good, len(want))[0], want)

    def test_damage_gives_only_codec_errors(self):
        recs, want = build([([(b"g", sample(3000, 1)), (b"h", sample(2000, 2))], b"t")])
        stream = xw.stream(recs, store=xtool.STORE_LIST, dups=[(1, 1)])
        rnd = random.Random(5)
        for cut in range(0, len(stream), max(1, len(stream) // 60)):
            with self.subTest(cut=cut), self.assertRaises(CodecError):
                self.run_stage(stream[:cut], len(want))
        for _ in range(150):
            data = bytearray(stream)
            data[rnd.randrange(len(data))] ^= 1 << rnd.randrange(8)
            try:
                self.run_stage(bytes(data), len(want))
            except CodecError as exc:
                self.assertNotIn("lz4hc", str(exc))


LATER = ("0.8.8", "0.9.6", "0.9.8")
ZLIB_WORD = 0 | 3 << 3 | 20 << 7  # a made-up zlib option word: not a likely lz4 word


@unittest.skipUnless(NATIVE, "gitfurl's native module with LZ4 is not built")
class LaterLayouts(Stage):
    """The layouts after 0.7.9 (docs/xtool-design.md, "Later layouts"), from synthetic
    streams written to the design document's field tables."""

    def lz4_stream(self, layout: str, fast_word: int, **kw) -> tuple[bytes, bytes]:
        """A single-piece first record (where 18- and 22-byte headers read alike), then a
        record of several lz4hc and fast pieces and a repeat."""
        from gitfurl import _codecs

        g = xw.lz4_group(layout)
        r1, d1 = xw.lz4_record([(b"first", sample(30_000, 1))], 12, b"t1", g)
        r2, d2 = xw.lz4_record([(b"a", sample(9000, 2)), (b"", sample(70_000, 3))], 9,
                               b"", g)
        fast = sample(20_000, 4)
        block = _codecs.lz4_compress_fast(fast, 1, _codecs.lz4f_frame_bound(len(fast)))
        r2.pieces.append(xw.P(gap=b"f", payload=fast, old_size=len(block), codec=g,
                              option=fast_word))
        r2.pieces.append(xw.P(gap=b"r", kind=xtool.KIND_DUPLICATED, option=0))
        r2.tail = b"end"
        first = d1[len(b"first"):-len(b"t1")]
        want = d1 + d2 + b"f" + block + b"r" + first + b"end"
        stream = xw.stream([r1, r2], layout=layout, store=xtool.STORE_LIST, dups=[(0, 1)],
                           **kw)
        return stream, want

    def test_lz4_pieces_rebuild_in_every_layout(self):
        # the fast word with acceleration 1 (up to 0.9.8) and with 0 (0.9.9's default)
        for layout in ("0.7.9",) + LATER:
            for fast_word in (1 << 3 | 1 << 7, 1 << 3):
                with self.subTest(layout=layout, fast_word=hex(fast_word)):
                    stream, want = self.lz4_stream(layout, fast_word)
                    for threads in (1, 3):
                        out, st = self.run_stage(stream, len(want), threads=threads, step=7)
                        self.assertEqual(out, want)
                    self.assertEqual(st.reader.layout.name, layout)
                    self.assertEqual(st.reader.header.layout, layout)

    @staticmethod
    def zlib_record(layout: str, n: int = 1) -> xw.R:
        """A record of zlib pieces (payload: the data; output size: its zlib stream's)."""
        group = xtool.LAYOUTS[layout].groups.index("zlib")
        parts = [sample(5000 + i, 10 + i) for i in range(n)]
        return xw.R([xw.P(gap=b"g", payload=p, old_size=len(zlib.compress(p)), codec=group,
                          option=ZLIB_WORD) for p in parts], b"t")

    def test_zlib_pieces_are_refused_before_any_byte_and_never_compressed(self):
        calls = []
        real = xtool.lz4_rebuild

        def counting(*a):
            calls.append(a)
            return real(*a)

        for layout in LATER:
            for n in (1, 3):  # one piece: both header sizes read the record
                with self.subTest(layout=layout, pieces=n), \
                        mock.patch.object(xtool, "lz4_rebuild", counting):
                    rec = self.zlib_record(layout, n)
                    lz4_rec, _ = xw.lz4_record([(b"", sample(3000, 9))], 12, b"",
                                               xw.lz4_group(layout))
                    out, error = self.output_until_refused(
                        xw.stream([rec, lz4_rec], layout=layout))
                    self.assertEqual(error, "precomp stage: a precomp piece of a codec "
                                            "gitfurl does not handle")
                    self.assertEqual(out, b"")
                    self.assertEqual(calls, [])

    def test_a_zlib_piece_of_0_8_8_is_no_longer_taken_for_lz4(self):
        # Regression (v1.7.0): 0.8.8 to 0.9.5 read exactly like 0.7.9, so the 0.7.9 groups
        # took this zlib piece (group 7) for an lz4 piece and compressed it with LZ4.
        stream = xw.stream([self.zlib_record("0.8.8")], layout="0.8.8")
        self.assertEqual(xtool.census(xw.reader(stream), "0.7.9").pieces, {"lz4": 1})
        calls = []
        real = xtool.lz4_rebuild
        with mock.patch.object(xtool, "lz4_rebuild",
                               lambda *a: calls.append(a) or real(*a)):
            out, error = self.output_until_refused(stream)
        self.assertEqual(error, "precomp stage: a precomp piece of a codec gitfurl does not "
                                "handle")
        self.assertEqual((out, calls), (b"", []))

    def test_both_lz4_groups_in_one_stream_are_refused(self):
        # lz4 and lzo (0.7.9) or zlib and lz4 (0.8.8): either way a codec gitfurl does not
        # handle, refused before the record gives a byte
        for layout in ("0.7.9", "0.8.8"):
            r, _ = xw.lz4_record([(b"a", sample(4000, 1))], 12, b"", 7)
            r8, _ = xw.lz4_record([(b"b", sample(4000, 2))], 12, b"", 8)
            r.pieces += r8.pieces
            with self.subTest(layout=layout):
                out, error = self.output_until_refused(xw.stream([r], layout=layout))
                self.assertIn("a codec gitfurl does not handle", error)
                self.assertEqual(out, b"")

    def test_each_refusal_keeps_its_own_reason(self):
        for layout in LATER:
            g = xw.lz4_group(layout)
            base, want = xw.lz4_record([(b"g", sample(2000, 1))], 12, b"t", g)
            piece = base.pieces[0]

            def one(**changes) -> bytes:
                p = xw.P(**{**piece.__dict__, **changes})
                return xw.stream([xw.R([p], b"t")], layout=layout)

            patch = b"made-up patch" + xw.i32(len(b"made-up patch"))
            cases = [
                (one(kind=xtool.KIND_EXTENDED, payload=piece.payload + patch,
                     option=xw.lz4hc_word() | 1 << 31), "a patched precomp piece"),
                (one(kind=xtool.KIND_EXTENDED, payload=piece.payload + patch),
                 "with extra data"),
                (one(option=xw.lz4hc_word() | 64 << 15), "split into blocks"),
                (one(option=2 | 12 << 3), "a framed form"),
                (one(codec=13), "a codec gitfurl does not handle"),  # not mapped after 0.7.9
                (one(codec=15), "does not read: a piece of an unknown codec group"),
                (one(kind=3), "does not read: a piece of an unknown kind"),
                (one(option=xw.lz4hc_word() | 1 << 29),
                 "does not read: an lz4 piece with option bits gitfurl does not know"),
                (xw.stream([base], layout=layout, store=3, dups=[]), "its own srep pass"),
                (xw.stream([base], layout=layout, depth=11),
                 "does not read: an unknown nesting depth"),
            ]
            if layout == "0.9.8":  # only 0.9.8 is told apart from 0.7.9 without a record
                cases.append((one(codec=3), "a codec gitfurl does not handle"))
                cases.append((xw.stream(layout=layout, compressed=1,
                                        trailer=b"\x00\xff\xff\xff\xff" + bytes(40)),
                              "compressed again inside"))
            for stream, text in cases:
                with self.subTest(layout=layout, text=text):
                    self.refused(stream, text, len(want))


@unittest.skipUnless(NATIVE, "gitfurl's native module with LZ4 is not built")
class Extraction(unittest.TestCase):
    def files_and_stream(self):
        a = sample(150_000, 1)
        b = sample(40_000, 2)
        recs, data = build([([(b"MZ header ", a), (b"\0" * 100, b)], b"end of one"),
                            ([(b"", sample(9000, 3))], b"")])
        stream = xw.stream(recs)
        cut = [0, 50_000, 50_000 + 1, len(data) - 7, len(data)]
        files = [F(f"f{i}.bin", data[cut[i]:cut[i + 1]]) for i in range(len(cut) - 1)]
        files.insert(2, F("empty.txt", b""))
        return files, stream, data

    def test_plan_rows_memory_line_and_a_full_extraction(self):
        s = Setup(self)
        files, stream, _data = self.files_and_stream()
        s.archive(f"{NAME}+lzma", files, stream)  # the writer packs lzma around the stream
        with s.env:
            plan = extract.plan_extract(s.setup, "p1")
            text = "\n".join(plan.describe())
            self.assertNotIn(NAME, text)
            self.assertIn("tor, grzip, bz3, precomp and mpz", text)
            self.assertIn("precomp: compressed pieces inside the files are rebuilt with the "
                          "open LZ4 library (version 1.8.3", text)
            self.assertIn(f"holding up to {farc._size(fc.precomp_memory(fc.PRECOMP_THREADS))}",
                          text)
            self.assertIn(f"memory: up to {farc._size(plan.memory)}", text)
            self.assertGreaterEqual(plan.memory, fc.precomp_memory(fc.PRECOMP_THREADS))
            act = activity.Activity()
            rows = []
            res = extract.extract(plan, activity=act,
                                  on_event=lambda kind, *a: rows.extend(a[3])
                                  if kind == "block_end" else None)
        self.assertTrue(res.ok, res.lines())
        self.assertEqual(res.files, len(files))
        for f in files:
            got = (s.dest / f[1]).read_bytes()
            self.assertEqual(zlib.crc32(got), zlib.crc32(f[2]), f[1])
        self.assertTrue(any(r.startswith("precomp: ") for r in rows), rows)

    def test_the_srep_note_says_why_its_cap_is_larger(self):
        m = farc.parse_method(f"{NAME}+srep+lzma")
        blk = farc.DataBlock(m, 0, 10, 3 * GiB)
        arc = farc.Archive(Path("a.arc"), 100, 0, False, [blk], [])
        memory, notes = extract._budget([extract.ArchivePlan(Path("a.arc"), arc, [], [])])
        self.assertEqual(memory, fc.chain_memory(m, 3 * GiB, extract.CHUNK))
        srep = next(n for n in notes if n.startswith("srep keeps"))
        self.assertIn(farc._size(3 * GiB), srep)
        self.assertIn("more than its usual 1 GiB", srep)
        self.assertTrue(any(n.startswith("precomp: ") for n in notes))
        m2 = farc.parse_method("srep+lzma")
        arc2 = farc.Archive(Path("b.arc"), 100, 0, False, [farc.DataBlock(m2, 0, 10, 3 * GiB)])
        _mem, notes2 = extract._budget([extract.ArchivePlan(Path("b.arc"), arc2, [], [])])
        self.assertNotIn("usual 1 GiB", " ".join(notes2))

    def test_a_piece_refused_during_the_run_stops_it_with_an_error(self):
        s = Setup(self)
        files, stream, data = self.files_and_stream()
        bad = stream.replace(xw.u32(xw.lz4hc_word()), xw.u32(xw.lz4hc_word() | 1 << 31), 1)
        self.assertNotEqual(bad, stream)
        s.archive(NAME, files, bad)
        with s.env:
            plan = extract.plan_extract(s.setup, "p1")
            res = extract.extract(plan)
        self.assertFalse(res.ok)
        self.assertIn("a patched precomp piece", res.error)
        self.assertNotIn(NAME, " ".join(res.lines()))

    def test_a_stream_of_another_version_writes_no_byte(self):
        s = Setup(self)
        files, stream, _data = self.files_and_stream()
        s.archive(NAME, files, b"XTL1" + stream[4:])
        with s.env:
            plan = extract.plan_extract(s.setup, "p1")
            res = extract.extract(plan)
        self.assertFalse(res.ok)
        self.assertIn("a precomp stream gitfurl does not read: made by another version of its "
                      "precompressor", res.error)
        self.assertNotIn(NAME, " ".join(res.lines()))
        self.assertEqual(res.files, 0)
        # The block's first file is opened before its first bytes are asked for (as for any
        # method), so it is there, empty, and named as the incomplete file; nothing else is.
        made = [p for p in s.dest.rglob("*") if p.is_file()]
        self.assertEqual([p.name for p in made], [files[0][1]])
        self.assertEqual(made[0].stat().st_size, 0)
        self.assertEqual(res.incomplete, files[0][1])

    def test_stop_during_the_block(self):
        s = Setup(self)
        files, stream, _data = self.files_and_stream()
        s.archive(NAME, files, stream)
        import threading

        cancel = threading.Event()
        with s.env:
            plan = extract.plan_extract(s.setup, "p1")
            res = extract.extract(plan, cancel=cancel,
                                  on_event=lambda kind, *a: cancel.set()
                                  if kind == "block" else None)
        self.assertTrue(res.stopped)
        self.assertEqual(res.files, 0)


class ActivityRow(unittest.TestCase):
    def test_the_detail_counts_pieces_and_records(self):
        st = mock.Mock(pieces_done=1, records=2)
        self.assertEqual(activity._detail("precomp", st), "1 piece rebuilt, 2 records")
        st = mock.Mock(pieces_done=72_366, records=1)
        self.assertEqual(activity._detail("precomp", st), "72,366 pieces rebuilt, 1 record")


if __name__ == "__main__":
    unittest.main()
