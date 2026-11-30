"""gitfurl.runhistory: past runs read back from synthetic timeline files (no toolkit)."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from history_fixtures import make_runs, row, write
except ImportError:  # python -m unittest tests.test_runhistory
    from tests.history_fixtures import make_runs, row, write

from gitfurl import runhistory


class RunHistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.logs = self.base / "state" / "gitfurl" / "logs"
        self.prefixes = self.base / "data" / "gitfurl" / "prefixes"
        patcher = mock.patch.dict("os.environ", {"XDG_DATA_HOME": str(self.base / "data"),
                                                 "XDG_STATE_HOME": str(self.base / "state")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.files = make_runs(self.logs, self.prefixes)

    def test_newest_first_with_state_route_and_outcome(self):
        runs = runhistory.past_runs()
        self.assertEqual([r.prefix for r in runs], ["bad-game", "wine-game", "built-game"])
        failed, stopped, built = runs
        self.assertEqual((built.state, built.stage, built.route), ("built", 3, "native"))
        self.assertEqual((stopped.state, stopped.stage, stopped.route), ("stopped", 2, "wine"))
        self.assertEqual((failed.state, failed.stage, failed.route), ("failed", 2, "native"))
        self.assertEqual(built.outcome, "The game files are unpacked: 5 files, all checksums OK.")
        self.assertEqual(stopped.outcome, "You stopped Setup before it finished.")
        self.assertEqual(built.route_words, "Native unpack")
        self.assertEqual(stopped.route_words, "Setup under Wine")
        self.assertEqual(built.date_words, "28 Nov 2026, 10:15")

    def test_log_folder_and_plain_rows(self):
        built = runhistory.read_run(self.files["built"])
        self.assertEqual(built.log, self.files["built"].with_name(
            "built-game-20261128-101500.log"))
        self.assertEqual(built.log_path(), built.log)
        self.assertTrue(str(built.folder).endswith("drive_c/Games/built-game"))
        stopped = runhistory.read_run(self.files["stopped"])
        self.assertIsNone(stopped.log)
        self.assertEqual(stopped.log_path(), self.files["stopped"])
        self.assertEqual(stopped.folder, self.prefixes / "wine-game")
        rows = built.plain_rows()
        self.assertEqual(rows[0], "10:15  Detected Inno Setup (likely)")
        self.assertNotIn("—", "\n".join(rows))  # the why stays in the full log

    def test_proton_unfinished_and_other_end_rows(self):
        write(self.logs / "proton-game-20261130-120000.timeline.txt", "\n".join([
            row("12:00:00", "Route: wine (Setup runs under Wine/Proton; you chose it)"),
            row("12:00:01", "Started Setup (setup.exe) under Proton (umu-run), with its own "
                "windows")]))
        run = runhistory.read_run(self.logs / "proton-game-20261130-120000.timeline.txt")
        self.assertEqual((run.route, run.state, run.stage), ("proton", "unfinished", 2))
        self.assertEqual(run.state_words, "No end recorded")
        self.assertEqual(runhistory.state_of("Setup did not start."), "failed")
        self.assertEqual(runhistory.state_of("Stopped. Files already written are kept"),
                         "stopped")
        self.assertEqual(runhistory.state_of("Unpacked (Setup was not run)."), "built")
        self.assertEqual(runhistory.state_of("Prefix folder deleted"), "ended")

    def test_links_and_other_files_are_left_out(self):
        os.symlink(self.files["built"], self.logs / "link-game-20261130-130000.timeline.txt")
        write(self.logs / "notes.txt", "not a timeline")
        self.assertEqual(len(runhistory.past_runs()), 3)

    def test_at_most_the_newest_runs(self):
        self.assertEqual([r.prefix for r in runhistory.past_runs(most=2)],
                         ["bad-game", "wine-game"])

    def test_reading_changes_nothing(self):
        before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in self.logs.iterdir()}
        runhistory.past_runs()
        after = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in self.logs.iterdir()}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
