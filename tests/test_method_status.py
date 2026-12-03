"""The status of each method gitfurl knows of but does not decode (farc's one table: planned,
or needs Setup), in the refusal, the command line's route line and its --json "methods".
Synthetic installers and archives only; nothing is run."""

import json
import unittest
from unittest import mock

try:
    from farc_writer import F
    from test_native_offer import fmp3_blocks
    from test_route import Base, lzma_blocks, no_process, run_cli
except ImportError:  # python -m unittest tests.test_method_status
    from tests.farc_writer import F
    from tests.test_native_offer import fmp3_blocks
    from tests.test_route import Base, lzma_blocks, no_process, run_cli

from gitfurl import farc
from gitfurl.detect import detect
from gitfurl.route import choose_route

PLANNED = ()  # only while someone works on a decoder; none at present
NEEDS_SETUP = ("lolz", "rzs", "xt3d9a", "pja", "fmp3", "fpng", "msc", "ppmd", "lzp", "dict", "mm",
               "tta", "zstd", "lz4", "bzip2", "deflate")


def several_blocks():
    """Four named methods and one gitfurl does not recognise."""
    return [("rzs", [F("a.dat", b"a")]), ("msc", [F("b.dat", b"b")]),
            ("lolz", [F("c.dat", b"c")]), ("zstd", [F("d.dat", b"d")]),
            ("secretname", [F("e.dat", b"e")]), ("storing", [F("f.txt", b"f")])], ("",)


class StatusTableTests(unittest.TestCase):
    def test_one_table_with_the_two_statuses(self):
        self.assertEqual(set(farc.METHOD_STATUS), set(PLANNED) | set(NEEDS_SETUP))
        for name in PLANNED:
            self.assertEqual(farc.method_status(name), farc.STATUS_PLANNED, name)
            self.assertEqual(farc.status_words(name),
                             "not decoded yet; support is being worked on")
        for name in NEEDS_SETUP:
            self.assertEqual(farc.method_status(name), farc.STATUS_SETUP, name)
            self.assertEqual(farc.status_words(name), "not decoded; Setup would be used")
        self.assertEqual(set(farc.OTHER_NAMES.values()), set(farc.METHOD_STATUS))
        self.assertEqual((farc.method_status("secretname"), farc.status_words("lzma")), ("", ""))

    def test_a_planned_method_reads_as_planned(self):
        # no method is planned at present; the mechanism still gives its words
        with mock.patch.dict(farc.METHOD_STATUS, {"fmp3": farc.STATUS_PLANNED}):
            self.assertEqual(farc.method_status("fmp3"), "planned")
            self.assertEqual(farc.status_words("fmp3"),
                             "not decoded yet; support is being worked on")
        self.assertEqual(farc.method_status("fmp3"), "needs-setup")
        self.assertNotIn(farc.STATUS_PLANNED, farc.METHOD_STATUS.values())

    def test_no_dates_are_promised(self):
        for words in farc.STATUS_WORDS.values():
            self.assertNotRegex(words, r"\d")
            for word in ("soon", "next", "release", "version"):
                self.assertNotIn(word, words)


class RefusalTests(Base):
    def choose(self, *options):
        return choose_route(self.setup, "p1", detect(self.setup), "auto", self.env,
                            setup_options=list(options))

    def test_each_named_method_has_its_status(self):
        self.arc("NAME-01.bin", several_blocks())
        choice = self.choose()
        line = choice.line()
        self.assertIn("5 of 6 data blocks use a method gitfurl does not handle: "
                      "lolz (not decoded; Setup would be used), "
                      "msc (not decoded; Setup would be used), "
                      "rzs (not decoded; Setup would be used), "
                      "zstd (not decoded; Setup would be used) and a method "
                      "gitfurl does not recognise;", line)
        self.assertNotIn("secretname", line)
        self.assertEqual(choice.refused_methods(), (("lolz", "msc", "rzs", "zstd"), True))
        # through the Setup-only options' look at the native route too
        alt = self.choose("--show-changes")
        self.assertEqual(alt.refused_methods(), (("lolz", "msc", "rzs", "zstd"), True))


class CliTests(Base):
    def dry_run(self, *extra):
        with no_process():
            return run_cli("install", str(self.setup), "--prefix", "p1", "--dry-run",
                           "--no-memory-limit", *extra)

    def test_route_line_and_json_status(self):
        self.arc("NAME-01.bin", several_blocks())
        code, out, err = self.dry_run()
        self.assertEqual(code, 0, err)
        self.assertIn("msc (not decoded; Setup would be used)", out)
        code, raw, err = self.dry_run("--json")
        self.assertEqual(code, 0, err)
        data = json.loads(raw)
        self.assertEqual(data["route"], "wine")
        self.assertEqual(data["methods"], [
            {"name": "lolz", "status": "needs-setup"}, {"name": "msc", "status": "needs-setup"},
            {"name": "rzs", "status": "needs-setup"}, {"name": "zstd", "status": "needs-setup"},
            {"name": None, "status": None}])
        self.assertNotIn("secretname", raw)

    def test_json_methods_empty_on_the_native_route(self):
        self.arc("NAME-01.bin", lzma_blocks())
        code, raw, err = self.dry_run("--json")
        self.assertEqual(code, 0, err)
        data = json.loads(raw)
        self.assertEqual((data["route"], data["methods"]), ("native", []))

    def test_json_methods_across_archives(self):
        self.arc("NAME-01.bin", fmp3_blocks())
        self.arc("NAME-02.bin", ([("msc", [F("b.dat", b"b")])], ("",)))
        self.arc("NAME-03.bin", fmp3_blocks())
        for args in ((), ("--show-changes",)):
            with self.subTest(args=args):
                code, raw, err = self.dry_run("--json", *args)
                self.assertEqual(code, 0, err)
                self.assertEqual(json.loads(raw)["methods"], [
                    {"name": "fmp3", "status": "needs-setup"},
                    {"name": "msc", "status": "needs-setup"},
                ])

    def test_json_methods_across_stages_in_one_block(self):
        self.arc("NAME-01.bin", ([("fmp3+secretname+MSC", [F("a.dat", b"a")])], ("",)))
        code, raw, err = self.dry_run("--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(raw)["methods"], [
            {"name": "fmp3", "status": "needs-setup"},
            {"name": "msc", "status": "needs-setup"},
            {"name": None, "status": None},
        ])
        self.assertNotIn("secretname", raw)

    def test_json_methods_empty_when_the_check_is_skipped_or_cannot_read_the_index(self):
        self.arc("NAME-01.bin", fmp3_blocks())
        code, raw, err = self.dry_run("--json", "--route", "wine")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(raw)["methods"], [])
        self.arc("NAME-01.bin", fmp3_blocks(), bad_desc_crc=True)
        code, raw, err = self.dry_run("--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(raw)["methods"], [])

    def test_json_methods_with_a_setup_only_option(self):
        self.arc("NAME-01.bin", fmp3_blocks())
        code, raw, err = self.dry_run("--show-changes", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(raw)["methods"], [{"name": "fmp3", "status": "needs-setup"}])


if __name__ == "__main__":
    unittest.main()
