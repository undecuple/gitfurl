"""Archives sealed with a non-standard CRC-32 polynomial (farc.CRC_VARIANTS): the CRC helpers,
detection from the index, a full extraction, a damaged file, mixed indexes, and the refusal
without gitfurl's native module. Only tiny archives built by tests/farc_writer.py are used."""

from __future__ import annotations

import functools
import random
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

try:
    from farc_writer import F, make_archive
except ImportError:  # run from the repository root
    from tests.farc_writer import F, make_archive

from gitfurl import extract, farc
from gitfurl.detect import detect

ALT = farc.CRC_VARIANTS["alt-8e09"]
alt = functools.partial(farc.crc32_py, poly=ALT)
NATIVE = farc.crc_native()
A = bytes(random.Random(5).getrandbits(8) for _ in range(5000))
B = b"hello, world\n" * 300
LINE = ("This archive uses a non-standard CRC-32 (polynomial 0x8E092638); all 3 of its index "
        "checksums match it, and each file is checked against it.")


class Helpers(unittest.TestCase):
    def test_known_values(self):
        self.assertEqual(ALT, 0x8E092638)
        self.assertEqual(farc.crc32_py(b"123456789", ALT), 0x37063D48)
        self.assertEqual(farc.crc32_py(b"123456789", farc.CRC_STANDARD), 0xCBF43926)
        self.assertEqual(farc.crc32(b"123456789"), zlib.crc32(b"123456789"))
        self.assertEqual(farc.crc32(b"123456789", poly=ALT), 0x37063D48)
        self.assertEqual(farc.crc_name(ALT), "alt-8e09")

    def test_streaming(self):
        whole = farc.crc32_py(A, ALT)
        self.assertEqual(farc.crc32_py(A[1234:], ALT, farc.crc32_py(A[:1234], ALT)), whole)
        self.assertEqual(farc.crc32(A[1234:], farc.crc32(A[:1234], poly=ALT), ALT), whole)

    @unittest.skipUnless(NATIVE, "gitfurl's native module is not built")
    def test_native_equals_python(self):
        native = farc._native.crc32_poly
        self.assertEqual(native(b"123456789", ALT), 0x37063D48)
        self.assertEqual(native(A, farc.CRC_STANDARD), zlib.crc32(A))
        big = A * 40  # over the size hashed with the interpreter held
        self.assertEqual(native(big, ALT), farc.crc32_py(big, ALT))
        self.assertEqual(native(big[7:], ALT, native(big[:7], ALT)), native(big, ALT))
        self.assertEqual(farc.crc32(bytearray(B), poly=ALT, large=True), alt(B))

    def test_without_the_module_only_small_inputs(self):
        with mock.patch.object(farc, "_native", None):
            self.assertFalse(farc.crc_native())
            self.assertEqual(farc.crc32(B, poly=ALT), alt(B))
            self.assertEqual(farc.crc32(A, large=True), zlib.crc32(A))  # zlib's: always
            with self.assertRaisesRegex(farc.FarcError, "0x8E092638.*native decoder module"):
                farc.crc32(B, poly=ALT, large=True)
            with mock.patch.object(farc, "CRC_PY_LIMIT", 100):
                with self.assertRaises(farc.FarcError):
                    farc.crc32(B, poly=ALT)


