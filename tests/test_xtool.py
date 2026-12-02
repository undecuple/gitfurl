"""The precomp stream reader (src/gitfurl/xtool.py) on synthetic streams from
tests/xtool_writer.py: the header in each layout, records, plain data, duplicates, the lz4
option words, the census, and refusals of damaged, cut or oversized streams. Nothing here
recompresses anything; no real stream is used.
"""

from __future__ import annotations

import random
import unittest
from unittest import mock

try:
    import xtool_writer as w
except ImportError:  # run from the repository root
    from tests import xtool_writer as w

from gitfurl import xtool
from gitfurl.xtool import XtoolError

NONE = 13  # the "none" group in the 0.7.9 layout (payload == output)
LZ4 = 7
PLUGIN = 3
SECRET = "plugx:secret.ini"  # stands for the archive's own text, which must never be shown


def none_piece(data: bytes, gap: bytes = b"") -> w.P:
    return w.P(gap=gap, payload=data, old_size=len(data), codec=NONE)


def rebuild(data: bytes, layout: str = "0.7.9") -> bytes:
    """The output of a stream whose pieces are all 'none' pieces or duplicates."""
    r = xtool.Reader(w.reader(data), layout)
    r.read_header()
    out, done = [], []
    for rec in r.records(keep=True):
        at = 0
        for p, gap in zip(rec.pieces, rec.plain):
            out.append(gap)
            if p.kind == xtool.KIND_DUPLICATED:
                out.append(done[p.option])
                done.append(b"")
                continue
            self_data = rec.payload[at:at + p.new_size]
            at += p.new_size
            out.append(self_data)
            done.append(self_data)
        out.append(rec.plain[-1])
    return b"".join(out)


class HeaderTests(unittest.TestCase):
    def test_each_layout(self):
        for name, lay in xtool.LAYOUTS.items():
            with self.subTest(layout=name):
                data = w.stream([], layout=name, method="lz4hc:l9+" + SECRET, depth=3,
                                res=[("secret.ini", b"abc")], store=xtool.STORE_LIST,
                                dups=[(0, 2)], dd_memory=4096)
                r = xtool.Reader(w.reader(data), name)
                h = r.read_header()
                self.assertEqual(h.depth, 3)
                self.assertEqual(h.codec_names(), ["lz4hc", "plugx"])
                self.assertEqual(h.resources, (("secret.ini", 3),))
                self.assertEqual(h.duplicates, ((0, 2),))
                self.assertEqual(h.dd_memory, 4096 if lay.dd_memory else None)
                self.assertEqual(list(r.records()), [])
                self.assertTrue(r.inp.at_end())

    def test_depth_codecs_are_not_top_level(self):
        h = xtool.Reader(w.reader(w.stream(method="none/lz4"))).read_header()
        self.assertEqual(h.codec_names(), ["none"])

    def test_refusals(self):
        good = w.stream()
        cases = {
            "magic": b"XTL1" + good[4:],
            "depth 0": w.stream(depth=0),
            "depth 11": w.stream(depth=11),
            "method byte": w.stream(method="lz4\x01"),
            "store": w.stream(store=10),
            "store low": w.stream(store=-3),
            "compressed mode": w.stream(compressed=3),
            "too many resources": w.stream(res=[("r", b"")] * (xtool.MAX_RESOURCES + 1)),
            "duplicate count": w.stream(store=-1, dups=[(0, 0)]),
            "duplicate twice": w.stream(store=-1, dups=[(0, 1), (0, 1)]),
            "dd memory": w.stream(store=-1, dups=[(0, 1)], dd_memory=-1),
        }
        for what, data in cases.items():
            with self.subTest(what), self.assertRaises(XtoolError) as cm:
                xtool.Reader(w.reader(data)).read_header()
            self.assertNotIn("plugx", str(cm.exception))

    def test_unsupported_forms(self):
        for kw in ({"compressed": 1}, {"compressed": 2}, {"store": 3}):
            with self.subTest(**kw), self.assertRaises(xtool.Unsupported):
                xtool.Reader(w.reader(w.stream(**kw))).read_header()

    def test_resource_bytes_cap(self):
        with mock.patch.object(xtool, "MAX_RESOURCE_BYTES", 10):
            with self.assertRaises(XtoolError):
                xtool.Reader(w.reader(w.stream(res=[("a", b"x" * 11)]))).read_header()


