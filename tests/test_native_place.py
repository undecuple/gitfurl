"""Which archive and method a native unpack is on: route.NativePlace from a synthetic
two-archive installer, the planview words, the event log's progress events and the command
line's --progress lines. Synthetic archives only (tests/farc_writer.py); no Wine."""

import json
import unittest

try:
    from test_route import Base, chain_blocks, lzma_blocks, no_process
except ImportError:  # python -m unittest tests.test_native_place
    from tests.test_route import Base, chain_blocks, lzma_blocks, no_process

from gitfurl import activity, planview, route
from gitfurl.detect import detect
from gitfurl.farc import KIND_OTHER
from gitfurl.route import NativeInstallPlan, NativePlace, choose_route


class PlaceWordsTests(unittest.TestCase):
    def test_method_words(self):
        self.assertEqual(planview.method_words("srep+lzma"), "srep + lzma")
        self.assertEqual(planview.method_words("lzma"), "lzma")
        self.assertEqual(planview.method_words(KIND_OTHER), KIND_OTHER)
        self.assertEqual(planview.method_words(""), "")

    def test_place_text(self):
        place = NativePlace("data1", 1, 2, "srep+lzma")
        self.assertEqual(planview.native_place_text(place),
                         "data1 · archive 1 of 2 · srep + lzma")
        self.assertEqual(planview.native_place_text(None), "")
        self.assertEqual(planview.native_place_text(NativePlace("a", 2, 2, "")),
                         "a · archive 2 of 2")

class TwoArchiveTests(Base):
    def setUp(self):
        super().setUp()
        self.arc("NAME-01.bin", lzma_blocks())
        self.arc("NAME-02.bin", chain_blocks())
        self.make_prefix()
        choice = choose_route(self.setup, "p1", detect(self.setup), "auto", self.env)
        self.plan = NativeInstallPlan(self.setup, "p1", self.prefix, choice, False, "/x/wine")

    def run_it(self, **kw):
        samples, places = [], []
        where = [None]

        def place(p):
            where[0] = p
            places.append(p)

        with no_process():
            res = route.run_native(
                self.plan, progress_interval=0.0, env=self.env,
                on_progress=lambda _d, _t, _e: samples.append(where[0]),
                on_place=place, **kw)
        self.assertEqual(res.status, 0, res.lines)
        return res, samples, places

    def test_places_report_the_archive_index_count_and_method(self):
        _res, samples, places = self.run_it()
        self.assertEqual([(p.archive, p.index, p.count, p.method) for p in places],
                         [("NAME-01", 1, 2, "lzma"),
                          ("NAME-02", 2, 2, "rep+exe+delta+lzma"),
                          ("NAME-02", 2, 2, "storing")])
        self.assertEqual(set(samples), set(places))
        self.assertEqual(samples[-1], places[-1])

    def test_method_names_are_gitfurls_own(self):
        _res, _samples, places = self.run_it()
        for p in places:
            self.assertNotIn(":", p.method)  # never the archive's text (lzma:1mb, rep:1mb)
            self.assertTrue(set(p.method.split("+")) <= {"lzma", "rep", "exe", "delta",
                                                         "storing"}, p.method)

    def test_event_log_progress_events_add_the_place(self):
        res, _samples, _places = self.run_it(detailed_log=True)
        events = [json.loads(line) for line in res.events_path.read_text().splitlines()]
        progress = [e for e in events if e["event"] == "progress"]
        self.assertTrue(progress)
        for e in progress:  # the old keys are all still there
            self.assertTrue({"bytes_written", "total_bytes", "percent"} <= set(e))
        last = progress[-1]
        self.assertEqual((last["archive"], last["archive_index"], last["archives"],
                          last["method"]), ("NAME-02", 2, 2, "storing"))

    def test_older_callers_without_on_place_still_work(self):
        seen = []
        with no_process():
            res = route.run_native(self.plan, progress_interval=0.0, env=self.env,
                                   on_progress=lambda d, t, e: seen.append((d, t)))
        self.assertEqual(res.status, 0)
        self.assertTrue(seen)

    def test_perform_native_passes_on_place_through(self):
        places = []
        with no_process():
            out = route.perform_native(self.plan, route.NativeControl(), memory_limit=False,
                                       env=self.env, progress_interval=0.0,
                                       on_place=places.append)
        self.assertEqual(out.status, 0, out.message)
        self.assertEqual([p.index for p in places], [1, 2, 2])

    def test_cli_progress_lines_name_the_archive(self):
        record = activity.Activity()
        block = activity.Printer(record, 3600, None, terminal=True)
        flat = activity.Printer(record, 3600, None, terminal=False)
        seen = []

        def on_progress(_d, _t, _e):  # inside a block: the record is active
            if record.snapshot().active:
                seen.append((block.text().splitlines()[0], flat.text()))

        with no_process():
            route.run_native(self.plan, progress_interval=0.0, env=self.env,
                             activity=record, on_progress=on_progress)
        firsts = {first for first, _ in seen}
        self.assertIn("[progress] native unpack: data block 1 of 1 in NAME-01.bin (lzma), "
                      "archive 1 of 2", firsts)
        self.assertIn("[progress] native unpack: data block 1 of 2 in NAME-02.bin "
                      "(rep+exe+delta+lzma), archive 2 of 2", firsts)
        for _first, line in seen:  # the one-line form: the same start, the archive at the end
            self.assertTrue(line.startswith("[progress] native unpack: block "), line)
            self.assertRegex(line, r"; archive [12] of 2$")


class ActivityCompatTests(unittest.TestCase):
    def test_lines_without_the_archive_count_are_unchanged(self):
        record = activity.Activity()
        record.begin_run(10, 1)
        record.begin_block("a.arc", 0, 3, "lzma", 10, 10, 1, [])
        s = record.snapshot()
        self.assertEqual(s.archives, 0)
        self.assertEqual(activity.block_lines(s)[0],
                         "native unpack: data block 1 of 3 in a.arc (lzma)")
        self.assertNotIn("archive 1 of", activity.one_line(s))

    def test_lines_with_the_archive_count(self):
        record = activity.Activity()
        record.begin_run(10, 1)
        record.begin_block("b.arc", 1, 3, "srep+lzma", 10, 10, 1, [], archive_index=2,
                           archives=3)
        s = record.snapshot()
        self.assertEqual((s.archive_index, s.archives), (2, 3))
        self.assertEqual(activity.block_lines(s)[0],
                         "native unpack: data block 2 of 3 in b.arc (srep+lzma), "
                         "archive 2 of 3")
        self.assertTrue(activity.one_line(s).endswith("; archive 2 of 3"))
        record.begin_block("c.arc", 0, 1, "lzma", 10, 10, 1, [], archive_index=1, archives=1)
        self.assertEqual(activity.block_lines(record.snapshot())[0],  # one archive: as before
                         "native unpack: data block 1 of 1 in c.arc (lzma)")


if __name__ == "__main__":
    unittest.main()
