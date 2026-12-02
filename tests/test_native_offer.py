"""When options that only a Setup run uses choose the Wine/Proton route, gitfurl still works out
(read-only: headers and indexes) whether it could unpack the archives itself, and says so: the
command line's route line, and the window's offer ('Unpack natively instead') or the exact
reason it cannot (a bad index checksum, a method it does not handle, named, or the native
module missing). Synthetic installers and archives only; nothing is run."""

import unittest
from unittest import mock

try:
    from farc_writer import F
    from test_route import Base, lzma_blocks, no_process, run_cli
except ImportError:  # python -m unittest tests.test_native_offer
    from tests.farc_writer import F
    from tests.test_route import Base, lzma_blocks, no_process, run_cli

from gitfurl import farc
from gitfurl.detect import ROUTE_NATIVE, ROUTE_WINE, detect
from gitfurl.qt import model
from gitfurl.route import NATIVE_NOT_EITHER, NATIVE_POSSIBLE, choose_route


def fake_which(name):
    return f"/nonexistent/{name}" if name in ("wine", "umu-run") else None


def fmp3_blocks():
    return [("fmp3", [F("a.dat", b"payload")]), ("storing", [F("b.txt", b"x")])], ("",)


def precomp_blocks():
    return [("xt3u", [F("a.dat", b"payload")])], ("",)


class RouteLineTests(Base):
    def choose_with(self, *options, **kw):
        return choose_route(self.setup, "p1", detect(self.setup), "auto", self.env,
                            setup_options=list(options), **kw)

    def test_native_possible_is_said_and_kept(self):
        self.arc("NAME-01.bin", lzma_blocks())
        with no_process():
            choice = self.choose_with("--show-changes")
        self.assertEqual((choice.route, choice.chosen_by), (ROUTE_WINE, "gitfurl"))
        self.assertEqual(choice.native_alt.route, ROUTE_NATIVE)
        line = choice.line()
        self.assertIn("only a Setup run uses (--show-changes)", line)
        self.assertIn(NATIVE_POSSIBLE, line)
        self.assertIn("use --route native", line)
        self.assertEqual(line.count("\n"), 0)  # one line

    def test_bad_index_crc_is_the_reason(self):
        self.arc("NAME-01.bin", ([("storing", [F("a.txt", b"hello")])], ("",)),
                 bad_desc_crc=True)
        line = self.choose_with("--show-changes").line()
        self.assertIn(NATIVE_NOT_EITHER, line)
        self.assertIn("footer descriptor failed its CRC check", line)
        self.assertIn("--accept-bad-index-crc", line)
        self.assertNotIn(NATIVE_POSSIBLE, line)
        # accepted: the next reason shows, or the native route becomes possible
        choice = self.choose_with("--show-changes", accept_bad_index_crc=True)
        self.assertEqual(choice.native_alt.route, ROUTE_NATIVE)

    def test_a_named_method_gitfurl_does_not_handle(self):
        self.arc("NAME-01.bin", fmp3_blocks())
        line = self.choose_with("--portable").line()
        self.assertIn(NATIVE_NOT_EITHER, line)
        self.assertIn("a method gitfurl does not handle: fmp3 (1 of 2 data blocks)", line)

    def test_an_unknown_method_name_is_never_shown(self):
        self.arc("NAME-01.bin", ([("secretname", [F("a.dat", b"x")])], ("",)))
        line = self.choose_with("--portable").line()
        self.assertIn("a method gitfurl does not recognise (1 of 1 data blocks)", line)
        self.assertNotIn("secretname", line)

    def test_names_come_from_gitfurls_table_in_its_spelling(self):
        self.arc("NAME-01.bin", ([("FMP3:x9", [F("a.dat", b"x")]),
                                  ("Xt3D9a", [F("b.dat", b"y")]),
                                  ("secretname+lzma", [F("c.dat", b"z")]),
                                  ("storing", [F("d.dat", b"w")])], ("",)))
        line = self.choose_with("--portable").line()
        self.assertIn("uses a method gitfurl does not handle: fmp3, xt3d9a and a method "
                      "gitfurl does not recognise (3 of 4 data blocks)", line)
        for raw in ("FMP3", "x9", "Xt3D9a", "secretname"):
            self.assertNotIn(raw, line)

    def test_mpz_is_decoded_not_named_as_unhandled(self):
        self.assertNotIn("mpz", farc.OTHER_NAMES)
        m = farc.parse_method("mpz")
        self.assertTrue(m.supported)
        self.assertEqual(m.named, "")
        self.arc("NAME-01.bin", ([("mpz", [F("a.mp3", b"x")]),
                                  ("storing", [F("b.txt", b"y")])], ("",)))
        line = self.choose_with("--portable").line()
        self.assertNotIn("does not handle: mpz", line)
        self.assertNotIn("except: mpz", line)

    def test_settings_or_encryption_stay_unnamed(self):
        self.arc("NAME-01.bin", ([("lzma:1mb+aes-256/ctr:n1000", [F("a.dat", b"x")])], ("",)))
        line = self.choose_with("--portable").line()
        self.assertIn("uses a method gitfurl does not handle (1 of 1 data blocks)", line)
        self.assertNotIn("aes", line)

    def test_the_native_module_missing(self):
        self.arc("NAME-01.bin", precomp_blocks())
        with mock.patch("gitfurl.xtool.lz4_available", return_value=False):
            line = self.choose_with("--show-changes").line()
        self.assertIn("the precomp stage needs gitfurl's native decoder module", line)

    def test_no_options_unchanged(self):
        self.arc("NAME-01.bin", lzma_blocks())
        choice = self.choose_with()
        self.assertEqual(choice.route, ROUTE_NATIVE)
        self.assertIsNone(choice.native_alt)

    def test_cli_dry_run_route_line(self):
        self.arc("NAME-01.bin", lzma_blocks())
        with no_process():
            code, out, _ = run_cli("install", str(self.setup), "--prefix", "p1", "--dry-run",
                                   "--show-changes", "--no-memory-limit")
        self.assertEqual(code, 0)
        self.assertIn("route: wine (chosen by gitfurl)", out)
        self.assertIn(f"{NATIVE_POSSIBLE}; to have gitfurl unpack the archives itself instead, "
                      "use --route native", out)

    def test_method_names_are_a_fixed_list(self):
        self.assertEqual(farc.parse_method("fmp3").named, "fmp3")
        self.assertEqual(farc.parse_method("fmp3:x").named, "fmp3")
        self.assertEqual(farc.parse_method("FmP3").named, "fmp3")  # gitfurl's spelling
        self.assertEqual(farc.parse_method("other").named, "")
        self.assertTrue(farc.parse_method("other").unknown)
        self.assertEqual(farc.parse_method("lzma:bad").named, "")  # settings, not the name
        self.assertFalse(farc.parse_method("lzma:bad").unknown)
        self.assertFalse(farc.parse_method("dispack070").unknown)  # x86: decoded
        self.assertTrue(farc.parse_method("dispack070").supported)
        for name in farc.OTHER_NAMES.values():
            self.assertFalse(farc.parse_method(name).supported, name)