class Archives(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.path = self.base / "data.arc"
        self.env = {"XDG_DATA_HOME": str(self.base / "data"),
                    "XDG_STATE_HOME": str(self.base / "state"), "HOME": str(self.base)}
        (self.base / "data/gitfurl/prefixes/p1/drive_c").mkdir(parents=True)
        self.blocks = [("storing", [F("a.bin", A), F("sub", is_dir=True)]),
                       ("lzma", [F("b.txt", B, dirnum=1), F("c.txt", b"third")])]

    def write(self, **kwargs):
        kwargs.setdefault("crc32", alt)
        self.path.write_bytes(make_archive(self.blocks, ("", "sub"), **kwargs))

    def plan(self, **kwargs):
        return extract.plan_extract(self.path, "p1", self.env, **kwargs)

    def test_detected_from_the_index(self):
        self.write()
        arc = farc.read_archive(self.path)
        self.assertEqual((arc.crc_poly, arc.crc_checks, arc.warnings), (ALT, 3, []))
        self.assertEqual(arc.crc_note, LINE)
        self.assertIn(LINE, farc.summarise(arc))
        self.assertEqual([e.crc for e in arc.entries if not e.is_dir], [alt(A), alt(B),
                                                                         alt(b"third")])
        ev = next(e for e in detect(self.path).evidence if e.format == "FreeArc")
        self.assertIn("non-standard polynomial", ev.detail)
        self.assertIn(LINE, ev.lines)

    def test_standard_archives_are_unchanged(self):
        self.write(crc32=zlib.crc32)
        arc = farc.read_archive(self.path)
        self.assertEqual((arc.crc_poly, arc.crc_checks, arc.crc_note), (farc.CRC_STANDARD, 0,
                                                                        None))
        self.assertFalse(any("non-standard" in s for s in farc.summarise(arc)))

    def test_the_index_is_read_without_the_module(self):
        self.write()
        with mock.patch.object(farc, "_native", None):
            self.assertEqual(farc.read_archive(self.path).crc_poly, ALT)
            with self.assertRaisesRegex(extract.ExtractRefused,
                                        "non-standard CRC-32 .*0x8E092638.*not installed"):
                self.plan()

    @unittest.skipUnless(NATIVE, "gitfurl's native module is not built")
    def test_full_extraction(self):
        self.write()
        plan = self.plan()
        text = plan.describe()
        self.assertIn(f"    {LINE}", text)
        self.assertFalse(any("accept-bad-index-crc" in s for s in text))
        res = extract.extract(plan)
        self.assertTrue(res.ok, res.lines())
        self.assertEqual(res.files, 3)
        dest = self.base / "data/gitfurl/prefixes/p1/drive_c/Games/p1"
        self.assertEqual((dest / "a.bin").read_bytes(), A)
        self.assertEqual((dest / "sub" / "b.txt").read_bytes(), B)
        self.assertEqual((dest / "c.txt").read_bytes(), b"third")

    @unittest.skipUnless(NATIVE, "gitfurl's native module is not built")
    def test_a_damaged_file_is_removed(self):
        self.write()
        data = bytearray(self.path.read_bytes())
        data[8 + 100] ^= 1  # a stored byte of a.bin; its CRC in the index is unchanged
        self.path.write_bytes(data)
        res = extract.extract(self.plan())
        self.assertFalse(res.ok)
        self.assertEqual(res.crc_errors, ["a.bin"])
        name, stored, computed, what = res.crc_details[0]
        self.assertEqual((stored, what), (alt(A), "removed again"))
        self.assertEqual(computed, alt(bytes(data[8:8 + len(A)])))
        dest = self.base / "data/gitfurl/prefixes/p1/drive_c/Games/p1"
        self.assertFalse((dest / "a.bin").exists())
        self.assertEqual((dest / "sub" / "b.txt").read_bytes(), B)

    def test_a_mixed_index_is_damage(self):
        for kwargs in ({"crc32": zlib.crc32, "footer_crc32": alt},  # variant, then standard
                       {"crc32": alt, "footer_crc32": zlib.crc32},  # standard, then variant
                       {"bad_dir_crc": True}):  # the variant everywhere, one checksum off
            with self.subTest(kwargs=kwargs):
                self.write(**kwargs)
                with self.assertRaisesRegex(farc.FarcError, "failed its CRC check.*--accept"):
                    farc.read_archive(self.path)
                with self.assertRaisesRegex(extract.ExtractRefused, "--accept-bad-index-crc"):
                    self.plan()

    def test_a_mixed_index_accepted_falls_back_to_the_standard_crc(self):
        self.write(crc32=zlib.crc32, footer_crc32=alt)
        arc = farc.read_archive(self.path, accept_bad_index_crc=True)
        self.assertEqual((arc.crc_poly, arc.crc_note), (farc.CRC_STANDARD, None))
        self.assertEqual(len(arc.warnings), 2)  # the footer descriptor and the footer block
        self.assertIn("footer descriptor failed its CRC check", arc.warnings[0])
        res = extract.extract(self.plan(accept_bad_index_crc=True))
        self.assertTrue(res.ok, res.lines())  # its files are sealed with zlib's CRC-32

    def test_no_variant_matches(self):
        self.write(crc32=functools.partial(farc.crc32_py, poly=0x82F63B78))
        with self.assertRaisesRegex(farc.FarcError, "footer descriptor failed"):
            farc.read_archive(self.path)


if __name__ == "__main__":
    unittest.main()
