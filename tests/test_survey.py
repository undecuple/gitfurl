"""Survey a folder (gitfurl.survey and `gitfurl cli survey`). Synthetic installers and archives
only (tests/farc_writer.py, tests/inno_writer.py) in a temporary folder; disc images are fake
files, and attaching them is faked (no udisksctl). Without --images, a test checks that no
process starts at all."""

import contextlib
import io
import json
import os
import stat
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

try:
    import inno_writer as iw
    from farc_writer import F, make_archive
except ImportError:  # python -m unittest tests.test_survey
    from tests import inno_writer as iw
    from tests.farc_writer import F, make_archive

from gitfurl import cli, farc, jsonout, media, survey

INNO = b"MZ" + b"\0" * 200 + b"Inno Setup Setup Data (5.5.0) (u)" + b"\0" * 40
INNER_NAME = "ArchiveOwnTextMarker"  # a name inside an archive: must never be shown
SYNTHETIC = "zzqmethod"  # a method name gitfurl does not know


@contextlib.contextmanager
def no_process():
    boom = AssertionError("no process may start")
    with mock.patch("subprocess.Popen", side_effect=boom), \
            mock.patch("subprocess.run", side_effect=boom), \
            mock.patch("subprocess.check_output", side_effect=boom), \
            mock.patch("os.system", side_effect=boom), \
            mock.patch("os.posix_spawn", side_effect=boom), \
            mock.patch("os.fork", side_effect=boom):
        yield


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Folder(unittest.TestCase):
    """root/
         alpha game/setup.exe + alpha-01.bin   native (lzma), depth 1
         beta/setup.exe + beta-01.bin          Setup: a synthetic method, and lolz
         tool.exe                              a Windows program, not an installer
         locked.exe                            unreadable (mode 000)
         disc.iso                              a disc image: skipped without --images
         one/two/setup.exe                     depth 2: no archives, Setup
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "installers"
        self.root.mkdir()
        env = {"XDG_DATA_HOME": str(Path(tmp.name) / "data"),
               "XDG_STATE_HOME": str(Path(tmp.name) / "state"), "HOME": tmp.name}
        patcher = mock.patch.dict("os.environ", env)
        patcher.start()
        self.addCleanup(patcher.stop)
        a = self.root / "alpha game"
        a.mkdir()
        (a / "setup.exe").write_bytes(INNO)
        (a / "alpha-01.bin").write_bytes(make_archive(
            [("lzma:1mb", [F(f"{INNER_NAME}.txt", b"hello" * 100)])]))
        b = self.root / "beta"
        b.mkdir()
        (b / "setup.exe").write_bytes(INNO)
        (b / "beta-01.bin").write_bytes(make_archive(
            [(f"{SYNTHETIC}:9", [F(f"{INNER_NAME}.dat", b"x" * 50)]),
             ("lolz", [F("y.dat", b"y" * 10)])]))
        (self.root / "tool.exe").write_bytes(b"MZ" + b"\0" * 300)
        self.locked = self.root / "locked.exe"
        self.locked.write_bytes(INNO)
        self.locked.chmod(0)
        self.addCleanup(self.locked.chmod, stat.S_IRUSR | stat.S_IWUSR)
        (self.root / "disc.iso").write_bytes(b"\0" * 4096)
        deep = self.root / "one" / "two"
        deep.mkdir(parents=True)
        (deep / "setup.exe").write_bytes(INNO)

    def rows(self, res):
        return {r.path: r for r in res.rows}


class FindTests(Folder):
    def test_depth_levels(self):
        names = lambda d: [survey.Found.shown(f, p) for f in [survey.find(self.root, d)]  # noqa: E731
                           for p in f.installers]
        self.assertEqual(names(0), ["locked.exe", "tool.exe"])
        self.assertEqual(names(1), ["alpha game/setup.exe", "beta/setup.exe", "locked.exe",
                                    "tool.exe"])
        self.assertIn("one/two/setup.exe", names(2))
        self.assertEqual(survey.find(self.root).images, [self.root / "disc.iso"])

    def test_depth_is_limited_and_links_are_not_followed(self):
        with self.assertRaises(survey.SurveyError):
            survey.find(self.root, 4)
        (self.root / "link").symlink_to(self.root / "alpha game")
        (self.root / "link.exe").symlink_to(self.root / "tool.exe")
        found = survey.find(self.root, 3)
        self.assertFalse(any("link" in found.shown(p) for p in found.installers))

    def test_a_folder_that_cannot_be_read(self):
        with self.assertRaises(survey.SurveyError):
            survey.find(self.root / "missing")
        with self.assertRaises(survey.SurveyError):
            survey.find(self.root / "tool.exe")


class RunTests(Folder):
    def test_rows_and_totals(self):
        with no_process():
            res = survey.run(self.root)
        rows = self.rows(res)
        self.assertEqual(list(rows), ["alpha game/setup.exe", "beta/setup.exe", "locked.exe",
                                      "tool.exe", "disc.iso"])
        alpha = rows["alpha game/setup.exe"]
        self.assertEqual((alpha.result, alpha.kind, alpha.archives, alpha.write_bytes),
                         (survey.NATIVE, survey.INNO, 1, 500))
        self.assertGreater(alpha.memory, 0)
        self.assertEqual(alpha.why, survey.WHY_NATIVE)
        self.assertIs(alpha.md5_list, False)
        beta = rows["beta/setup.exe"]
        self.assertEqual((beta.result, beta.kind, beta.archives), (survey.SETUP, survey.INNO, 1))
        self.assertEqual(beta.why, survey.WHY_METHODS)
        self.assertEqual(beta.blocking, (survey.Blocking("lolz", survey.STATUS_SETUP),
                                         survey.Blocking(farc.KIND_UNKNOWN)))
        self.assertIn("lolz (needs Setup)", beta.detail())
        tool = rows["tool.exe"]
        self.assertEqual((tool.result, tool.kind), (survey.NOT_RECOGNISED, survey.UNKNOWN))
        if os.geteuid() != 0:  # root reads a mode 000 file
            locked = rows["locked.exe"]
            self.assertEqual(locked.result, survey.ERROR)
            self.assertEqual(locked.why, "could not read: permission denied")
        disc = rows["disc.iso"]
        self.assertEqual((disc.result, disc.kind, disc.why),
                         (survey.SKIPPED, survey.IMAGE, survey.WHY_IMAGE_SKIPPED))
        c = res.counts()
        self.assertEqual({k: c[k] for k in ("installers", "native", "setup", "not_recognised",
                                             "could_not_read", "images_skipped")},
                         {"installers": 4, "native": 1, "setup": 1, "not_recognised": 1,
                          "could_not_read": 1, "images_skipped": 1})
        self.assertEqual(c["blocking"], [
            {"name": farc.KIND_UNKNOWN, "status": "", "count": 1},
            {"name": "lolz", "status": survey.STATUS_SETUP, "count": 1}])
        totals = survey.totals_lines(res)
        self.assertEqual(totals[0], "4 installers: 1 native, 1 Setup, 1 not recognised, "
                                    "1 could not be read.")
        self.assertIn("1 disc image skipped", totals[1])

    def test_depth_two_and_the_counts_of_blocking_methods(self):
        other = self.root / "gamma"
        other.mkdir()
        (other / "setup.exe").write_bytes(INNO)
        (other / "gamma-01.bin").write_bytes(make_archive([("lolz", [F("z.dat", b"z" * 9)])]))
        res = survey.run(self.root, depth=2)
        rows = self.rows(res)
        deep = rows["one/two/setup.exe"]
        self.assertEqual((deep.result, deep.why, deep.archives),
                         (survey.SETUP, survey.WHY_NO_ARCHIVES, 0))
        self.assertEqual(res.counts()["blocking"][0],
                         {"name": "lolz", "status": survey.STATUS_SETUP, "count": 2})
        self.assertIn("Most common blocking methods: lolz (needs Setup) 2, a method gitfurl "
                      "does not recognise 1.", survey.totals_lines(res))

    def test_the_archives_own_text_is_never_shown(self):
        res = survey.run(self.root, depth=2)
        shown = survey.text(res) + json.dumps(survey.data(res))
        self.assertNotIn(INNER_NAME, shown)
        self.assertNotIn(SYNTHETIC, shown)

    def test_the_setups_own_md5_list(self):
        data, _ = iw.build(iw.Spec(files=[iw.WFile("{app}\\game.md5", b"0" * 32 + b" *a.txt\r\n"),
                                          iw.WFile("{app}\\a.txt", b"a")]))
        (self.root / "md5").mkdir()
        (self.root / "md5" / "setup.exe").write_bytes(data)
        row = self.rows(survey.run(self.root))["md5/setup.exe"]
        self.assertEqual(row.kind, survey.INNO)
        self.assertIs(row.md5_list, True)
        self.assertIn("the setup has its own MD5 list", row.detail())

    def test_the_time_limit_makes_a_row_and_the_survey_goes_on(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def planner(path, shown):
            if shown == "beta/setup.exe":
                release.wait(10)
            return survey.plan_one(path, shown)

        res = survey.run(self.root, planner=planner, time_limit=0.3)
        rows = self.rows(res)
        self.assertEqual(rows["beta/setup.exe"].result, survey.ERROR)
        self.assertEqual(rows["beta/setup.exe"].why,
                         "could not read: the plan took longer than 0.3 s")
        self.assertEqual(rows["alpha game/setup.exe"].result, survey.NATIVE)
        self.assertEqual(rows["tool.exe"].result, survey.NOT_RECOGNISED)
        self.assertFalse(res.stopped)

    def test_an_error_makes_a_row(self):
        def planner(path, shown):
            if shown == "tool.exe":
                raise ValueError(f"text from the archive: {INNER_NAME}")
            return survey.Row(shown, path, survey.SETUP, survey.INNO, "x")

        res = survey.run(self.root, planner=planner)
        row = self.rows(res)["tool.exe"]
        self.assertEqual(row.why, "could not read: the plan could not be made")
        self.assertNotIn(INNER_NAME, survey.text(res))
        self.assertEqual(len(res.rows), 5)

    def test_stop_ends_the_survey_between_and_during_installers(self):
        cancel = threading.Event()
        res = survey.run(self.root, cancel=cancel, on_row=lambda r: cancel.set())
        self.assertTrue(res.stopped)
        self.assertEqual(len(res.rows), 1)
        self.assertIn("Stopped after 1 of 4.", survey.totals_lines(res))
        cancel = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        def slow(path, shown):
            cancel.set()
            release.wait(10)

        res = survey.run(self.root, cancel=cancel, planner=slow)
        self.assertTrue(res.stopped)
        self.assertEqual(res.rows, [])

    def test_progress(self):
        seen = []
        survey.run(self.root, on_progress=lambda d, t: seen.append((d, t)))
        self.assertEqual(seen, [(0, 4), (1, 4), (2, 4), (3, 4), (4, 4)])

    def test_save_text_is_new_and_private(self):
        res = survey.run(self.root)
        path = self.root.parent / "survey.txt"
        self.assertIsNone(survey.save_text(path, res))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertIn("alpha game/setup.exe", path.read_text())
        self.assertIn("already exists", survey.save_text(path, res))
        link = self.root.parent / "link.txt"
        link.symlink_to(self.root.parent / "elsewhere.txt")
        self.assertIsNotNone(survey.save_text(link, res))
        self.assertFalse((self.root.parent / "elsewhere.txt").exists())


class FakeDisc:
    """media.AttachedDisc's stand-in: records attach and detach; the Setup is `setup`."""

    def __init__(self, log, setup, fail_detach=False):
        self.log, self.setup_path, self.fail_detach = log, setup, fail_detach

    def __call__(self, image):
        self.image = image
        return self

    def __enter__(self):
        self.log.append(("attach", self.image.name))
        self.setup = self.setup_path
        return self

    def __exit__(self, *exc):
        self.log.append(("detach", self.image.name))
        if self.fail_detach:
            raise media.DiscError("/dev/loop9 is still attached")