class ModelTests(Base):
    def prepare(self, **kw):
        return model.prepare(str(self.setup), model.Options(memory_limit=False, **kw),
                             which=fake_which)

    def test_offer_when_native_is_possible(self):
        self.arc("NAME-01.bin", lzma_blocks())
        page = self.prepare(show_changes=True)
        self.assertEqual(page.route, "wine")
        self.assertIn("gitfurl could unpack these archives itself", page.native_offer)
        self.assertIn("'Show what the installer changed on my system' needs Setup, so Setup "
                      "runs", page.native_offer)
        self.assertEqual(page.native_why, "")
        both = self.prepare(show_changes=True, runtime="proton")
        self.assertIn("and 'Runtime for Setup: Proton' need Setup", both.native_offer)

    def test_default_route_unchanged(self):
        self.arc("NAME-01.bin", lzma_blocks())
        page = self.prepare()
        self.assertEqual(page.route, "native")
        self.assertEqual((page.native_offer, page.native_why), ("", ""))

    def test_unattended_alone_does_not_choose_setup(self):
        # The window's "Install without Setup's windows" applies only on the Wine/Proton
        # route; it is not counted as a Setup-only option (the command line's --unattended
        # is).
        self.arc("NAME-01.bin", lzma_blocks())
        self.assertEqual(self.prepare(unattended=True).route, "native")

    def test_bad_crc_why_and_the_offer_to_read_it(self):
        self.arc("NAME-01.bin", ([("storing", [F("a.txt", b"hello")])], ("",)),
                 bad_desc_crc=True)
        page = self.prepare(show_changes=True)
        self.assertEqual(page.route, "wine")
        self.assertTrue(page.crc_offer)
        self.assertEqual(page.native_offer, "")
        self.assertTrue(page.native_why.startswith("The native route is not possible:"))
        self.assertIn("footer descriptor failed its CRC check", page.native_why)
        self.assertNotIn("--accept-bad-index-crc", page.native_why)  # the window's words
        page = self.prepare(show_changes=True, accept_bad_index_crc=True)
        self.assertIn("gitfurl could unpack these archives itself", page.native_offer)

    def test_method_and_module_why(self):
        self.arc("NAME-01.bin", fmp3_blocks())
        why = self.prepare(show_changes=True).native_why
        self.assertTrue(why.startswith("gitfurl unpacks natively except: fmp3. The native route "
                                       "is not possible:"), why)
        self.assertEqual(model.except_names("a method gitfurl does not handle: fmp3, rzs and a "
                                            "method gitfurl does not recognise (2 of 2"),
                         ["fmp3", "rzs"])
        self.assertEqual(model.except_names("a method gitfurl does not handle: evil (1 of 1"),
                         [])  # only names from gitfurl's own table
        (self.src / "NAME-01.bin").unlink()
        self.arc("NAME-01.bin", precomp_blocks())
        with mock.patch("gitfurl.xtool.lz4_available", return_value=False):
            why = self.prepare(show_changes=True).native_why
        self.assertIn("The native module is not installed; the cm, tor, grzip, bz3, precomp "
                      "and mpz methods need it", why)


if __name__ == "__main__":
    unittest.main()