class LaterLayoutHeaderTests(unittest.TestCase):
    """The header part of AUTO (no compression is needed for it): the 0.9.8 word after the
    magic, and the older header kept when a 0.7.9-style header follows."""

    def test_the_word_after_the_magic(self):
        r = xtool.Reader(w.reader(w.stream(layout="0.9.8", method="lz4hc:l12")), xtool.AUTO)
        h = r.read_header()
        self.assertEqual((h.layout, h.depth, h.compressed, h.codec_names()),
                         ("0.9.8", 1, 0, ["lz4hc"]))
        self.assertEqual(list(r.records()), [])
        for depth in (1, 2, 3, 10):  # an older header: the word is the depth
            r = xtool.Reader(w.reader(w.stream(depth=depth)), xtool.AUTO)
            self.assertEqual((r.read_header().layout, r.header.depth), ("0.7.9", depth))
            self.assertEqual(r.undecided, ("0.7.9", "0.8.8", "0.9.6"))

    def test_compressed_and_srep_forms_give_their_own_reason(self):
        made_up = b"\x00\xff\xff\xff\xff" + bytes(range(64))  # stands for compressed data
        for mode in (1, 2):
            data = w.stream(layout="0.9.8", compressed=mode, trailer=made_up)
            for layout in (xtool.AUTO, "0.9.8"):
                with self.subTest(mode=mode, layout=layout), \
                        self.assertRaises(xtool.Unsupported) as cm:
                    xtool.Reader(w.reader(data), layout).read_header()
                self.assertEqual(str(cm.exception),
                                 "a precomp stream that is compressed again inside")
        for layout in ("0.8.8", "0.9.6", "0.9.8"):
            with self.subTest(layout=layout), self.assertRaises(xtool.Unsupported) as cm:
                xtool.Reader(w.reader(w.stream(layout=layout, store=3, dups=[])),
                             xtool.AUTO).read_header()
            self.assertEqual(str(cm.exception), "a precomp stream with its own srep pass")
        with self.assertRaises(XtoolError) as cm:
            xtool.Reader(w.reader(xtool.MAGIC + w.i32(-1) + bytes(20)), "0.9.8").read_header()
        self.assertEqual(str(cm.exception), xtool.NOT_READ + "an unknown compression mode")

    def test_a_record_without_pieces_needs_no_choice(self):
        recs = [w.R([], tail=b"plain"), w.R([], tail=b" data")]
        for layout in ("0.7.9", "0.8.8", "0.9.6"):
            data = w.stream(recs, layout=layout)
            self.assertEqual(rebuild(data, xtool.AUTO), b"plain data")

    def test_the_opaque_bytes_are_not_read(self):
        recs = [w.R([w.P(payload=b"x" * 9, old_size=9, codec=0, gap=b"g"),
                     w.P(payload=b"y" * 5, old_size=5, codec=0)], tail=b"t")]
        for layout in ("0.9.6", "0.9.8"):
            data = w.stream(recs, layout=layout)
            self.assertEqual(rebuild(data, layout), b"g" + b"x" * 9 + b"y" * 5 + b"t")
            c = xtool.census(w.reader(data), layout)
            self.assertEqual((c.pieces, c.ended_cleanly), ({"unmapped": 2}, True))

    def test_the_later_group_table(self):
        lay = xtool.LAYOUTS["0.8.8"]
        self.assertEqual((lay.groups.index("zlib"), lay.groups.index("lz4"), len(lay.groups)),
                         (7, 8, 15))
        self.assertEqual(xtool.LAYOUTS["0.7.9"].groups.index("lz4"), 7)


