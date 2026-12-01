"""LZ4 1.8.3 in the native module (vendored C, native/gitfurl-codecs/vendor/lz4-1.8.3) and
xtool.lz4_rebuild: round trips through a small LZ4 block decoder written here, and
determinism vectors.

The vectors are the length and SHA-256 of each block. They were made with the module and
checked against two separate builds of LZ4's v1.8.3 tag (gcc 16.2.0 -O0 and clang 21.1.8
-O2, from a checkout of the tag, not the vendored copy), each calling the same function with
the same capacity, LZ4F_compressFrameBound(n, NULL); all three gave the same bytes
(2026-12-01). The inputs are synthetic and made by `sample` below.
"""

from __future__ import annotations

import hashlib
import unittest

from gitfurl import xtool

try:
    from gitfurl import _codecs
except ImportError:  # pragma: no cover - depends on the installation
    _codecs = None

NATIVE = _codecs is not None and hasattr(_codecs, "lz4hc_compress")
WORDS = (b"block ", b"index ", b"stream ", b"piece ", b"header ", b"record ", b"tail ",
         b"\x00\x00\x00\x00", b"\xff\xfe", b"0123456789")


def sample(n: int, seed: int) -> bytes:
    """Deterministic test input: words from a short list with some noise bytes."""
    x, out = seed & 0xFFFFFFFF, bytearray()
    while len(out) < n:
        x = (x * 1103515245 + 12345) & 0xFFFFFFFF
        out += WORDS[(x >> 16) % len(WORDS)]
        if x & 0x300 == 0:
            out.append(x >> 24)
    return bytes(out[:n])


def lz4_block_decode(src: bytes, limit: int) -> bytes:
    """A plain LZ4 block decoder (the format of LZ4's lz4_Block_format.md), for round trips
    independent of the C library."""
    out, i = bytearray(), 0
    while True:
        token = src[i]
        i += 1
        n = token >> 4
        if n == 15:
            while True:
                b = src[i]
                i += 1
                n += b
                if b != 255:
                    break
        out += src[i:i + n]
        i += n
        if i == len(src):
            break
        off = src[i] | src[i + 1] << 8
        i += 2
        if not 0 < off <= len(out):
            raise ValueError("bad offset")
        m = token & 15
        if m == 15:
            while True:
                b = src[i]
                i += 1
                m += b
                if b != 255:
                    break
        for _ in range(m + 4):
            out.append(out[-off])
        if len(out) > limit:
            raise ValueError("too long")
    return bytes(out)