class ImageTests(Folder):
    def setUp(self):
        super().setUp()
        self.log = []
        self.mount = self.root.parent / "mount"
        self.mount.mkdir()
        (self.mount / "setup.exe").write_bytes(INNO)
        self.probe = lambda p: Path(p)

    def survey(self, attach, planner=survey.plan_one, **kw):
        return survey.run(self.root, depth=0, images=True, probe=self.probe, attach=attach,
                          planner=planner, **kw)

    def test_attached_planned_and_detached(self):
        res = self.survey(FakeDisc(self.log, self.mount / "setup.exe"))
        self.assertEqual(self.log, [("attach", "disc.iso"), ("detach", "disc.iso")])
        row = self.rows(res)["disc.iso"]
        self.assertEqual((row.result, row.kind, row.on_disc), (survey.SETUP, survey.INNO, True))
        self.assertEqual(row.source, self.root / "disc.iso")
        self.assertTrue(row.why.startswith("on the disc: "))

    def test_detached_on_an_error(self):
        def boom(path, shown):
            raise OSError(5, "Input/output error")

        res = self.survey(FakeDisc(self.log, self.mount / "setup.exe"), planner=boom)
        self.assertEqual(self.log, [("attach", "disc.iso"), ("detach", "disc.iso")])
        self.assertEqual(self.rows(res)["disc.iso"].why, "could not read: input/output error")

    def blocking(self, release, cancel=None):
        """A planner that blocks on `release` (setting `cancel` first, for Stop) and logs when
        it ends, so the log shows whether the detach came after it."""
        def planner(path, shown):
            if shown == "disc.iso":  # the .exe files at the top plan at once
                if cancel is not None:
                    cancel.set()
                release.wait(30)
                self.log.append(("planning ended", shown))
            return survey.Row(shown, path, survey.NOT_RECOGNISED)
        return planner

    def test_time_out_waits_for_the_planning_then_detaches(self):
        release = threading.Event()
        self.addCleanup(release.set)
        timer = threading.Timer(0.6, release.set)  # ends 0.4 s after the time limit
        timer.start()
        self.addCleanup(timer.cancel)
        res = self.survey(FakeDisc(self.log, self.mount / "setup.exe"),
                          planner=self.blocking(release), time_limit=0.2)
        self.assertEqual(self.log, [("attach", "disc.iso"), ("planning ended", "disc.iso"),
                                    ("detach", "disc.iso")])
        row = self.rows(res)["disc.iso"]
        self.assertEqual((row.result, row.why), (survey.ERROR, survey.WHY_TIME.format(s=0.2)))
        self.assertEqual(res.pending, [])

    def test_stop_waits_for_the_planning_then_detaches(self):
        release = threading.Event()
        self.addCleanup(release.set)
        cancel = threading.Event()
        timer = threading.Timer(0.4, release.set)
        timer.start()
        self.addCleanup(timer.cancel)
        res = self.survey(FakeDisc(self.log, self.mount / "setup.exe"),
                          planner=self.blocking(release, cancel), cancel=cancel)
        self.assertTrue(res.stopped)
        self.assertNotIn("disc.iso", self.rows(res))
        self.assertEqual(self.log, [("attach", "disc.iso"), ("planning ended", "disc.iso"),
                                    ("detach", "disc.iso")])

    def test_a_planning_that_does_not_end_keeps_the_disc_until_it_does(self):
        release = threading.Event()
        self.addCleanup(release.set)
        with mock.patch.object(survey, "GRACE_S", 0.2):
            res = self.survey(FakeDisc(self.log, self.mount / "setup.exe"),
                              planner=self.blocking(release), time_limit=0.2)
            self.assertEqual(self.log, [("attach", "disc.iso")])  # no detach under it
            row = self.rows(res)["disc.iso"]
            self.assertEqual(row.result, survey.ERROR)
            self.assertEqual(row.why, survey.WHY_TIME.format(s=0.2))
            self.assertIn(survey.still_attached("disc.iso"), res.report_notes())
            self.assertIn("is still attached: its planning did not end within 0.2 s",
                          survey.text(res))
            self.assertEqual(len(res.pending), 1)
            self.assertFalse(res.wait_pending(0.3))
            self.assertEqual(self.log, [("attach", "disc.iso")])
            self.assertEqual(survey.late_detaches(), res.pending)
            release.set()
            self.assertTrue(res.wait_pending(10))
        self.assertEqual(self.log, [("attach", "disc.iso"), ("planning ended", "disc.iso"),
                                    ("detach", "disc.iso")])
        self.assertEqual(res.pending[0].line(),
                         "disc.iso: its planning ended and the disc image was detached")
        self.assertEqual(survey.late_detaches(), [])

    def test_the_command_line_says_so_and_waits(self):
        release = threading.Event()
        self.addCleanup(release.set)
        with mock.patch.object(survey, "GRACE_S", 0.1):
            res = self.survey(FakeDisc(self.log, self.mount / "setup.exe"),
                              planner=self.blocking(release), time_limit=0.1)
        threading.Timer(0.3, release.set).start()
        err = io.StringIO()
        with redirect_stderr(err):
            cli._survey_wait_late(res.pending)
        text = err.getvalue()
        self.assertIn("disc.iso is still attached", text)
        self.assertIn("Waiting for that planning to end", text)
        self.assertTrue(text.rstrip().endswith("its planning ended and the disc image was "
                                               "detached"))
        self.assertEqual(self.log[-1], ("detach", "disc.iso"))

    def test_next_image_waits_and_summary_does_not_claim_pending_detach(self):
        (self.root / "later.iso").write_bytes(b"synthetic")
        release = threading.Event()
        later_attached = threading.Event()
        first_detached = threading.Event()
        setup, log = self.mount / "setup.exe", self.log

        class Disc:
            def __init__(self, path):
                self.name = path.name
                self.setup = setup

            def __enter__(self):
                log.append(("attach", self.name))
                if self.name == "later.iso":
                    later_attached.set()
                return self

            def __exit__(self, *exc):
                log.append(("detach", self.name))
                if self.name == "disc.iso":
                    first_detached.set()

        def plan(path, shown):
            if shown == "disc.iso":
                release.wait(5)
            return survey.Row(shown, path, survey.NOT_RECOGNISED)

        with mock.patch.object(survey, "GRACE_S", 0.01):
            results = []
            worker = threading.Thread(target=lambda: results.append(survey.run(
                self.root, images=True, time_limit=0.02, planner=plan, probe=Path, attach=Disc)))
            worker.start()
            try:
                self.assertFalse(later_attached.wait(0.5), "the first image is still attached")
                self.assertFalse(first_detached.is_set())
            finally:
                release.set()
                worker.join(5)
                for result in results:
                    result.wait_pending(5)
        self.assertEqual(log, [("attach", "disc.iso"), ("detach", "disc.iso"),
                               ("attach", "later.iso"), ("detach", "later.iso")])

    def test_detached_after_ctrl_c(self):
        def quick(path, shown):
            if shown == "disc.iso":
                self.log.append(("planning ended", shown))
            return survey.Row(shown, path, survey.NOT_RECOGNISED)

        def ctrl_c(finished, *_a):
            finished.wait(5)
            if ("planning ended", "disc.iso") in self.log:  # only the disc's planning
                raise KeyboardInterrupt
            return "done"

        with mock.patch.object(survey, "_wait", side_effect=ctrl_c):
            with self.assertRaises(KeyboardInterrupt):
                self.survey(FakeDisc(self.log, self.mount / "setup.exe"), planner=quick)
        self.assertEqual(self.log, [("attach", "disc.iso"), ("planning ended", "disc.iso"),
                                    ("detach", "disc.iso")])

    def test_a_detach_that_fails_is_named(self):
        res = self.survey(FakeDisc(self.log, self.mount / "setup.exe", fail_detach=True))
        row = self.rows(res)["disc.iso"]
        self.assertIn("the disc was not detached cleanly: /dev/loop9 is still attached", row.why)
        self.assertEqual(res.notes, ["disc.iso: /dev/loop9 is still attached"])

    def test_not_a_disc_image_and_root(self):
        self.probe = lambda p: None
        res = self.survey(FakeDisc(self.log, self.mount / "setup.exe"))
        self.assertEqual(self.log, [])
        self.assertIn("not a disc image", self.rows(res)["disc.iso"].why)
        self.probe = lambda p: Path(p)
        with mock.patch("gitfurl.safety.running_as_root", return_value=True):
            res = self.survey(FakeDisc(self.log, self.mount / "setup.exe"))
        self.assertEqual(self.log, [])
        self.assertEqual(self.rows(res)["disc.iso"].why, survey.WHY_ROOT)

    def test_the_plan_says_a_program_runs(self):
        lead, lines = survey.images_plan(survey.find(self.root))
        self.assertIn("Attaching runs udisksctl", lead)
        self.assertIn("disc image: disc.iso", lines)


