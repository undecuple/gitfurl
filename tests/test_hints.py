"""What probably went wrong (gitfurl.hints): each signature against a synthetic log line and a
near miss that must not match, the table's order and cap, path shortening, the bounded file
reads, the support report's "Likely causes" section and `gitfurl cli install`'s lines.
Synthetic text only; no Wine, no installer."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from gitfurl import cli, hints, report
from gitfurl.memlimit import Budget, MemoryReport
from gitfurl.runner import ExecResult, _allocation_note

STAMP = "2026-12-02 10:00:00.000   "
PREFIX = "/home/someone/.local/share/gitfurl/prefixes/demo"


def run_log(*lines: str) -> str:
    """A run log as runner.execute writes it: a header, "---", the run's output."""
    return "command: wine setup.exe\ncwd: /x\nprefix: /p\n---\n" + "".join(
        f"{ln}\n" for ln in lines)


def box(*text: str, buttons: str = "OK") -> str:
    """Setup's own log with one message box (Inno Setup's wording)."""
    return (f"{STAMP}Message box ({buttons}):\n"
            + "".join(f"                              {t}\n" for t in text)
            + f"{STAMP}User chose OK.\n")


def ids(found):
    return [h.id for h in found]


class SignatureTests(unittest.TestCase):
    """One synthetic match and one near miss for each signature."""

    def check(self, sig_id, run=None, setup=None, miss_run=None, miss_setup=None):
        found = hints.find(run, setup)
        self.assertIn(sig_id, ids(found), (run, setup))
        missed = hints.find(miss_run, miss_setup)
        self.assertNotIn(sig_id, ids(missed), (miss_run, miss_setup))
        return next(h for h in found if h.id == sig_id)

    def test_every_signature_has_a_test_here(self):
        tested = {name[len("test_"):].replace("_", "-") for name in dir(self)
                  if name.startswith("test_") and name != "test_every_signature_has_a_test_here"}
        self.assertLessEqual({s.id for s in hints.SIGNATURES}, tested)

    def test_stopped(self):
        h = self.check("stopped", run=run_log("--- cancelled by user (process exit status -15)"),
                       miss_run=run_log("cancelled by user (process exit status -15)"))
        self.assertEqual(h.source, "gitfurl")
        self.assertIn("Stop", h.text)

    def test_setup_cancelled(self):
        h = self.check("setup-cancelled",
                       run=run_log("--- Inno Setup exit status 5: the installation was "
                                   "cancelled while it ran"),
                       miss_run=run_log("--- Inno Setup exit status 4: a fatal error happened "
                                        "during the installation"))
        self.assertIn("exit status 5", h.text)
        two = hints.find(run_log("--- Inno Setup exit status 2: Setup was cancelled before "
                                 "the installation started"), None)
        self.assertIn("before it started", two[0].text)

    def test_disk_full(self):
        h = self.check("disk-full",
                       setup=box("An error occurred while trying to copy a file:",
                                 "WriteFile failed; code 112.", "Disk full."),
                       miss_setup=box("WriteFile failed; code 1120.", "Something else."))
        self.assertEqual(h.source, "setup_box")
        self.assertEqual(h.line, "WriteFile failed; code 112.")
        self.assertEqual(h.step, hints.SPACE_STEP)
        # code 39 (the other disk-full code) in Setup's log itself
        self.assertEqual(ids(hints.find(None, f"{STAMP}CopyFile failed; code 39.\n")),
                         ["disk-full"])
        self.assertEqual(hints.find(None, f"{STAMP}CopyFile failed; code 5.\n"), [])

    def test_disk_space_warning(self):
        self.check("disk-space-warning",
                   setup=box("Setup requires at least 9000000 KB of free space to install, "
                             "but the selected drive only has 100 KB available.", "",
                             "Do you want to continue anyway?", buttons="Yes/No"),
                   miss_setup=box("Setup requires at least the following free space."))

    def test_unpack_error(self):
        h = self.check("unpack-error",
                       setup=box("An error occurred while unpacking: Helper.dll returned an "
                                 "error code: -12"),
                       miss_setup=box("An error occurred while unpacking: Helper.dll "
                                      "returned an error code: -120"))
        self.assertIn("-12", h.text)
        self.assertEqual(h.step, hints.CHECK_STEP)

    def test_unpack_error_codes_map_only_the_supported_ones(self):
        for code, step in ((-5, hints.MEMORY_STEP), (-6, hints.PARTS_STEP),
                           (-7, hints.CHECK_STEP), (-11, hints.SPACE_STEP),
                           (-12, hints.CHECK_STEP), (-14, hints.CHECK_STEP)):
            found = hints.find(None, box(f"x.dll returned an error code: {code}"))
            self.assertEqual([(h.id, h.step) for h in found], [("unpack-error", step)], code)
            self.assertIn(f"error code {code}", found[0].text)
            # the unpacker DLL is closed: its codes' meanings are an assumption, said as such
            self.assertIn("usually", found[0].text)
        for code in (-1, -2, -3, -4, -8, -9, -10, -13, -15, 1, 0):
            self.assertEqual(hints.find(None, box(f"x.dll returned an error code: {code}")),
                             [], code)
        # Setup's log line (a script's own Log()) counts too; Wine's output does not
        self.assertEqual(ids(hints.find(None, f"{STAMP}x.dll returned an error code: -7\n")),
                         ["unpack-error"])
        self.assertEqual(hints.find(run_log("x.dll returned an error code: -7"), None), [])

    def test_memory_limit(self):
        budget = Budget(16 << 30, 8 << 30, 1 << 30, 6 << 30, 5 << 30)
        hit = MemoryReport("u.scope", budget, oom_kill=2, final_read=True)
        clean = MemoryReport("u.scope", budget, oom_kill=0, final_read=True)
        self.check("memory-limit", run=run_log(*(f"--- {ln}" for ln in hit.lines())),
                   miss_run=run_log(*(f"--- {ln}" for ln in clean.lines())))

    def test_wine_memory(self):
        # the runner's own note (the memory diagnostics), not Wine's lines again
        h = self.check("wine-memory", run=run_log(f"--- {_allocation_note(4)}"),
                       miss_run=run_log("0024:err:virtual:allocate_virtual_memory out of "
                                        "memory for allocation, base (nil) size 10000000"))
        self.assertIn("4 time(s)", h.text)

    def test_missing_dll(self):
        line = ('0024:err:module:import_dll Library D3DX9_43.dll (which is needed by '
                'L"C:\\\\Games\\\\Demo\\\\demo.exe") not found')
        h = self.check("missing-dll", run=run_log(line),
                       miss_run=run_log('0024:err:module:import_dll Loading library x.dll '
                                        '(which is needed by L"C:\\\\a.exe") failed (error '
                                        'c000007b).'))
        self.assertIn("d3dx9_43.dll", h.text)
        self.assertIn("d3dx9_43.dll", h.step)
        self.assertEqual(h.line, '0024:err:module:import_dll Library D3DX9_43.dll (which is '
                                 'needed by L"drive_c/Games/Demo/demo.exe") not found')
        # the short form, and Wine ids left out
        self.assertEqual(ids(hints.find(run_log("err:module:import_dll Library a.dll not "
                                                "found"), None)), ["missing-dll"])
        for miss in ("warn:module:import_dll Library a.dll not found",
                     "fixme:module:import_dll Library a.dll not found",
                     "err:module:import_dll Library a.exe not found",
                     "err:module:import_dll Library a.dll not found, trying again"):
            self.assertEqual(hints.find(run_log(miss), None), [], miss)
        # the header (the command line) is not the run's output
        self.assertEqual(hints.find("err:module:import_dll Library a.dll not found\n---\n",
                                    None), [])