class RecordTests(unittest.TestCase):
    def records(self):
        return [
            w.R([none_piece(b"alpha" * 30, gap=b"<gap1>"), none_piece(b"beta" * 7)],
                tail=b"<tail1>", added=[("dict", b"\x00" * 5)]),
            w.R([], tail=b"only plain data"),
            w.R([none_piece(b"gamma" * 40, gap=b"g")], tail=b""),
        ]

    def test_output_in_every_layout(self):
        recs = self.records()
        for name in xtool.LAYOUTS:
            with self.subTest(layout=name):
                codec = NONE if name == "0.7.9" else 0  # only the layout is under test
                for r in recs:
                    for p in r.pieces:
                        p.codec = codec
                data = w.stream(recs, layout=name)
                self.assertEqual(rebuild(data, name), w.expected_output(recs))

    def test_gaps_and_sizes(self):
        r = xtool.Reader(w.reader(w.stream(self.records())))
        got = list(r.records())
        self.assertEqual([len(x.pieces) for x in got], [2, 0, 1])
        self.assertEqual([p.gap for p in got[0].pieces], [6, 0])
        self.assertEqual(got[0].tail, 7)
        self.assertEqual(got[0].new_resources, 1)
        self.assertEqual(got[1].tail, len(b"only plain data"))
        self.assertIsNone(got[0].payload)

    def test_duplicates(self):
        first = none_piece(b"repeat me " * 20, gap=b"a")
        recs = [w.R([first, w.P(gap=b"b", kind=xtool.KIND_DUPLICATED, option=0)]),
                w.R([w.P(gap=b"c", kind=xtool.KIND_DUPLICATED, option=0)], tail=b"z")]
        data = w.stream(recs, store=xtool.STORE_LIST, dups=[(0, 2)], dd_memory=200)
        self.assertEqual(rebuild(data), w.expected_output(recs))
        c = xtool.census(w.reader(data))
        self.assertEqual(c.duplicated, 2)
        self.assertEqual(c.out_size, len(w.expected_output(recs)))
        self.assertEqual(c.dd_memory, 200)

    def test_duplicate_refusals(self):
        piece = none_piece(b"x" * 50)
        dup = w.P(kind=xtool.KIND_DUPLICATED, option=0)
        cases = {
            "not listed": w.stream([w.R([piece, dup])], store=xtool.STORE_LIST, dups=[(5, 1)]),
            "used up": w.stream([w.R([piece, dup, dup])], store=xtool.STORE_LIST,
                                dups=[(0, 1)]),
            "before it": w.stream([w.R([dup, piece])], store=xtool.STORE_LIST, dups=[(1, 1)]),
        }
        for what, data in cases.items():
            with self.subTest(what), self.assertRaises(XtoolError):
                xtool.census(w.reader(data))

    def test_piece_refusals(self):
        bad_dup = w.P(kind=xtool.KIND_DUPLICATED, option=0)
        cases = {
            "kind 3": w.stream([w.R([w.P(kind=3)])]),
            "kind 8": w.stream([w.R([w.P(kind=8)])]),
            "old size 0": w.stream([w.R([w.P(old_size=0)])]),
            "empty payload": w.stream([w.R([w.P(payload=b"")])]),
            "codec past the table": w.stream([w.R([w.P(codec=14)])]),
            "short extra data": w.stream([w.R([w.P(payload=b"abc",
                                                   kind=xtool.KIND_EXTENDED)])]),
            "duplicate with sizes": w.stream([w.R([bad_dup])]).replace(
                bytes([4]) + w.i32(0), bytes([4]) + w.i32(9), 1),
        }
        for what, data in cases.items():
            with self.subTest(what), self.assertRaises(XtoolError):
                list(xtool.Reader(w.reader(data)).records())

    def test_fields_outside_the_layout_are_refused_in_plain_words(self):
        # Nothing names the version, so the reader refuses what its layouts do not define.
        dup = w.P(kind=xtool.KIND_DUPLICATED, option=0)
        listed = {"store": xtool.STORE_LIST, "dups": [(0, 1)]}
        base = w.stream([w.R([none_piece(b"abc")]), w.R([dup])], **listed)
        head = dup.header()
        header_cases = {
            "made by another version of its precompressor": b"XTL9" + base[4:],
            "an unknown nesting depth": w.stream(depth=0),
            "an unknown deduplication mode": w.stream(store=-3),
            "an unknown compression mode": w.stream(compressed=255),
        }
        for why, data in header_cases.items():
            with self.subTest(why), self.assertRaises(XtoolError) as cm:
                xtool.Reader(w.reader(data)).read_header()
            self.assertEqual(str(cm.exception), xtool.NOT_READ + why)
        piece_cases = [
            ("a piece of an unknown kind", w.stream([w.R([w.P(kind=k)])]))
            for k in (3, 5, 6, 7, 8, 16, 0x80, 0xFF)
        ] + [
            ("a piece of an unknown codec group", w.stream([w.R([w.P(codec=c)])]))
            for c in (14, 15, 0xFF)
        ] + [
            ("a piece of an unknown codec group",
             w.stream([w.R([w.P(codec=12)])], layout="0.7.0"), "0.7.0"),
            ("a repeated piece with fields gitfurl does not know",
             base.replace(head, head[:13] + b"\1" + head[14:])),
            ("a repeated piece with fields gitfurl does not know",
             base.replace(head, head[:9] + w.i32(5) + head[13:])),
        ]
        for why, data, *layout in piece_cases:
            with self.subTest(why), self.assertRaises(XtoolError) as cm:
                list(xtool.Reader(w.reader(data), *layout).records())
            self.assertEqual(str(cm.exception), xtool.NOT_READ + why)
        # the stream these were made from still reads, and so do the old layouts' groups
        self.assertEqual(xtool.census(w.reader(base)).duplicated, 1)
        self.assertEqual(xtool.census(w.reader(w.stream([w.R([w.P(codec=13)])]))).records, 1)

    def test_payload_size_must_match(self):
        data = bytearray(w.stream([w.R([w.P()])]))
        at = data.index(w.i32(1) + w.i64(8)) + 4  # the record's payload size
        data[at:at + 8] = w.i64(9)
        with self.assertRaises(XtoolError):
            list(xtool.Reader(w.reader(bytes(data))).records())

    def test_caps(self):
        with mock.patch.object(xtool, "MAX_PIECES", 1), self.assertRaises(XtoolError):
            list(xtool.Reader(w.reader(w.stream([w.R([w.P(), w.P()])]))).records())
        with mock.patch.object(xtool, "MAX_RECORD", 7), self.assertRaises(XtoolError):
            list(xtool.Reader(w.reader(w.stream([w.R([w.P()])]))).records())

    def test_cut_anywhere(self):
        data = w.stream(self.records(), store=xtool.STORE_LIST, dups=[(0, 1)], dd_memory=1,
                        res=[("r", b"123")])
        for n in range(len(data)):
            with self.subTest(cut=n), self.assertRaises(XtoolError):
                xtool.census(w.reader(data[:n]))

    def test_damage_never_escapes(self):
        rng = random.Random(7)
        base = w.stream(self.records(), method="lz4+" + SECRET)
        for _ in range(1500):
            data = bytearray(base)
            for _ in range(rng.randint(1, 4)):
                data[rng.randrange(len(data))] ^= 1 << rng.randrange(8)
            try:
                xtool.census(w.reader(bytes(data)))
            except XtoolError as exc:
                self.assertNotIn("plugx", str(exc))
                self.assertNotIn("secret", str(exc))

    def test_trailing_bytes_are_seen(self):
        c = xtool.census(w.reader(w.stream(trailer=b"!")))
        self.assertFalse(c.ended_cleanly)
        self.assertTrue(xtool.census(w.reader(w.stream())).ended_cleanly)