# (input size, seed, function, level or acceleration) -> (block length, SHA-256)
VECTORS = {
    (131072, 21, "hc", 1): (38120,
                            "bd49b5c1bc1d1332c64b47222be80b5a8fe706171e9181deddb298aee1a04791"),
    (131072, 21, "hc", 3): (37061,
                            "d14d5ec3dd0e6d4c066d5eaa3cd86ff47a97ad95702e02aab4a85cf1fae29885"),
    (131072, 21, "hc", 4): (35939,
                            "e7ff040b01137ec9c72f6cfef7a77a82128c580787cd9515d8a353b5eeb30594"),
    (131072, 21, "hc", 9): (32810,
                            "a80fbc955c40557edf1358fb893961261212aec0443991cd9a8746da3e39d2f4"),
    (131072, 21, "hc", 10): (32403,
                             "bfd553160c86741c4909d7432cbe14dbdad14b63d798b8d8d087358f34d1189f"),
    (131072, 21, "hc", 12): (31433,
                             "8fbfc31dc78d4b5640771002262c3330a4f3b42a37ad1d9ecd28ab46aa80ecad"),
    (131072, 21, "fast", 1): (55759,
                              "074c2391cf5b30688339ea6147f37499410b9b59dca31255957552746485b9f9"),
    (131072, 21, "fast", 8): (58710,
                              "6c643cfa5a3cabb9ddcf0300d8e1cbaeb6a661b6222861f1ba0ac3359cdbd323"),
    (65536, 22, "hc", 1): (19315,
                           "5bdcbf838a5ac7b119e7c4197bfd4d5ce8266f4e4ad5bada311263afb67988f1"),
    (65536, 22, "hc", 3): (18830,
                           "e153212a2f223977b73c128361d7b65d66e7f8187d22390e93ec11c2585c4b7d"),
    (65536, 22, "hc", 4): (18238,
                           "8e5ba7cf4952135f45274ac6cb8f815c2d5801abc02a2bbec6e353d8773902fd"),
    (65536, 22, "hc", 9): (16948,
                           "02a0cff94a0c9dfb82ad08db9be26ab4ac3828579d2eff2023e4eba3759ee889"),
    (65536, 22, "hc", 10): (16762,
                            "2c0544e0cfe14627147654ae2588ed0f83cea4edabca378515f99fd8a0aec600"),
    (65536, 22, "hc", 12): (16373,
                            "b3f125eefde37163ebfcfdc8e26a1a6b25c99ae3e8b5027bc51cadf738d73e91"),
    (65536, 22, "fast", 1): (29420,
                             "845468292fa3068223ef9d35b96fb405769c7c8350e9872d1f181405276e7e90"),
    (65536, 22, "fast", 8): (30154,
                             "d94d3d31f83eabd6f58758b15581c18cc5d54a80b481bb67f7d5ff604d6dbf15"),
    (4099, 23, "hc", 1): (1392,
                          "d038334cb73ced39984319879f158c576d1da61aa03c684b518f064357c1b276"),
    (4099, 23, "hc", 3): (1381,
                          "a9e12cf65a9d82a33e3186056a6557de0f354520ebef270a08733f61eb172793"),
    (4099, 23, "hc", 4): (1380,
                          "10802421cf0561f44a86b29720ed9bf24098454bd5dbed650a8b62dafad26ab7"),
    (4099, 23, "hc", 9): (1377,
                          "f340f3de737b98d58ab13593e1eccb0187a6448e3d898b8cc82ed9456f5cebe0"),
    (4099, 23, "hc", 10): (1369,
                           "b3d7d67749580e4e8a40ec6c3c925aa336123aea7696cc9addf5c22c9915392f"),
    (4099, 23, "hc", 12): (1369,
                           "880a2a4529c4ef32119d873b2f0aa7a75a769f0cf4b6e0b947348999e6836935"),
    (4099, 23, "fast", 1): (1936,
                            "1616a7ef6b6bf073470a3952d5adf21c30ca4cae5d616bfd9d3a06401eaacc39"),
    (4099, 23, "fast", 8): (2142,
                            "bcc780255943c4340c454e7e8e7f39432f7dffb29daf771a99ba8523c69acc49"),
    (777, 24, "hc", 1): (357,
                         "a536f949323e6cc618ebd2deba51867ebf3773d902c911994ba966041f60ed1f"),
    (777, 24, "hc", 3): (357,
                         "a536f949323e6cc618ebd2deba51867ebf3773d902c911994ba966041f60ed1f"),
    (777, 24, "hc", 4): (357,
                         "a536f949323e6cc618ebd2deba51867ebf3773d902c911994ba966041f60ed1f"),
    (777, 24, "hc", 9): (357,
                         "a536f949323e6cc618ebd2deba51867ebf3773d902c911994ba966041f60ed1f"),
    (777, 24, "hc", 10): (357,
                          "87453e0568615d21c6851c5f3cb2f100f237f1d57455d2ce0768a9faa75060d4"),
    (777, 24, "hc", 12): (357,
                          "87453e0568615d21c6851c5f3cb2f100f237f1d57455d2ce0768a9faa75060d4"),
    (777, 24, "fast", 1): (407,
                           "ca42ea25f2241ecc7f1599a4453c8944fcb5e699eae6ee1d7f305c9c8a20db53"),
    (777, 24, "fast", 8): (518,
                           "5de72f99dff16d2c7b4625486a393625d37d99f69d45a79e28ff8b1198e887a5"),
    (100000, 25, "hc", 1): (29254,
                            "e2014f41f5fb93acb5998fba700577e765f9ff02d54d75f6c0c50bd6f3b3d915"),
    (100000, 25, "hc", 3): (28481,
                            "8dc1c7c74b8c185fdf4da5d60afab52df9ba4a5d56782e726c321d37305923ff"),
    (100000, 25, "hc", 4): (27601,
                            "dd1e20835f945b32c69cc33c1a95ab6fb482fb8329e265a4e8c4a8290f7e1aea"),
    (100000, 25, "hc", 9): (25293,
                            "b18d1b3484234ebe6e75f9853dc4f564501ee79f60099261ccc9b61527feaab7"),
    (100000, 25, "hc", 10): (25016,
                             "ea2520e6a91c3211bb2792ac5029fb901e5f96293e273591c38bac3e2eb294a2"),
    (100000, 25, "hc", 12): (24324,
                             "fd6bfc4fd4f6696a654ec5b967c2c08f008116b6748af060b0eefcdbea4a21e0"),
    (100000, 25, "fast", 1): (42520,
                              "49b0b86f8166bcc611b063545f7c3d82532708eb924c09bdaab82aa11f27918a"),
    (100000, 25, "fast", 8): (44835,
                              "1da17549f11677d8a48cef98d1dfe2473887e44351e7b9496740f5321a15ee92"),
}


