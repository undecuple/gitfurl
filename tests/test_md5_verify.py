"""--verify-md5-list: the setup's own MD5 list read in memory with gitfurl's Inno reader
(inno.read_md5_list: one stored file's chunk decoded up to that file, checked against its
SHA-1 or SHA-256, nothing written), the list's text forms, and the extraction's use of it
(match by path below the destination, a mismatch removed or kept like a bad CRC-32, counts of
files it does not name and of files it names that were not written, so not verified), with
the plan's and the result's lines, and the refusals (no list, a list that names none of the
files, a list that fails the setup's checksum). Synthetic installers (tests/inno_writer.py) and archives
(tests/farc_writer.py) only.
"""

from __future__ import annotations

import hashlib
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

try:
    import inno_writer as iw
    from farc_writer import F, make_archive
except ImportError:  # run from the repository root
    from tests import inno_writer as iw
    from tests.farc_writer import F, make_archive

from gitfurl import extract, inno, route, summary
from gitfurl.timeline import Timeline


def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def bad_crc(data: bytes) -> int:
    return zlib.crc32(data) ^ 0x5A5A5A5A


FILES = {"Game.exe": b"MZ program " * 300, "data/levels.pak": bytes(range(256)) * 40,
         "data/Sub/music.ogg": b"OggS" + b"\x01" * 3000, "readme.txt": b"hello\n" * 10}


def md5_text(entries, sep: str = " *", newline: str = "\r\n", backslash: bool = True) -> bytes:
    lines = []
    for name, data in entries.items():
        shown = name.replace("/", "\\") if backslash else name
        lines.append(f"{md5(data)}{sep}{shown}")
    return newline.join(lines).encode() + newline.encode()


class ListText(unittest.TestCase):
    def test_both_md5sum_forms_and_paths_are_normalised(self):
        text = md5_text({"A/B.txt": b"x"}, " *") + md5_text({"c.txt": b"y"}, "  ", "\n", False)
        got, n = inno.parse_md5_list(text)
        self.assertEqual(n, 2)
        self.assertEqual(got, {"a/b.txt": {md5(b"x")}, "c.txt": {md5(b"y")}})
        self.assertEqual(inno.md5_key(".\\Data\\\\X.bin"), "data/x.bin")
        self.assertEqual(inno.md5_key("/Data/./X.bin"), "data/x.bin")

    def test_encodings_comments_and_other_lines(self):
        body = md5_text({"Über.txt": b"u"})
        for data in (body, b"\xef\xbb\xbf" + body, "\ufeff".encode("utf-16-le") +
                     body.decode().encode("utf-16-le"), body.decode().encode("cp1252")):
            got, n = inno.parse_md5_list(data)
            self.assertEqual((n, list(got)), (1, ["über.txt"]), data[:4])
        got, n = inno.parse_md5_list(b"; made by a tool\n# comment\n\nnot a hash line\n"
                                     b"0123 *short.txt\n" + md5_text({"ok.txt": b"1"}))
        self.assertEqual((n, list(got)), (1, ["ok.txt"]))
        self.assertEqual(inno.parse_md5_list(b"")[1], 0)

    def test_one_path_with_two_hashes_keeps_both(self):
        got, n = inno.parse_md5_list(md5_text({"a.txt": b"1"}) + md5_text({"A.TXT": b"2"}))
        self.assertEqual(n, 2)
        self.assertEqual(got["a.txt"], {md5(b"1"), md5(b"2")})