class Lz4OptionTests(unittest.TestCase):
    def test_bits_b(self):
        word = 1 | 9 << 3 | 1 << 7 | 64 << 15
        o = xtool.lz4_option(word, "b")
        self.assertEqual((o.variant, o.level, o.acceleration, o.block, o.patched),
                         ("lz4hc", 9, 1, 64, False))
        o = xtool.lz4_option(2 | 12 << 3 | 1 << 14 | 3 << 15 | 1 << 31, "b")
        self.assertEqual((o.variant, o.level, o.block, o.dependent, o.patched),
                         ("lz4f", 12, 7, True, True))
        self.assertEqual(xtool.lz4_option(0 | 5 << 7, "b").acceleration, 5)

    def test_bits_a(self):
        o = xtool.lz4_option(1 | 9 << 5, "a")
        self.assertEqual((o.variant, o.level, o.block), ("lz4hc", 9, 0))
        o = xtool.lz4_option(2 | 4 << 5 | 2 << 12 | 1 << 14, "a")
        self.assertEqual((o.variant, o.level, o.block, o.dependent), ("lz4f", 4, 6, True))
        self.assertEqual(xtool.lz4_option(0 | 3 << 15, "a").acceleration, 3)

    def test_same_word_reads_differently(self):
        # Why the layout matters: an 'a' word for lz4hc level 9 is a valid 'b' word too.
        a, b = xtool.lz4_option(0x121, "a"), xtool.lz4_option(0x121, "b")
        self.assertEqual((a.variant, a.level), ("lz4hc", 9))
        self.assertEqual((b.variant, b.level, b.acceleration), ("lz4hc", 4, 2))

    def test_unknown_variant(self):
        for word, bits in ((3, "b"), (7, "b"), (3, "a"), (31, "a")):
            with self.subTest(word=word, bits=bits), self.assertRaises(XtoolError):
                xtool.lz4_option(word, bits)


    def test_unused_bits_are_refused(self):
        lz4hc = 1 | 12 << 3
        for word, bits in ((lz4hc | 1 << 28, "b"), (lz4hc | 1 << 29, "b"),
                           (lz4hc | 1 << 30, "b"), (1 | 9 << 5 | 1 << 22, "a"),
                           (1 | 9 << 5 | 1 << 30, "a")):
            with self.subTest(word=hex(word), bits=bits), self.assertRaises(XtoolError) as cm:
                xtool.lz4_option(word, bits)
            self.assertEqual(str(cm.exception),
                             xtool.NOT_READ + "an lz4 piece with option bits gitfurl does not "
                                              "know")
        # every bit an order uses is still read
        full_b = 2 | 15 << 3 | 127 << 7 | 1 << 14 | 0x1FFF << 15 | 1 << 31
        self.assertEqual(xtool.lz4_option(full_b, "b").block, 0x1FFF + 4)
        full_a = 2 | 127 << 5 | 3 << 12 | 1 << 14 | 127 << 15 | 1 << 31
        self.assertEqual(xtool.lz4_option(full_a, "a").acceleration, 127)
        with self.assertRaises(XtoolError) as cm:
            xtool.lz4_option(3, "b")
        self.assertTrue(str(cm.exception).startswith(xtool.NOT_READ))