@unittest.skipUnless(NATIVE, "the native module with LZ4 is not built")
class Lz4Native(unittest.TestCase):
    def test_version_and_bounds(self):
        self.assertEqual(_codecs.LZ4_VERSION, 10803)
        self.assertEqual(_codecs.lz4_compress_bound(131072), 131072 + 131072 // 255 + 16)
        # XTool's capacity: 64 KiB blocks of 4-byte headers, 7-byte frame header, end mark
        self.assertEqual(_codecs.lz4f_frame_bound(131072), 131103)
        self.assertLess(_codecs.lz4f_frame_bound(131072), _codecs.lz4_compress_bound(131072))

    def test_round_trips(self):
        for n, seed in ((1, 1), (12, 2), (13, 3), (300, 4), (65536, 5), (131072, 6),
                        (200_003, 7)):
            d = sample(n, seed)
            bound = _codecs.lz4f_frame_bound(n)
            for level in (1, 2, 3, 4, 9, 10, 11, 12):
                c = _codecs.lz4hc_compress(d, level, bound)
                self.assertEqual(lz4_block_decode(c, n), d, (n, level))
            for accel in (1, 2, 8):
                c = _codecs.lz4_compress_fast(d, accel)
                self.assertEqual(lz4_block_decode(c, n), d, (n, accel))

    def test_empty_input(self):
        self.assertEqual(_codecs.lz4hc_compress(b"", 12, _codecs.lz4f_frame_bound(0)), b"\x00")
        self.assertEqual(_codecs.lz4_compress_fast(b"", 1), b"\x00")

    def test_vectors(self):
        self.assertTrue(VECTORS)
        for (n, seed, fn, p), (size, digest) in VECTORS.items():
            d = sample(n, seed)
            if fn == "hc":
                c = _codecs.lz4hc_compress(d, p, _codecs.lz4f_frame_bound(n))
            else:
                c = _codecs.lz4_compress_fast(d, p)
            self.assertEqual((len(c), hashlib.sha256(c).hexdigest()), (size, digest),
                             (n, seed, fn, p))

    def test_capacity_refusals(self):
        d = sample(1000, 9)
        with self.assertRaises(_codecs.Lz4Error):
            _codecs.lz4hc_compress(d, 12, 0)
        with self.assertRaises(_codecs.Lz4Error):  # more than any input of this size needs
            _codecs.lz4hc_compress(d, 12, max(_codecs.lz4_compress_bound(1000),
                                              _codecs.lz4f_frame_bound(1000)) + 1)
        with self.assertRaises(_codecs.Lz4Error):  # does not fit
            _codecs.lz4hc_compress(d, 12, 8)
        with self.assertRaises(_codecs.Lz4Error):
            _codecs.lz4_compress_fast(d, 1, 8)

    def test_capacity_at_bound_same_block(self):
        d = sample(131072, 10)
        a = _codecs.lz4hc_compress(d, 12, _codecs.lz4f_frame_bound(len(d)))
        b = _codecs.lz4hc_compress(d, 12, _codecs.lz4_compress_bound(len(d)))
        self.assertEqual(a, b)


@unittest.skipUnless(NATIVE, "the native module with LZ4 is not built")
class Lz4Rebuild(unittest.TestCase):
    def test_rebuild_by_option_word(self):
        d = sample(50_000, 11)
        # 0.7.9 bits: variant 1 (lz4hc) in bits 0-2, level 12 in bits 3-6
        word = 1 | 12 << 3
        opt = xtool.lz4_option(word, "b")
        self.assertEqual((opt.variant, opt.level, opt.block), ("lz4hc", 12, 0))
        block = xtool.lz4_rebuild(d, opt)
        self.assertEqual(block, _codecs.lz4hc_compress(d, 12, _codecs.lz4f_frame_bound(len(d))))
        self.assertEqual(lz4_block_decode(block, len(d)), d)
        # the same word under the older bits: lz4hc, level 3
        old = xtool.lz4_option(word, "a")
        self.assertEqual((old.variant, old.level), ("lz4hc", 3))
        self.assertEqual(xtool.lz4_rebuild(d, old),
                         _codecs.lz4hc_compress(d, 3, _codecs.lz4f_frame_bound(len(d))))
        fast = xtool.lz4_option(0 | 4 << 7, "b")
        self.assertEqual(xtool.lz4_rebuild(d, fast), _codecs.lz4_compress_fast(d, 4))

    def test_rebuild_refuses_other_forms(self):
        d = sample(1000, 12)
        for word in (1 | 12 << 3 | 1 << 31, 1 | 12 << 3 | 64 << 15, 2 | 9 << 3):
            with self.assertRaises(xtool.Unsupported):
                xtool.lz4_rebuild(d, xtool.lz4_option(word, "b"))


@unittest.skipUnless(NATIVE, "the native module with LZ4 is not built")
class RebuildTrialTool(unittest.TestCase):
    """tools/xtool_census.py --rebuild-trial on a synthetic stream: lengths per bit order,
    duplicates, and the files' CRC-32 walk over the rebuilt output."""

    def test_trial(self):
        import collections
        import zlib

        from gitfurl import farc
        from tools import xtool_census as tool

        try:
            import xtool_writer as w
        except ImportError:
            from tests import xtool_writer as w
        word = 1 | 12 << 3  # lz4hc level 12 (0.7.9 bits), level 3 under the old bits
        a, b = sample(70_000, 31), sample(9_000, 32)
        ca, cb = (_codecs.lz4hc_compress(d, 12, _codecs.lz4f_frame_bound(len(d)))
                  for d in (a, b))
        self.assertNotEqual(len(ca), len(_codecs.lz4hc_compress(
            a, 3, _codecs.lz4f_frame_bound(len(a)))))
        recs = [w.R([w.P(gap=b"head", payload=a, old_size=len(ca), option=word),
                     w.P(gap=b"", payload=b, old_size=len(cb), option=word)], tail=b"t1"),
                w.R([w.P(gap=b"mid", kind=xtool.KIND_DUPLICATED, option=0)], tail=b"end")]
        data = w.stream(recs, store=xtool.STORE_LIST, dups=[(0, 1)], dd_memory=len(ca))
        expect = b"head" + ca + cb + b"t1" + b"mid" + ca + b"end"
        cuts = [0, 10, 10, len(expect) // 2, len(expect)]  # one empty file
        parts = [expect[cuts[i]:cuts[i + 1]] for i in range(len(cuts) - 1)]
        # the last file is sealed with the other polynomial; the empty one matches both
        alt = farc.CRC_VARIANTS["alt-8e09"]
        files = [(len(x), zlib.crc32(x)) for x in parts[:-1]]
        files.append((len(parts[-1]), farc.crc32(parts[-1], poly=alt)))
        # an MD5 list of other origin: every file's MD5 once, and one unrelated entry
        md5s = collections.Counter(hashlib.md5(x).hexdigest() for x in parts)
        md5s[hashlib.md5(b"other").hexdigest()] += 1
        # a window of one byte: every record is emitted as soon as the next one is read
        for window in (1, 1 << 30):
            out = tool.rebuild_trial(w.reader(data), files, farc.CRC_VARIANTS, 3, window,
                                     md5s)
            new = out["0.7.9"]
            self.assertEqual((new["length_match"], new.get("length_mismatch", 0)), (2, 0))
            self.assertEqual((new["duplicates"], new.get("duplicates_unresolved", 0)), (1, 0))
            self.assertEqual(new["sha256"], hashlib.sha256(expect).hexdigest())
            self.assertEqual((new["crc_matched"], new["files_total"], new["bytes_past_files"]),
                             ({"standard": 3, "alt-8e09": 2}, 4, 0))
            self.assertEqual(new["md5_matched"], 4)
            old = out["old"]
            self.assertEqual(old.get("length_match", 0) + old["length_mismatch"], 2)
            self.assertGreaterEqual(old["length_mismatch"], 1)
            self.assertLess(old["crc_matched"]["standard"], 3)
            self.assertLess(old["md5_matched"], 4)
            self.assertTrue(out["ended_cleanly"])
            self.assertEqual((out["pieces"], out["not_rebuilt"]), (3, 0))


@unittest.skipUnless(NATIVE, "the native module with LZ4 is not built")
class Md5SetFile(unittest.TestCase):
    def test_only_md5_lines(self):
        import tempfile
        from pathlib import Path

        from tools import xtool_census as tool

        with tempfile.TemporaryDirectory() as d:
            ok = Path(d, "ok")
            ok.write_text("D41D8CD98F00B204E9800998ECF8427E\n\n" + "0" * 32 + "\n" + "0" * 32 + "\n")
            got = tool.read_md5_set(ok)
            self.assertEqual(got, {"d41d8cd98f00b204e9800998ecf8427e": 1, "0" * 32: 2})
            bad = Path(d, "bad")
            bad.write_text("0" * 32 + " *name\n")
            with self.assertRaises(tool.CensusError):
                tool.read_md5_set(bad)


class Lz4Missing(unittest.TestCase):
    def test_without_module(self):
        from unittest import mock

        with mock.patch.object(xtool, "_codecs", None):
            self.assertFalse(xtool.lz4_available())
            with self.assertRaises(xtool.Unsupported):
                xtool.lz4_rebuild(b"x", xtool.lz4_option(1 | 12 << 3, "b"))


class BlockDecoder(unittest.TestCase):
    def test_spec_example(self):
        # literals "abcd", then a match of 4 at offset 4, then the last literals "e"
        block = bytes([0x40]) + b"abcd" + bytes([4, 0]) + bytes([0x10]) + b"e"
        self.assertEqual(lz4_block_decode(block, 100), b"abcdabcde")


if __name__ == "__main__":
    unittest.main()