class TableTests(unittest.TestCase):
    def test_at_most_three_in_the_tables_order_one_per_value(self):
        text = run_log("--- cancelled by user (process exit status -15)",
                       "err:module:import_dll Library a.dll not found",
                       "err:module:import_dll Library A.DLL not found",
                       "err:module:import_dll Library b.dll not found",
                       "err:module:import_dll Library c.dll not found")
        found = hints.find(text, None)
        self.assertEqual(ids(found), ["stopped", "missing-dll", "missing-dll"])
        self.assertIn("a.dll", found[1].text)
        self.assertIn("b.dll", found[2].text)
        self.assertEqual(len(hints.find(text, None, limit=10)), 4)

    def test_nothing_matches_ordinary_output(self):
        self.assertEqual(hints.find(run_log("fixme:heap:x", "--- exit status 1"),
                                    f"{STAMP}Log opened.\n{STAMP}Installation process "
                                    "succeeded.\n"), [])
        self.assertEqual(hints.find(None, None), [])
        self.assertEqual(hints.find("", ""), [])

    def test_box_text_ends_at_the_next_entry(self):
        setup = (f"{STAMP}Message box (OK):\n     Hello\n{STAMP}User chose OK.\n"
                 "     WriteFile failed; code 112.\n")
        src = hints.split_sources(None, setup)
        self.assertEqual(src["setup_box"], ["Hello"])
        self.assertIn("WriteFile failed; code 112.", src["setup_log"])
        suppressed = f"{STAMP}Defaulting to OK for suppressed message box (OK):\n   Hi there\n"
        self.assertEqual(hints.split_sources(None, suppressed)["setup_box"], ["Hi there"])

    def test_shorten(self):
        self.assertEqual(hints.shorten(f"cp {PREFIX}/drive_c/x/y.bin now", PREFIX),
                         "cp drive_c/x/y.bin now")
        self.assertEqual(hints.shorten("open /home/someone/Downloads/setup-1.bin", PREFIX),
                         "open .../setup-1.bin")
        self.assertEqual(hints.shorten('L"Z:\\\\home\\\\someone\\\\a.exe"'), 'L"Z:/.../a.exe"')
        self.assertEqual(hints.shorten("C:\\Games\\Demo\\demo.exe"),
                         "drive_c/Games/Demo/demo.exe")
        long = hints.shorten("x" * 1000 + "\x1b[31m")
        self.assertTrue(long.endswith("...") and len(long) <= hints.LINE_MAX + 3)
        self.assertNotIn("\x1b", hints.shorten("a\x1bb"))

    def test_lines(self):
        h = hints.find(run_log("err:module:import_dll Library a.dll not found"), None)
        out = hints.lines(h, details=True)
        self.assertTrue(out[0].startswith("- Wine could not find a.dll"))
        self.assertTrue(out[1].startswith("  Next: "))
        self.assertIn("Matched in the run's log (Wine's output): err:module", out[2])
        self.assertEqual(len(hints.lines(h)), 2)
        self.assertEqual(h[0].as_dict()["id"], "missing-dll")
        self.assertIn("relative to the prefix", hints.details_lead(h[0]))


class FileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.log = self.base / "demo-20261202-100000.log"
        self.log.write_text(run_log("err:module:import_dll Library a.dll not found",
                                    "--- exit status 1"))
        self.setup = self.base / "demo-20261202-100000.setup.log"
        self.setup.write_bytes(b"\xef\xbb\xbf" + box("Disk full code: WriteFile failed; "
                                                       "code 112.").replace("\n", "\r\n")
                               .encode())

    def test_for_result_reads_both_logs_after_a_failure_only(self):
        res = ExecResult(1, self.log, exit_status=1, setup_log=self.setup)
        self.assertEqual(ids(hints.for_result(res)), ["disk-full", "missing-dll"])
        self.assertEqual(hints.for_result(ExecResult(0, self.log, exit_status=0)), [])
        self.assertEqual(hints.for_result(None), [])
        self.assertEqual(hints.for_result(ExecResult(130, self.base / "gone.log")), [])

    def test_links_and_odd_files_are_not_read(self):
        link = self.base / "link.log"
        os.symlink(self.log, link)
        self.assertIsNone(hints.read_tail(link))
        self.assertIsNone(hints.read_tail(self.base))
        self.assertEqual(hints.for_files(link), [])

    def test_only_the_end_of_a_long_log_is_read(self):
        self.log.write_text(run_log("err:module:import_dll Library a.dll not found",
                                    *(["fixme:x"] * 200),
                                    "err:module:import_dll Library b.dll not found"))
        data = hints.read_tail(self.log, limit=200)
        self.assertTrue(data.startswith(b"---\n"))
        self.assertLessEqual(len(data), 204)
        text = data.decode()
        self.assertEqual([h.text.split()[4] for h in hints.find(text, None)], ["b.dll,"])


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.machine = {"user": ["nobody-here"], "home": [], "host": [], "real-name": [],
                        "machine-id": []}

    def build(self, status: str) -> str:
        (self.dir / "demo-20261202-100000.log").write_text(run_log(
            "err:module:import_dll Library d3dx9_43.dll (which is needed by "
            'L"C:\\\\Games\\\\Zyxwv\\\\zyxwv.exe") not found', status))
        return report.build_report("demo", log_dir=self.dir, machine=self.machine,
                                   read_sources=False, env={"HOME": str(self.dir)}).text

    def test_a_failed_run_has_likely_causes_in_fixed_words(self):
        text = self.build("--- exit status 1")
        self.assertIn("-- likely causes (signs gitfurl knows", text)
        part = text.split("-- likely causes", 1)[1].split("\n\n", 1)[0]
        self.assertIn("- Wine could not find", part)
        self.assertIn("  Next: Run the installer of the runtime", part)
        self.assertNotIn("Zyxwv", part)  # only the fixed words, never the matched line

    def test_a_good_run_has_none(self):
        self.assertNotIn("likely causes", self.build("--- exit status 0"))


class CliTests(unittest.TestCase):
    def test_print_hints(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "x.log"
            log.write_text(run_log("--- cancelled by user (process exit status -15)"))
            out = io.StringIO()
            with redirect_stdout(out):
                cli._print_hints(ExecResult(130, log), Path(tmp))
                cli._print_hints(ExecResult(0, log), Path(tmp))
        text = out.getvalue()
        self.assertTrue(text.startswith("What probably went wrong (read from this run's "
                                        "logs; hints only):\n  - You pressed Stop"))
        self.assertIn("    Next: Run Setup again", text)
        self.assertIn("    Matched in gitfurl's notes in the run's log: cancelled by user", text)
        self.assertEqual(text.count("What probably went wrong"), 1)


if __name__ == "__main__":
    unittest.main()