class Reading(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def setup_exe(self, files, **kw) -> Path:
        data, facts = iw.build(iw.Spec(files=files, **kw))
        path = self.base / "setup.exe"
        path.write_bytes(data)
        for name, extra in facts.get("files", {}).items():
            (self.base / name).write_bytes(extra)
        return path

    def test_the_list_is_read_in_memory_in_every_layout(self):
        text = md5_text(FILES)
        other = iw.WFile("{app}\\big.bin", b"\x90\xe8" * 20000, call_filter=True)
        for kw in ({"compression": 3}, {"compression": 4, "solid": True}, {"compression": 1},
                   {"compression": 0}, {"compression": 2, "solid": True},
                   {"compression": 3, "spanning": True, "slice_size": 9000},
                   {"compression": 3, "loader": False}):
            with self.subTest(**kw):
                for p in self.base.iterdir():
                    p.unlink()
                path = self.setup_exe([other, iw.WFile("{app}\\Checks\\game.MD5", text),
                                       iw.WFile("{app}\\readme.txt", b"r")], **kw)
                before = sorted(p.name for p in self.base.iterdir())
                got = inno.read_md5_list(path)
                self.assertEqual(sorted(p.name for p in self.base.iterdir()), before)
                self.assertEqual((got.lines, got.lists), (len(FILES), 1))
                self.assertEqual(got.hashes["data/sub/music.ogg"],
                                 frozenset([md5(FILES["data/Sub/music.ogg"])]))

    def test_the_call_filter_is_undone_and_the_checksum_checked(self):
        text = md5_text(FILES)
        path = self.setup_exe([iw.WFile("{app}\\a.md5", text, call_filter=True)])
        self.assertEqual(inno.read_md5_list(path).lines, len(FILES))
        path = self.setup_exe([iw.WFile("{app}\\a.md5", text, bad_hash=True)])
        with self.assertRaises(inno.InnoError) as cm:
            inno.read_md5_list(path)
        self.assertIn("does not match its checksum", str(cm.exception))

    def test_which_entries_count_as_lists(self):
        text = md5_text(FILES)
        path = self.setup_exe([
            iw.WFile("{app}\\one.md5", text), iw.WFile("{app}\\notes.txt", text),
            iw.WFile("{app}\\enc.md5", text, encrypted=True),
            iw.WFile("{app}\\ext.md5", kind="external", source="{src}\\x.md5"),
            iw.WFile("{tmp}\\two.md5", md5_text({"extra.dat": b"e"}))], password=True)
        s = inno.read_setup(path)
        self.assertEqual([s.files[i].dest for i in inno.md5_list_entries(s)],
                         ["{app}\\one.md5", "{tmp}\\two.md5"])
        got = inno.read_md5_list(path, s)
        self.assertEqual((got.lines, got.lists), (len(FILES) + 1, 2))

    def test_no_list_and_size_cap(self):
        path = self.setup_exe([iw.WFile("{app}\\a.txt", b"a")])
        self.assertIsNone(inno.read_md5_list(path))
        path = self.setup_exe([iw.WFile("{app}\\a.md5", b"nothing that is a hash line\n")])
        self.assertIsNone(inno.read_md5_list(path))
        path = self.setup_exe([iw.WFile("{app}\\a.md5", md5_text(FILES))])
        with mock.patch.object(inno, "MD5_LIST_CAP", 10):
            self.assertIsNone(inno.read_md5_list(path))  # too large: not taken as a list
            s = inno.read_setup(path)
            with self.assertRaises(inno.InnoError):
                inno.read_stored_file(path, s, 0)


class Extraction(unittest.TestCase):
    """An Inno setup.exe with its MD5 list and a FreeArc archive beside it whose index
    CRC-32s are all wrong (as on the approved test installer)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.src = self.base / "src"
        self.src.mkdir()
        self.prefix = self.base / "data" / "gitfurl" / "prefixes" / "p1"
        (self.prefix / "drive_c").mkdir(parents=True)
        self.env = mock.patch.dict("os.environ", {"XDG_DATA_HOME": str(self.base / "data"),
                                                  "HOME": str(self.base)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.dest = self.prefix / "drive_c" / "Games" / "p1"

    def write(self, listed: dict, archived: dict, *, list_file: bool = True,
              crc=bad_crc, bad_hash: bool = False) -> Path:
        files = [iw.WFile("{app}\\game.md5", md5_text(listed), bad_hash=bad_hash)] \
            if list_file else \
            [iw.WFile("{app}\\a.txt", b"a")]
        data, _facts = iw.build(iw.Spec(files=files))
        setup = self.src / "setup.exe"
        setup.write_bytes(data)
        folders = sorted({n.rsplit("/", 1)[0] for n in archived if "/" in n})
        fs = []
        for name, content in archived.items():
            folder, _, base = name.rpartition("/")
            fs.append(F(base, content, dirnum=folders.index(folder) + 1 if folder else 0))
        blocks = [("lzma", fs)]
        (self.src / "setup-1.bin").write_bytes(make_archive(
            blocks, folders=("", *folders), crc32=lambda b, crc=crc: crc(b)))
        return setup

    def plan(self, setup: Path, **kw):
        return extract.plan_extract(setup, "p1", accept_bad_index_crc=True, **kw)

    def test_every_file_matches_by_path_although_every_crc_is_wrong(self):
        setup = self.write(FILES, FILES)
        plan = self.plan(setup, verify_md5_list=True)
        text = "\n".join(plan.describe())
        self.assertIn("the setup's own file list (4 MD5 hashes) will be used to check the "
                      "files", text)
        res = extract.extract(plan)
        self.assertTrue(res.ok, res.lines())
        self.assertEqual((res.files, res.md5_checked, res.md5_matched), (4, 4, 4))
        self.assertIn("4 of 4 files match the setup's own MD5 list", res.lines())
        for name, data in FILES.items():
            self.assertEqual((self.dest / name).read_bytes(), data)

    def test_a_list_written_from_the_folder_above_lines_up(self):
        listed = {f"My Game/{name}": data for name, data in FILES.items()}
        setup = self.write(listed, FILES)
        plan = self.plan(setup, verify_md5_list=True)
        self.assertTrue(plan.md5_list.folder_dropped)
        self.assertIn("one folder above the install folder, which is left out", plan.md5_line())
        res = extract.extract(plan)
        self.assertEqual((res.md5_checked, res.md5_matched, res.md5_missing), (4, 4, 0))
        # a shared first folder that the archive also has is kept
        setup = self.write({f"data/{n}": d for n, d in FILES.items()},
                           {f"data/{n}": d for n, d in FILES.items()})
        self.assertFalse(extract.plan_extract(setup, "p2", accept_bad_index_crc=True,
                                              verify_md5_list=True).md5_list.folder_dropped)
        self.assertIsNone(inno.Md5List({"a": frozenset(), "b/c": frozenset()}, 2, 1)
                          .without_first_folder())

    def test_a_tie_keeps_the_list_as_it_is(self):
        # as it is, the list names data/a.txt; without its first folder it names b.txt:
        # one planned file either way, so the list is used as it is
        a, b = b"first file", b"second file"
        setup = self.write({"data/a.txt": a, "data/b.txt": b}, {"data/a.txt": a, "b.txt": b},
                           crc=zlib.crc32)
        plan = self.plan(setup, verify_md5_list=True)
        self.assertFalse(plan.md5_list.folder_dropped)
        self.assertNotIn("left out", plan.md5_line())
        res = extract.extract(plan)
        self.assertTrue(res.ok, res.lines())
        self.assertEqual((res.md5_checked, res.md5_matched, res.md5_unlisted, res.md5_missing),
                         (1, 1, 1, 1))

    def test_without_the_option_every_file_fails_and_the_plan_suggests_it(self):
        setup = self.write(FILES, FILES)
        plan = self.plan(setup)
        self.assertTrue(any("--verify-md5-list checks each file it names" in n
                            for n in plan.notes))
        res = extract.extract(plan)
        self.assertEqual(len(res.crc_errors), 4)
        self.assertFalse(res.md5_used)

    def test_a_mismatch_follows_the_crc_policy_and_other_counts(self):
        listed = dict(FILES)
        listed["readme.txt"] = b"something else"
        listed["missing/never.dat"] = b"n"
        archived = dict(FILES)
        archived["extra/notlisted.bin"] = b"not in the list"
        setup = self.write(listed, archived)
        res = extract.extract(self.plan(setup, verify_md5_list=True))
        self.assertFalse(res.ok)
        self.assertEqual(res.md5_errors, ["readme.txt"])
        self.assertFalse((self.dest / "readme.txt").exists())
        self.assertEqual((res.md5_checked, res.md5_matched, res.md5_unlisted, res.md5_missing),
                         (4, 3, 1, 1))
        # the file it does not name is checked by its CRC-32 (wrong here): removed
        self.assertEqual(res.crc_errors, ["extra/notlisted.bin"])
        lines = res.lines()
        self.assertIn("3 of 4 files match the setup's own MD5 list; 1 file written that it "
                      "does not name (checked by CRC-32); 1 file it names was not written, so not "
                      "verified",
                      lines)
        self.assertTrue(any(ln.startswith("1 file did not match the setup's own MD5 list "
                                          "(removed again): readme.txt") for ln in lines))
        what = summary.native(1, res, "C:\\Games\\p1", "p1", [])
        self.assertIn("2 files may be damaged", what.outcome)

    def test_kept_with_keep_bad_file_crc(self):
        listed = dict(FILES)
        listed["readme.txt"] = b"something else"
        setup = self.write(listed, FILES)
        plan = self.plan(setup, verify_md5_list=True, keep_bad_file_crc=True)
        self.assertIn("KEPT and listed", plan.md5_line())
        res = extract.extract(plan)
        self.assertEqual((res.md5_kept, res.md5_errors, res.files), (["readme.txt"], [], 4))
        self.assertTrue((self.dest / "readme.txt").exists())
        self.assertEqual(res.kept_bad, 1)
        self.assertTrue(any(ln.startswith("WARNING: 1 file kept although the MD5 does not "
                                          "match") for ln in res.lines()))

    def test_files_checked_by_the_list_go_into_the_file_record(self):
        # Check files records what was written and kept, with the CRC-32 as written (the
        # archive's own CRC-32s are wrong here), also for files the MD5 list decided.
        listed = dict(FILES)
        listed["readme.txt"] = b"something else"
        archived = dict(FILES)
        archived["extra/notlisted.bin"] = b"not in the list"
        setup = self.write(listed, archived, crc=zlib.crc32)
        rec = mock.Mock()
        res = extract.extract(self.plan(setup, verify_md5_list=True), record=rec)
        added = {"/".join([*c.args[0], c.args[1]]): c.args[2:] for c in rec.add.call_args_list}
        self.assertNotIn("readme.txt", added)  # removed again: not in the record
        want = {n: (len(d), zlib.crc32(d)) for n, d in archived.items() if n != "readme.txt"}
        self.assertEqual(added, want)
        self.assertEqual(res.md5_errors, ["readme.txt"])

    def test_a_kept_mismatch_goes_into_the_file_record(self):
        listed = dict(FILES)
        listed["readme.txt"] = b"something else"
        setup = self.write(listed, FILES)
        rec = mock.Mock()
        extract.extract(self.plan(setup, verify_md5_list=True, keep_bad_file_crc=True),
                        record=rec)
        added = {"/".join([*c.args[0], c.args[1]]) for c in rec.add.call_args_list}
        self.assertEqual(added, set(FILES))

    def test_the_timeline_rows(self):
        setup = self.write(FILES, FILES)
        plan = self.plan(setup, verify_md5_list=True)
        res = extract.extract(plan)
        tl = Timeline()
        route._tl_unpack_end(tl, plan, res)
        titles = [e.what for e in tl.entries()]
        self.assertIn("4 of 4 files match the setup's own MD5 list", titles)
        # the files it names that were not written: the same words as the result's line
        listed = dict(FILES, **{"gone/never.dat": b"n"})
        (self.prefix.parent / "p2" / "drive_c").mkdir(parents=True)
        setup = self.write(listed, FILES)
        plan = extract.plan_extract(setup, "p2", accept_bad_index_crc=True,
                                    verify_md5_list=True)
        res = extract.extract(plan)
        tl = Timeline()
        route._tl_unpack_end(tl, plan, res)
        line = ("4 of 4 files match the setup's own MD5 list; 1 file it names was not written, "
                "so not verified")
        self.assertEqual(res.md5_line(), line)
        self.assertIn(line, [e.what for e in tl.entries()])

    def test_refusals_before_anything_is_written(self):
        setup = self.write(FILES, FILES, list_file=False)
        with self.assertRaises(extract.ExtractRefused) as cm:
            self.plan(setup, verify_md5_list=True)
        self.assertEqual(str(cm.exception), extract.MD5_NONE)
        arc = self.src / "setup-1.bin"
        with self.assertRaises(extract.ExtractRefused) as cm:
            self.plan(arc, verify_md5_list=True)
        self.assertEqual(str(cm.exception), extract.MD5_NOT_INNO)
        self.assertFalse((self.prefix / "drive_c" / "Games").exists())

    def test_a_list_that_names_none_of_the_files_is_refused(self):
        # "0 of 0 files match" would read as a check: refused when the plan is made
        setup = self.write({"elsewhere/other.bin": b"o", "elsewhere/more.bin": b"m"}, FILES)
        with self.assertRaises(extract.ExtractRefused) as cm:
            self.plan(setup, verify_md5_list=True)
        self.assertEqual(str(cm.exception), extract.MD5_NAMES_NONE)
        self.assertIn("names none of the files this run writes", str(cm.exception))
        self.assertFalse((self.prefix / "drive_c" / "Games").exists())
        # without the option the same setup plans as before (no list read)
        self.assertIsNone(self.plan(setup).md5_list)

    def test_a_list_that_fails_the_setups_checksum_is_refused(self):
        setup = self.write(FILES, FILES, bad_hash=True)
        with self.assertRaises(extract.ExtractRefused) as cm:
            self.plan(setup, verify_md5_list=True)
        self.assertIn("the setup's MD5 list could not be read", str(cm.exception))
        self.assertIn("does not match its checksum", str(cm.exception))
        self.assertFalse((self.prefix / "drive_c" / "Games").exists())


if __name__ == "__main__":
    unittest.main()