class CensusTests(unittest.TestCase):
    def test_counts(self):
        lz4hc9 = 1 | 9 << 3
        recs = [
            w.R([w.P(codec=LZ4, option=lz4hc9, old_size=500, gap=b"12"),
                 w.P(codec=LZ4, option=lz4hc9 | 1 << 31, old_size=300,
                     payload=b"payload+patch" + w.i32(5), kind=xtool.KIND_EXTENDED),
                 w.P(codec=PLUGIN, old_size=1000, payload=b"plugin data")], tail=b"345"),
            w.R([w.P(codec=NONE, old_size=4, payload=b"abcd", kind=xtool.KIND_NESTED)]),
        ]
        c = xtool.census(w.reader(w.stream(recs, method="lz4hc:l9+" + SECRET)))
        self.assertEqual(c.records, 2)
        self.assertEqual(c.pieces, {"lz4": 2, "plugin": 1, "none": 1})
        self.assertEqual(c.codecs, {"lz4": 1, "other": 1})
        self.assertEqual((c.extended, c.nested, c.patched), (1, 1, 1))
        self.assertEqual(c.lz4, {("lz4hc", 9, 0): 2})
        self.assertEqual(c.lz4_words, {("lz4hc", 9, 0, 0, False, False): 1,
                                       ("lz4hc", 9, 0, 0, False, True): 1})
        self.assertEqual(c.kinds, {"normal": 2, "extended": 1, "nested": 1})
        self.assertEqual(c.by_group, {LZ4: 2, PLUGIN: 1, NONE: 1})
        self.assertEqual(c.group_old, {LZ4: 800, PLUGIN: 1000, NONE: 4})
        self.assertEqual(c.group_new, {LZ4: 8 + 17, PLUGIN: 11, NONE: 4})
        self.assertEqual((c.store, c.dd_entries), (xtool.STORE_NONE, 0))
        self.assertEqual(c.plain_bytes, 5)
        self.assertEqual(c.piece_bytes, 1804)
        self.assertEqual(c.out_size, 1809)
        self.assertEqual(c.largest_piece, 1000)
        self.assertEqual(c.largest_record, 1800)
        self.assertTrue(c.ended_cleanly)
        self.assertNotIn("plugx", repr(c))

    def test_duplicates_by_kind(self):
        recs = [w.R([none_piece(b"abc"), w.P(kind=xtool.KIND_DUPLICATED, option=0)])]
        c = xtool.census(w.reader(w.stream(recs, store=xtool.STORE_LIST, dups=[(0, 1)],
                                           dd_memory=3)))
        self.assertEqual(c.kinds, {"normal": 1, "duplicate": 1})
        self.assertEqual(c.by_group, {NONE: 1})  # a duplicate has no group of its own
        self.assertEqual((c.store, c.dd_entries, c.dd_memory), (xtool.STORE_LIST, 1, 3))
        self.assertEqual(c.out_size, 6)

    def test_classify(self):
        self.assertEqual(xtool.classify("LZ4HC"), "lz4")
        self.assertEqual(xtool.classify("aes"), "crypto")
        self.assertEqual(xtool.classify("plugx"), "other")

    def test_layout_names(self):
        with self.assertRaises(ValueError):
            xtool.Reader(w.reader(b""), "9.9")