class CliTests(Folder):
    def test_ctrl_c_at_image_approval_returns_130(self):
        with mock.patch("sys.stdin.isatty", return_value=True), \
                mock.patch("builtins.input", side_effect=KeyboardInterrupt), no_process():
            try:
                code, _out, err = run_cli("survey", str(self.root), "--images")
            except KeyboardInterrupt:
                self.fail("Ctrl-C escaped the command")
        self.assertEqual(code, 130)
        self.assertIn("Stopped (Ctrl-C)", err)
        self.assertNotIn("Traceback", err)

    def test_failed_detach_returns_one_in_text_and_json(self):
        (self.root / "later.iso").write_bytes(b"synthetic")
        for options in ((), ("--json",)):
            log = []
            with self.subTest(options=options), \
                    mock.patch.object(media, "AttachedDisc",
                                      FakeDisc(log, self.root / "tool.exe", fail_detach=True)), \
                    mock.patch.object(media, "probe", Path), no_process():
                code, out, err = run_cli("survey", str(self.root), "--images", "--yes", *options)
                self.assertEqual(code, 1, err)
                self.assertIn("the disc was not detached cleanly", out)
                self.assertEqual(log, [("attach", "disc.iso"), ("detach", "disc.iso")])
                if options:
                    result = json.loads(out)
                    self.assertTrue(result["images"])
                    self.assertFalse(result["complete"])

    def test_late_detach_failure_stops_further_attachments(self):
        (self.root / "later.iso").write_bytes(b"synthetic")
        release = threading.Event()
        self.addCleanup(release.set)
        log = []
        run = survey.run

        def plan(path, shown):
            if shown == "disc.iso":
                release.wait(5)
            return survey.Row(shown, path, survey.NOT_RECOGNISED)

        def run_with_slow_image(*args, on_wait, **kwargs):
            def report_wait(note):
                on_wait(note)
                release.set()

            return run(*args, planner=plan, time_limit=0.02, on_wait=report_wait, **kwargs)

        with mock.patch.object(survey, "run", run_with_slow_image), \
                mock.patch.object(survey, "GRACE_S", 0.01), \
                mock.patch.object(media, "AttachedDisc",
                                  FakeDisc(log, self.root / "tool.exe", fail_detach=True)), \
                mock.patch.object(media, "probe", Path), no_process():
            code, out, err = run_cli("survey", str(self.root), "--images", "--yes", "--json")
        self.assertEqual(code, 1, err)
        self.assertEqual(log, [("attach", "disc.iso"), ("detach", "disc.iso")])
        report = json.loads(out)
        self.assertTrue(report["images"])
        self.assertFalse(report["complete"])
        self.assertTrue(any("the disc was not detached cleanly" in n for n in report["notes"]))

    def test_undecodable_names_in_saved_text_and_cli_output(self):
        name = os.fsdecode(b"bad\xff.exe")
        (self.root / name).write_bytes(b"MZ")
        target = self.root.parent / "report.txt"
        with no_process():
            for options in ((), ("--json",)):
                with self.subTest(options=options):
                    raw = io.BytesIO()
                    with io.TextIOWrapper(raw, encoding="utf-8", errors="surrogateescape",
                                          write_through=True) as stdout, redirect_stdout(stdout):
                        self.assertEqual(cli.main(["survey", str(self.root), *options]), 0)
                        output = raw.getvalue().decode("utf-8")
                    if options:
                        paths = [row["path"] for row in json.loads(output)["rows"]]
                        self.assertTrue(any(path.startswith("bad\\") for path in paths))
                    else:
                        self.assertIn("bad\\", output)
            with self.subTest(output="saved text"):
                self.assertIsNone(survey.save_text(target, survey.run(self.root)))
                self.assertIn("bad\\", target.read_text(encoding="utf-8"))

    def test_setup_byte_estimate_labels_incomplete_indexes(self):
        root = self.root.parent / "partial"
        root.mkdir()
        (root / "sample.exe").write_bytes(INNO)
        (root / "sample-01.bin").write_bytes(make_archive([("storing", [F("x", b"abc")])]))
        (root / "sample-02.bin").write_bytes(farc.SIGNATURE)
        with no_process():
            result = survey.run(root)
        row, = survey.data(result)["rows"]
        self.assertEqual(row["write_bytes"], 3)
        self.assertTrue(row["write_bytes_partial"])
        self.assertIn("at least 3 bytes", survey.text(result))

    def test_images_reports_actual_attachment(self):
        with mock.patch.object(media, "probe", return_value=None), no_process():
            result = survey.run(self.root, images=True)
        self.assertFalse(survey.data(result)["images"])
        self.assertIn("No disc images were attached", survey.text(result))
        self.assertNotIn("detached", " ".join(survey.summary_lines(result)))

    def test_capped_listing_is_incomplete(self):
        for limit in ("MAX_FOUND", "MAX_ENTRIES"):
            with self.subTest(limit=limit), mock.patch.object(survey, limit, 1), no_process():
                code, out, err = run_cli("survey", str(self.root), "--json")
                self.assertEqual(code, 0, err)
                report = json.loads(out)
                self.assertFalse(report["complete"])
                self.assertFalse(report["stopped"])
                self.assertTrue(any("only the first" in note for note in report["notes"]))

    def test_docs_match_the_followed_folder_link(self):
        link = self.root.parent / "linked"
        link.symlink_to(self.root, target_is_directory=True)
        (self.root / "inside.exe").symlink_to(self.root / "tool.exe")
        found = survey.find(link)
        self.assertIn(link / "tool.exe", found.installers)
        self.assertNotIn(link / "inside.exe", found.installers)
        for name in ("cli.md", "user-guide.md"):
            docs = Path(__file__).resolve().parents[1] / "docs" / name
            self.assertTrue("may itself be a symbolic link" in docs.read_text(encoding="utf-8"),
                            f"{name} should describe the selected folder link")

    def test_architecture_documents_cleaned_disc_error_reasons(self):
        with mock.patch.object(media, "probe", Path), \
                mock.patch.object(media, "AttachedDisc",
                                  side_effect=media.DiscError("could not mount\x1b marker")), \
                no_process():
            result = survey.run(self.root, images=True)
        row = self.rows(result)["disc.iso"]
        self.assertIn("could not mount? marker", row.why)
        self.assertNotIn("\x1b", row.why)
        docs = Path(__file__).resolve().parents[1] / "docs" / "architecture.md"
        self.assertTrue("disc image errors can include cleaned helper messages" in
                        docs.read_text(encoding="utf-8"))

    def test_text_table_and_exit_0_with_a_row_that_could_not_be_read(self):
        with no_process():
            code, out, err = run_cli("survey", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertIn(survey.HEADER, out)
        self.assertIn("alpha game/setup.exe", out)
        self.assertIn("4 installers: 1 native, 1 Setup, 1 not recognised", out)
        self.assertIn(survey.DRY_RUN, out)

    def test_json_shape(self):
        with no_process():
            code, out, err = run_cli("survey", str(self.root), "--depth", "2", "--json")
        self.assertEqual(code, 0, err)
        got = json.loads(out)
        self.assertEqual(tuple(got), jsonout.SURVEY_KEYS)
        self.assertEqual(got["schema"], "gitfurl.survey/1")
        self.assertEqual((got["depth"], got["images"], got["complete"], got["stopped"]),
                         (2, False, True, False))
        for row in got["rows"]:
            self.assertEqual(tuple(row), jsonout.SURVEY_ROW_KEYS)
        alpha = next(r for r in got["rows"] if r["path"] == "alpha game/setup.exe")
        self.assertEqual((alpha["result"], alpha["route"], alpha["kind"], alpha["write_bytes"],
                          alpha["archives"], alpha["blocking"]),
                         ("native", "native", "inno", 500, 1, []))
        beta = next(r for r in got["rows"] if r["path"] == "beta/setup.exe")
        self.assertEqual(beta["blocking"][0], {"name": "lolz", "status": "needs-setup"})
        self.assertEqual(tuple(got["totals"]), ("installers", "native", "setup",
                                                "not_recognised", "could_not_read",
                                                "images_skipped", "blocking"))
        self.assertEqual(got["totals"]["installers"], 5)

    def test_errors(self):
        code, _out, err = run_cli("survey", str(self.root / "missing"))
        self.assertEqual(code, 1)
        self.assertIn("could not be read", err)
        with self.assertRaises(SystemExit):
            with redirect_stderr(io.StringIO()):
                cli.main(["survey", str(self.root), "--depth", "4"])

    def test_images_need_approval(self):
        attach = mock.Mock(side_effect=AssertionError("not approved"))
        with mock.patch.object(media, "AttachedDisc", attach), no_process(), \
                mock.patch("sys.stdin.isatty", return_value=False):
            code, out, _err = run_cli("survey", str(self.root), "--images")
            self.assertEqual(code, 2)
            self.assertIn("Attaching runs udisksctl", out)
            code, out, err = run_cli("survey", str(self.root), "--images", "--json")
            self.assertEqual(code, 1)
            self.assertEqual(out, "")
            self.assertIn("needs --yes", err)
        attach.assert_not_called()

    def test_images_with_yes(self):
        log = []
        mount = self.root.parent / "mount"
        mount.mkdir()
        (mount / "setup.exe").write_bytes(INNO)
        with mock.patch.object(media, "AttachedDisc", FakeDisc(log, mount / "setup.exe")), \
                mock.patch.object(media, "probe", lambda p: Path(p)):
            code, out, err = run_cli("survey", str(self.root), "--images", "--yes", "--json")
        self.assertEqual(code, 0, err)
        got = json.loads(out)
        self.assertTrue(got["images"])
        row = next(r for r in got["rows"] if r["path"] == "disc.iso")
        self.assertTrue(row["on_disc"])
        self.assertEqual(log, [("attach", "disc.iso"), ("detach", "disc.iso")])
        self.assertIn("Attaching runs udisksctl", err)  # the plan, on stderr with --json


if __name__ == "__main__":
    unittest.main()
