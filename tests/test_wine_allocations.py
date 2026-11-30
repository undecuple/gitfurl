"""Wine allocation diagnostics from synthetic output; no Wine is started."""

import subprocess
import unittest
from pathlib import Path
from unittest import mock

try:
    from test_gitfurl import RunEventHelpers
except ImportError:
    from tests.test_gitfurl import RunEventHelpers

from gitfurl.runner import (_allocation_note, _allocation_texts, _start_failure,
                            _wine_allocation_failures, describe_result)
from gitfurl.timeline import Timeline

ERROR = "015c:err:virtual:allocate_virtual_memory out of memory for allocation, base (nil) size 1234"


class AllocationTests(RunEventHelpers, unittest.TestCase):
    def test_failed_setup_keeps_raw_messages_and_reports_advisory(self):
        def run(argv, **kw):
            kw["stdout"].write(f"{ERROR}\n{ERROR}\nother output\n")
            return subprocess.CompletedProcess(argv, 5)

        timeline = Timeline()
        result = self.run_it(run, detailed_log=True, timeline=timeline)
        self.assertEqual(result.status, 5)
        self.assertEqual(result.wine_allocation_failures, 2)
        self.assertIsNone(result.memory)
        log = result.log_path.read_text()
        self.assertEqual(log.count(ERROR), 2)
        self.assertIn("Wine reported 2 virtual memory allocation failure(s)", log)
        self.assertIn("does not establish a kernel OOM kill", describe_result(result))
        events, _ = self.events(result)
        self.assertEqual([e["count"] for e in events
                          if e["event"] == "wine_allocation_failures"], [2])
        self.assertIn("Wine reported 2 virtual memory allocation failure(s)",
                      result.log_path.with_suffix(".timeline.txt").read_text())

    def test_success_without_matching_output(self):
        def run(argv, **kw):
            kw["stdout"].write(f"not Wine: {ERROR}\n015c:err:other:out of memory\n")
            return subprocess.CompletedProcess(argv, 0)

        result = self.run_it(run, detailed_log=True)
        self.assertEqual(result.wine_allocation_failures, 0)
        self.assertNotIn("Wine reported", describe_result(result))
        events, _ = self.events(result)
        self.assertNotIn("wine_allocation_failures", [e["event"] for e in events])

    def test_tail_bound_header_exclusion_and_partial_line(self):
        path = Path(self.tmp.name) / "log"
        with path.open("w") as log:
            log.write(ERROR + "\n")
            log.flush()
            start = log.tell()
            self.assertEqual(_wine_allocation_failures(log, path, start), 0)
            log.write(ERROR + "\n" + "x" * 300 + "\n" + ERROR + "\n")
            with mock.patch("gitfurl.runner._ALLOCATION_TAIL", 150):
                self.assertEqual(_wine_allocation_failures(log, path, start), 1)

    def test_replaced_log_is_not_read(self):
        path = Path(self.tmp.name) / "log"
        with path.open("w") as log:
            path.rename(path.with_suffix(".old"))
            path.write_text(ERROR + "\n")
            self.assertEqual(_wine_allocation_failures(log, path, 0), 0)
            path.unlink()
            path.symlink_to(path.with_suffix(".old"))
            self.assertEqual(_wine_allocation_failures(log, path, 0), 0)

    def test_start_failure_reads_only_the_run_log_itself(self):
        line = "Failed to start transient scope unit: Access denied"
        path = Path(self.tmp.name) / "log"
        with path.open("w") as log:
            log.write("command: x\n---\n")
            log.flush()
            start = log.tell()
            log.write(line + "\n")
            self.assertEqual(_start_failure(log, path, start), line)
            path.rename(path.with_suffix(".old"))
            path.write_text(line + "\n")
            self.assertIsNone(_start_failure(log, path, start))
            path.unlink()
            path.symlink_to(path.with_suffix(".old"))
            self.assertIsNone(_start_failure(log, path, start))

    def test_allocation_texts_share_one_source(self):
        title, detail, note = _allocation_texts(3)
        self.assertEqual(title, "Wine reported 3 virtual memory allocation failure(s)")
        self.assertEqual(detail,
                         "count in the final 2 MiB of Setup output; not proof of a kernel OOM kill")
        self.assertTrue(note.startswith(title + " in the final 2 MiB of Setup output. "))
        self.assertEqual(_allocation_note(3), note)
