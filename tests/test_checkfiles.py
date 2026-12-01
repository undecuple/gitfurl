"""Check files (gitfurl.checkfiles): the file record a native unpack writes, and the read-only
check against it, with `gitfurl cli check`. Archives are built in memory (tests/farc_writer.py)
and unpacked into a plain temporary "prefix"; nothing runs Wine."""

import contextlib
import io
import json
import os
import shutil
import stat
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from unittest import mock

try:
    from farc_writer import F, make_archive
except ImportError:  # python -m unittest tests.test_checkfiles
    from tests.farc_writer import F, make_archive

from gitfurl import checkfiles, cli, completions, extract, jsonout, paths
from gitfurl.extract import plan_extract
from gitfurl.route import NativeInstallPlan, RouteChoice, run_native

BIG = bytes(range(256)) * (5 * checkfiles.CHUNK // 256 // 2)  # 2.5 chunks


def blocks():
    return [("storing", [F("readme.txt", b"hello\n"), F("empty.dat", b"")]),
            ("lzma:1mb", [F("data", is_dir=True, dirnum=0), F("big.bin", BIG, dirnum=1),
                          F("text.txt", b"text\n" * 300, dirnum=1)])], ("", "data")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.src = self.base / "src"
        self.src.mkdir()
        self.setup = self.src / "setup.exe"
        self.setup.write_bytes(b"MZ" + b"\0" * 100)
        (self.src / "data1.bin").write_bytes(make_archive(*blocks()))
        self.env = {"XDG_DATA_HOME": str(self.base / "data"),
                    "XDG_STATE_HOME": str(self.base / "state"), "HOME": str(self.base)}
        patcher = mock.patch.dict("os.environ", self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(paths.ENV, None)
        self.prefix = self.base / "data" / "gitfurl" / "prefixes" / "p1"
        (self.prefix / "drive_c").mkdir(parents=True)
        self.logs = self.base / "state" / "gitfurl" / "logs"

    @property
    def dest(self):
        return self.prefix / "drive_c" / "Games" / "p1"

    def unpack(self, cancel=None, dest=None):
        plan = plan_extract(self.setup, "p1", dest=dest)
        native = NativeInstallPlan(self.setup, "p1", plan.prefix,
                                   RouteChoice("native", "you", (), plan), False)
        return run_native(native, cancel=cancel)

    def record_files(self):
        return sorted(self.logs.glob("p1-*" + checkfiles.SUFFIX))

    def check(self, **kw):
        return checkfiles.check("p1", **kw)

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = cli.main(list(argv))
        return status, out.getvalue(), err.getvalue()


class RecordTests(Base):
    def test_the_native_route_writes_the_record_beside_its_log(self):
        run = self.unpack()
        self.assertEqual(run.status, 0)
        [rec] = self.record_files()
        self.assertEqual(rec.name, run.log_path.name[:-len(".log")] + checkfiles.SUFFIX)
        self.assertEqual(stat.S_IMODE(rec.stat().st_mode), 0o600)
        lines = [json.loads(ln) for ln in rec.read_text().splitlines()]
        head, files, end = lines[0], lines[1:-1], lines[-1]
        self.assertEqual(head["schema"], checkfiles.SCHEMA)
        self.assertEqual(head["destination"], str(self.dest))
        self.assertEqual(head["target"], "C:\\Games\\p1")
        st = os.stat(self.prefix)
        self.assertEqual(head["prefix_id"], [st.st_dev, st.st_ino])
        self.assertEqual(end, {"end": {"files": 4, "complete": True}})
        by = {f["path"]: f for f in files}
        self.assertEqual(sorted(by), ["data/big.bin", "data/text.txt", "empty.dat",
                                      "readme.txt"])
        self.assertEqual(by["data/big.bin"]["size"], len(BIG))
        self.assertEqual(by["data/big.bin"]["crc32"], f"{zlib.crc32(BIG):08X}")
        self.assertIn("file record (for Check files)", run.log_path.read_text())

    def test_a_stopped_unpack_records_only_the_files_it_finished(self):
        cancel = threading.Event()
        real = extract._write_all

        def stop_after_first(plan, opened, root, c, on_progress, *a, **k):
            def progress(done, total):
                cancel.set()
                if on_progress is not None:
                    on_progress(done, total)
            return real(plan, opened, root, c, progress, *a, **k)

        with mock.patch.object(extract, "_write_all", stop_after_first):
            run = self.unpack(cancel=cancel)
        self.assertEqual(run.status, 130)
        [rec] = self.record_files()
        lines = [json.loads(ln) for ln in rec.read_text().splitlines()]
        self.assertEqual(lines[-1], {"end": {"files": 1, "complete": False}})
        res = self.check()
        # every listed file matches, but an unfinished unpack is never "all match"
        self.assertEqual((res.total, res.matched, res.status), (1, 1, 1))
        self.assertIn("That unpack did not finish", res.summary())
        self.assertIn("did not finish", "\n".join(res.lines()))
        status, out, _ = self.cli("check", "p1")
        self.assertEqual(status, 1)
        self.assertIn("did not finish", out)

    def test_a_refused_unpack_writes_no_record(self):
        self.dest.mkdir(parents=True)  # the destination exists: refused before writing
        with self.assertRaises(extract.ExtractRefused):
            self.unpack()
        self.assertEqual(self.record_files(), [])

    def test_portable_mode_puts_the_record_in_the_portable_folder(self):
        data = self.base / "stick" / "gitfurl-data"
        data.mkdir(parents=True, mode=0o700)
        prefix = data / "prefixes" / "p1"
        (prefix / "drive_c").mkdir(parents=True)
        os.chmod(data / "prefixes", 0o700)
        with mock.patch.dict("os.environ", {paths.ENV: str(data)}), \
                mock.patch.object(paths, "program_dir", lambda: None):
            self.prefix = prefix
            self.assertEqual(self.unpack().status, 0)
            [rec] = sorted((data / "logs").glob("p1-*" + checkfiles.SUFFIX))
            self.assertEqual(stat.S_IMODE(rec.stat().st_mode), 0o600)
            self.assertEqual(self.check().status, 0)
        self.assertFalse(self.logs.exists())  # nothing in the home folder's log folder

    def test_cli_extract_without_warnings_also_keeps_a_record(self):
        status, out, _err = self.cli("extract", str(self.setup), "--prefix", "p1", "--yes")
        self.assertEqual(status, 0, out)
        self.assertIn("file record (for Check files)", out)
        self.assertEqual(self.check().status, 0)


class CheckTests(Base):
    def test_every_file_matches(self):
        self.unpack()
        res = self.check()
        self.assertEqual((res.total, res.matched, res.status), (4, 4, 0))
        self.assertEqual(res.summary(), "4 of 4 files match; 0 changed; 0 missing.")

    def test_changed_missing_and_an_extra_file(self):
        self.unpack()
        big = self.dest / "data" / "big.bin"
        data = bytearray(big.read_bytes())
        data[len(data) // 2] ^= 1  # one byte, same size
        big.write_bytes(bytes(data))
        (self.dest / "data" / "text.txt").unlink()
        (self.dest / "extra.bin").write_bytes(b"added later")
        (self.dest / "readme.txt").write_bytes(b"longer than before\n")
        res = self.check()
        self.assertEqual(res.summary(), "1 of 4 files match; 2 changed; 1 missing.")
        self.assertEqual(res.status, 1)
        self.assertEqual(dict(res.changed), {"data/big.bin": "content differs",
                                             "readme.txt": "size 19, was 6"})
        self.assertEqual(res.missing, ["data/text.txt"])
        text = "\n".join(res.lines())
        self.assertNotIn("extra.bin", text)
        self.assertIn("missing: data/text.txt", text)
        self.assertIn(checkfiles.NOT_LOOKED, text)

    def test_a_link_in_place_of_a_folder_is_not_followed(self):
        self.unpack()
        elsewhere = self.base / "elsewhere"
        shutil.move(self.dest / "data", elsewhere)
        (self.dest / "data").symlink_to(elsewhere)
        res = self.check()
        self.assertEqual(dict(res.changed), {"data/big.bin": "now a link",
                                             "data/text.txt": "now a link"})

    def test_the_destination_gone_means_every_file_missing(self):
        self.unpack()
        shutil.rmtree(self.dest)
        res = self.check()
        self.assertEqual((res.missing_count, res.status), (4, 1))

    def test_no_record(self):
        res = self.check()
        self.assertFalse(res.has_record)
        self.assertEqual(res.status, 2)
        self.assertIn(checkfiles.NO_RECORD, res.summary())

    def test_a_record_of_an_earlier_prefix_of_that_name_is_left_aside(self):
        self.unpack()
        # the old folder is kept elsewhere, so the new one cannot reuse its inode number
        os.rename(self.prefix, self.base / "old-p1")
        (self.prefix / "drive_c").mkdir(parents=True)
        res = self.check()
        self.assertEqual(res.status, 2)
        self.assertIn("earlier prefix", "\n".join(res.notes))

    def test_unpacked_again_only_the_newest_record_counts(self):
        self.unpack()
        shutil.rmtree(self.dest)
        with mock.patch("gitfurl.route.datetime") as dt:
            dt.now.return_value.strftime.return_value = "29990101-000000"
            dt.now.return_value.isoformat.return_value = "x"
            self.unpack()
        self.assertEqual(len(self.record_files()), 2)
        res = self.check()
        self.assertEqual((len(res.used), res.total, res.status), (1, 4, 0))

    def test_a_tampered_record_cannot_lead_outside_the_destination(self):
        self.unpack()
        [rec] = self.record_files()
        (self.prefix / "drive_c" / "Games" / "outside").write_bytes(b"x")
        lines = rec.read_text().splitlines()
        lines.insert(1, json.dumps({"path": "../outside", "size": 1, "crc32": "00000000"}))
        rec.write_text("\n".join(lines) + "\n")
        res = self.check()
        self.assertEqual((res.checked, res.matched), (4, 4))

    def test_stop_between_files(self):
        self.unpack()
        cancel = threading.Event()
        res = self.check(cancel=cancel, on_progress=lambda done, total: cancel.set())
        self.assertTrue(res.stopped)
        self.assertEqual((res.checked, res.status), (1, 130))
        self.assertTrue(res.summary().startswith("Stopped after 1 of 4 files"))

    def test_stop_inside_a_large_file(self):
        self.unpack()
        cancel = threading.Event()
        reads = []
        real = os.read

        def read(fd, n):
            reads.append(n)
            cancel.set()
            return real(fd, n)

        with mock.patch.object(checkfiles.os, "read", read):
            res = self.check(cancel=cancel)
        self.assertTrue(res.stopped)
        self.assertEqual(len(reads), 1)  # the first chunk of the first file, then the stop


class RecordDamageTests(Base):
    """A record that was edited, cut or planted: never "all match", never a traceback."""

    def setUp(self):
        super().setUp()
        self.unpack()
        [self.rec] = self.record_files()
        self.lines = self.rec.read_text().splitlines()

    def write(self, lines):
        self.rec.write_text("\n".join(lines) + "\n")

    def file_line(self, path, size=1, crc="00000000"):
        return json.dumps({"path": path, "size": size, "crc32": crc})

    def later_unpack(self, dest):
        with mock.patch("gitfurl.route.datetime") as dt:
            dt.now.return_value.strftime.return_value = "29990101-000000"
            dt.now.return_value.isoformat.return_value = "x"
            self.unpack(dest=dest)

    def test_a_removed_line_is_not_all_match(self):
        self.write([self.lines[0], *self.lines[2:]])  # one file line gone, end line kept
        res = self.check()
        self.assertEqual((res.matched, res.total, res.status), (3, 3, 1))
        self.assertIn("The record has lost lines", res.summary())

    def test_a_corrupt_line_is_reported_unreadable(self):
        self.write([self.lines[0], "{not json", *self.lines[2:]])
        res = self.check()
        self.assertEqual((res.unreadable, res.matched, res.status), (1, 3, 1))
        self.assertIn("1 line(s) of the record could not be read", res.summary())
        self.assertIn("unreadable: 1 line(s)", "\n".join(res.lines()))
        status, out, _ = self.cli("check", "p1")
        self.assertEqual(status, 1)
        self.assertIn("could not be read", out)

    def test_every_line_corrupt_is_never_all_match(self):
        self.write([self.lines[0], *["garbage"] * 4, self.lines[-1]])
        res = self.check()
        self.assertEqual((res.matched, res.total, res.unreadable, res.status), (0, 0, 4, 1))

    def test_absolute_nul_and_non_int_entries_are_unreadable(self):
        bad = [self.file_line("/etc/passwd"), self.file_line("a\0b"),
               self.file_line("../up"), self.file_line("a//b"), self.file_line("a\\b"),
               json.dumps({"path": "x", "size": "1", "crc32": "00000000"}),
               json.dumps({"path": "x", "size": 1.5, "crc32": "00000000"}),
               json.dumps({"path": "x", "size": True, "crc32": "00000000"}),
               json.dumps({"path": "x", "size": -1, "crc32": "00000000"}),
               json.dumps({"path": "x", "size": 1, "crc32": "zz"}),
               json.dumps({"path": 5, "size": 1, "crc32": "00000000"}),
               '{"path": "x", "size": Infinity, "crc32": "00000000"}',
               '{"path": "\\ud800x", "size": 1, "crc32": "00000000"}',
               "[1, 2]", "[" * 10_000 + "]" * 10_000]
        self.write([*self.lines[:-1], *bad, self.lines[-1]])
        res = self.check()
        self.assertEqual((res.matched, res.unreadable, res.status), (4, len(bad), 1))

    def test_a_duplicate_path_counts_once(self):
        self.write([*self.lines[:-1], self.lines[1], self.lines[-1]])
        res = self.check()
        self.assertEqual((res.total, res.matched, res.duplicates), (4, 4, 1))
        self.assertIn("each path was counted once", "\n".join(res.lines()))
        self.assertEqual(res.status, 1)  # the end line no longer agrees

    def test_an_over_long_line_is_read_past(self):
        self.write([self.lines[0], self.file_line("x" * (checkfiles.LINE_MAX * 3)),
                    *self.lines[1:-1], json.dumps({"end": {"files": 5, "complete": True}})])
        res = self.check()
        self.assertEqual((res.matched, res.unreadable, res.status), (4, 1, 1))

    def test_a_non_int_end_line(self):
        self.write([*self.lines[:-1], json.dumps({"end": {"files": "4", "complete": True}})])
        res = self.check()
        self.assertEqual((res.matched, res.status), (4, 1))

    def test_an_unreadable_header_is_record_unreadable(self):
        self.write(["not a header", *self.lines[1:]])
        res = self.check()
        self.assertEqual(res.status, 2)
        self.assertIn("the file record could not be read", res.summary())
        status, _out, err = self.cli("check", "p1")
        self.assertEqual(status, 2)
        self.assertIn("could not be read", err)

    def test_a_destination_outside_the_prefix_is_refused(self):
        outside = self.base / "elsewhere"
        outside.mkdir()
        (outside / "secret.txt").write_bytes(b"s")
        for dest in (str(outside), str(self.prefix / ".." / "elsewhere"), "/"):
            head = json.loads(self.lines[0])
            head["destination"] = dest
            self.write([json.dumps(head),
                        self.file_line("secret.txt", 1, f"{zlib.crc32(b's'):08X}"),
                        json.dumps({"end": {"files": 1, "complete": True}})])
            with mock.patch.object(checkfiles, "_check_one") as one:
                res = self.check()
            one.assert_not_called()
            self.assertEqual((res.status, res.checked), (2, 0), dest)
            self.assertIn("outside the prefix", res.summary())

    def test_a_link_from_the_prefix_to_outside_is_refused(self):
        outside = self.base / "elsewhere"
        shutil.move(self.dest, outside)
        self.dest.symlink_to(outside)
        res = self.check()
        self.assertEqual((res.status, res.checked), (2, 0))

    def test_a_link_inside_the_prefix_on_the_way_is_not_followed(self):
        games = self.prefix / "drive_c" / "Games"
        shutil.move(games, self.prefix / "drive_c" / "Moved")
        games.symlink_to(self.prefix / "drive_c" / "Moved")
        res = self.check()
        self.assertEqual((res.status, res.checked), (2, 0))
        self.assertIn("now a link", res.summary())

    def test_a_link_in_place_of_a_file(self):
        target = self.base / "other.txt"
        target.write_bytes(b"hello\n")  # the same content: still not the file gitfurl wrote
        (self.dest / "readme.txt").unlink()
        (self.dest / "readme.txt").symlink_to(target)
        res = self.check()
        self.assertEqual(dict(res.changed), {"readme.txt": "now a link"})
        self.assertEqual(res.status, 1)

    def test_the_record_failing_mid_check(self):
        with mock.patch.object(checkfiles, "_entries", side_effect=OSError(5, "I/O error")):
            res = self.check()
        self.assertEqual(res.status, 2)
        self.assertIn("could not be read", res.summary())

    def test_the_cap_keeps_exact_counts(self):
        n = checkfiles.LISTED_MAX + 5
        self.write([self.lines[0], *(self.file_line(f"gone/{i}.dat") for i in range(n)),
                    self.file_line("readme.txt", 1),
                    json.dumps({"end": {"files": n + 1, "complete": True}})])
        res = self.check()
        self.assertEqual((res.missing_count, len(res.missing)), (n, checkfiles.LISTED_MAX))
        self.assertEqual((res.changed_count, res.total, res.status), (1, n + 1, 1))
        self.assertIn("missing: and 5 more", "\n".join(res.lines()))
        data = checkfiles.data(res)
        self.assertEqual((data["missing_count"], len(data["missing"])),
                         (n, checkfiles.LISTED_MAX))

    def test_ctrl_c_before_the_file_loop_is_130(self):
        with mock.patch.object(checkfiles, "records", side_effect=KeyboardInterrupt):
            res = self.check()
            self.assertEqual(res.status, 130)
            self.assertEqual(res.summary(), "Stopped before any file was checked.")
            status, _out, _ = self.cli("check", "p1")
        self.assertEqual(status, 130)

    def test_ctrl_c_during_the_files_is_130(self):
        real = checkfiles._check_one
        calls = []

        def interrupt(*a, **k):
            calls.append(1)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return real(*a, **k)

        with mock.patch.object(checkfiles, "_check_one", interrupt):
            status, out, _ = self.cli("check", "p1")
        self.assertEqual(status, 130)
        self.assertIn("Stopped after 1 of 4 files", out)

    def test_an_older_record_of_a_gone_folder_is_left_aside_for_a_newer_one(self):
        shutil.rmtree(self.dest)  # the first unpack's folder is gone
        self.later_unpack("C:\\Other")
        res = self.check()
        self.assertEqual((len(res.used), res.total, res.status), (1, 4, 0))
        self.assertIn("that folder is gone and a newer unpack went to another folder",
                      "\n".join(res.notes))

    def test_an_older_record_of_a_folder_still_there_still_counts(self):
        self.later_unpack("C:\\Other")
        res = self.check()
        self.assertEqual((len(res.used), res.total, res.status), (2, 8, 0))

    def test_the_newest_record_with_its_folder_gone_is_all_missing(self):
        self.later_unpack("C:\\Other")
        shutil.rmtree(self.prefix / "drive_c" / "Other")
        res = self.check()
        self.assertEqual((len(res.used), res.missing_count, res.status), (2, 4, 1))


    def test_complete_must_be_exactly_true(self):
        for value in (1, "true", None):
            end = {"files": 4} if value is None else {"files": 4, "complete": value}
            self.write([*self.lines[:-1], json.dumps({"end": end})])
            res = self.check()
            self.assertEqual((res.matched, res.status), (4, 1), value)
            self.assertIn("That unpack did not finish", res.summary())

    def test_a_missing_end_line(self):
        self.write(self.lines[:-1])
        res = self.check()
        self.assertEqual((res.matched, res.total, res.status), (4, 4, 1))
        self.assertIn("The record has lost lines", res.summary())
        self.assertIn("That unpack did not finish", res.summary())

    def test_the_record_deleted_while_files_are_checked(self):
        real = checkfiles._check_one

        def delete_then_check(*a, **k):
            self.rec.unlink(missing_ok=True)
            return real(*a, **k)

        with mock.patch.object(checkfiles, "_check_one", delete_then_check):
            res = self.check()
        # it was already open: every line is still read, and nothing escapes
        self.assertFalse(self.rec.exists())
        self.assertEqual((res.matched, res.status), (4, 0))

    def test_the_record_deleted_between_its_two_reads(self):
        real = checkfiles._entry

        def delete_then_parse(obj):
            self.rec.unlink(missing_ok=True)
            return real(obj)

        with mock.patch.object(checkfiles, "_entry", delete_then_parse):
            res = self.check()
        self.assertEqual((res.status, res.checked), (2, 0))
        self.assertIn("the file record could not be read", res.summary())

    def test_a_sibling_folder_with_the_prefix_name_as_start_is_refused(self):
        sibling = self.prefix.parent / "p1-evil" / "x"
        sibling.mkdir(parents=True)
        (sibling / "readme.txt").write_bytes(b"hello\n")
        head = json.loads(self.lines[0])
        head["destination"] = str(sibling)
        self.write([json.dumps(head), *self.lines[1:]])
        with mock.patch.object(checkfiles, "_check_one") as one:
            res = self.check()
        one.assert_not_called()
        self.assertEqual(res.status, 2)
        self.assertIn("outside the prefix", res.summary())
        self.assertIsNone(checkfiles.below_prefix(sibling, self.prefix))

    def test_an_empty_record(self):
        self.write([self.lines[0], json.dumps({"end": {"files": 0, "complete": True}})])
        res = self.check()
        self.assertEqual(res.status, 2)
        self.assertEqual(res.summary(), checkfiles.EMPTY)
        self.assertNotIn("Every file", res.summary())
        status, out, _ = self.cli("check", "p1")
        self.assertEqual(status, 2)
        self.assertIn("The record lists no files.", out)

    def test_a_path_of_a_thousand_parts_is_unreadable(self):
        deep = "/".join(["d"] * 999 + ["f.txt"])
        self.write([*self.lines[:-1], self.file_line(deep), self.lines[-1]])
        res = self.check()
        self.assertEqual((res.matched, res.unreadable, res.status), (4, 1, 1))
        ok = "/".join(["d"] * (checkfiles.PARTS_MAX - 1) + ["f.txt"])
        self.assertIsNotNone(checkfiles._entry({"path": ok, "size": 1, "crc32": "00000000"}))

    def test_a_recursion_error_while_checking_is_never_a_traceback(self):
        with mock.patch.object(checkfiles, "_check_one", side_effect=RecursionError):
            res = self.check()
        self.assertEqual((res.unreadable, res.matched, res.status), (4, 0, 1))

    def test_a_destination_with_a_lone_surrogate_is_refused(self):
        head = json.loads(self.lines[0])
        head["destination"] = str(self.dest) + "\ud800"
        self.write([json.dumps(head), *self.lines[1:]])
        res = self.check()
        self.assertEqual((res.status, res.checked), (2, 0))
        self.assertIn("outside the prefix", res.summary())
        status, _out, err = self.cli("check", "p1")
        self.assertEqual(status, 2)
        self.assertIn("error:", err)


class CliTests(Base):
    def test_exit_codes(self):
        status, out, _ = self.cli("check", "p1")
        self.assertEqual(status, 2)
        self.assertIn(checkfiles.NO_RECORD, out)
        self.unpack()
        status, out, _ = self.cli("check", "p1")
        self.assertEqual(status, 0)
        self.assertIn("4 of 4 files match; 0 changed; 0 missing.", out)
        (self.dest / "empty.dat").unlink()
        status, out, _ = self.cli("check", "p1")
        self.assertEqual(status, 1)
        self.assertIn("missing: empty.dat", out)
        status, _out, err = self.cli("check", "../x")
        self.assertEqual(status, 2)
        self.assertIn("invalid prefix name", err)
        status, _out, err = self.cli("check", "nosuch")
        self.assertEqual(status, 2)
        self.assertIn("there is no prefix nosuch", err)

    def test_json(self):
        self.unpack()
        (self.dest / "empty.dat").unlink()
        status, out, _ = self.cli("check", "p1", "--json")
        self.assertEqual(status, 1)
        data = json.loads(out)
        self.assertEqual(tuple(data), jsonout.CHECK_KEYS)
        self.assertEqual(data["schema"], "gitfurl.check/1")
        self.assertEqual((data["files"], data["matched"], data["missing"]),
                         (4, 3, ["empty.dat"]))
        status, out, _ = self.cli("check", "p2", "--json")
        self.assertEqual(status, 2)
        self.assertEqual(out, "")

    def test_json_without_a_record(self):
        status, out, _ = self.cli("check", "p1", "--json")
        self.assertEqual(status, 2)
        data = json.loads(out)
        self.assertFalse(data["has_record"])
        self.assertIn(checkfiles.NO_RECORD, data["summary"])

    def test_completions_offer_check_with_prefix_names(self):
        levels = {lv.path: lv for lv in completions.walk(cli.build_parser())}
        self.assertIn("check", dict(levels["/cli"].commands))
        self.assertEqual(levels["/cli/check"].positional, "prefix")
        self.assertIn("check", completions.script("fish", cli.build_parser()))


if __name__ == "__main__":
    unittest.main()