class CensusToolTests(unittest.TestCase):
    """tools/xtool_census.py: every layout reads the same bytes at once, and the JSON holds
    counts only (no stream text)."""

    def test_tee_tries_every_layout(self):
        from tools import xtool_census as tool

        recs = [w.R([none_piece(b"x" * 50, gap=b"gap"),
                     w.P(codec=LZ4, option=1 | 12 << 3, old_size=70)], tail=b"end")]
        data = w.stream(recs, method=SECRET, res=[("secret.ini", b"abc")],
                        store=xtool.STORE_LIST, dups=[], dd_memory=0)
        tee = tool.Tee(list(xtool.LAYOUTS))
        tee.start()
        for i in range(0, len(data), 7):
            tee.put(data[i:i + 7])
        tee.end()
        self.assertTrue(tee.results["0.7.9"]["ok"])
        c = tee.results["0.7.9"]["census"]
        self.assertTrue(c.ended_cleanly)
        self.assertEqual(c.out_size, 3 + 50 + 70 + 3)
        # without the i64 after the deduplication list, the others go wrong
        self.assertFalse(tee.results["0.7.0"]["ok"])
        self.assertFalse(tee.results["0.6.9"]["ok"])
        js = tool.census_json(c)
        self.assertEqual(js["pieces_by_group"], {"7": 1, "13": 1})
        self.assertEqual(js["lz4_options"][0]["level"], 12)
        self.assertEqual(js["codec_list_classes"], {"other": 1})
        text = repr(js) + repr(tee.results)
        self.assertNotIn("plugx", text)
        self.assertNotIn("secret", text)


if __name__ == "__main__":
    unittest.main()
