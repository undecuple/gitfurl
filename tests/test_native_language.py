"""The chosen language on the native route (gitfurl.setup_choices.language_cut,
gitfurl.route.native_language): FreeArc archives that the setup's own entries tie to other
languages are left out, and the plan, the result and the timeline say so. Synthetic Inno Setup
installers (tests/inno_writer.py) and FreeArc archives (tests/farc_writer.py) only, built in a
temporary folder; nothing runs, and the unpack writes into a temporary prefix."""

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

try:
    import inno_writer as w
    from farc_writer import F, make_archive
except ImportError:  # python -m unittest tests.test_native_language
    from tests import inno_writer as w
    from tests.farc_writer import F, make_archive

from gitfurl import cli
from gitfurl import setup_choices as sc
from gitfurl.detect import detect
from gitfurl.route import NativeInstallPlan, choose_route, native_language, run_native
from gitfurl.timeline import Timeline

LANGS = [("en", 0x0409), ("russian", 0x0419)]
UNARC = "{tmp}\\unarc.exe"


def unpack(archive: str, languages: str = "", components: str = "") -> w.WRun:
    """A [Run] entry that unpacks `archive` beside the installer, as a script would."""
    return w.WRun(UNARC, parameters=f'x -y "{{src}}\\{archive}" -dp"{{app}}"',
                  languages=languages, components=components, flags=("skip if silent",))


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.src = self.base / "src"
        self.src.mkdir()
        self.setup = self.src / "setup.exe"
        self.data = self.base / "data"
        self.env = {"XDG_DATA_HOME": str(self.data), "XDG_STATE_HOME": str(self.base / "state"),
                    "HOME": str(self.base)}
        patcher = mock.patch.dict("os.environ", self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.prefix = self.data / "gitfurl" / "prefixes" / "p1"

    def make(self, run=(), files=(), components=(), code=(), languages=LANGS):
        """setup.exe and three archives sharing its name: setup-01.bin (the game files),
        setup-02.bin (English speech) and setup-03.bin (Russian speech)."""
        data, _ = w.build(w.Spec(languages=list(languages), files=list(files), run=list(run),
                                 components=list(components),
                                 code=w.code_blob(list(code)) if code else b""))
        self.setup.write_bytes(data)
        for name, content in (("setup-01.bin", [F("Game.exe", b"MZ" + bytes(300)),
                                                F("base.dat", b"b" * 100)]),
                              ("setup-02.bin", [F("speech_en.dat", b"e" * 70)]),
                              ("setup-03.bin", [F("speech_ru.dat", b"r" * 90),
                                                F("fonts_ru.dat", b"f" * 10)])):
            (self.src / name).write_bytes(make_archive([("storing", content)], ("",)))
        choice = choose_route(self.setup, "p1", detect(self.setup), "native", self.env)
        self.assertEqual(choice.route, "native", choice.line())
        return choice

    def cut(self, choice, language=None):
        picked = sc.pick(self.setup, sc.MODE_NATIVE,
                         answers={"language": language} if language else None)
        return picked, native_language(choice, picked)

    def tied(self):
        return self.make(run=[unpack("setup-01.bin"), unpack("setup-02.bin", "en"),
                              unpack("setup-03.bin", "russian")])


class CutTests(Base):
    def test_english_leaves_out_the_archive_marked_russian(self):
        _picked, choice = self.cut(self.tied())
        x = choice.extract
        self.assertEqual([ap.path.name for ap in x.archives], ["setup-01.bin", "setup-02.bin"])
        self.assertEqual([g.name for g in x.left_out], ["setup-03.bin"])
        self.assertEqual(x.selection, "Language: En. Leaving out 2 files (archive setup-03.bin) "
                                      "marked for Russian by the installer.")
        self.assertEqual((x.file_count, x.total_size), (3, 302 + 100 + 70))

    def test_russian_is_the_mirror(self):
        _picked, choice = self.cut(self.tied(), "russian")
        x = choice.extract
        self.assertEqual([g.name for g in x.left_out], ["setup-02.bin"])
        self.assertEqual(x.selection, "Language: Russian. Leaving out 1 file (archive "
                                      "setup-02.bin) marked for En by the installer.")
        self.assertEqual(x.file_count, 4)

    def test_an_entry_for_both_languages_keeps_the_archive(self):
        choice = self.make(run=[unpack("setup-02.bin", "en"), unpack("setup-03.bin", "russian"),
                                unpack("setup-03.bin", "en russian")])
        _picked, choice = self.cut(choice)
        self.assertEqual(choice.extract.left_out, ())
        self.assertIn("No archive is marked only for other languages",
                      choice.extract.selection)

    def test_an_external_files_entry_ties_an_archive(self):
        choice = self.make(files=[w.WFile("{tmp}\\setup-03.bin", kind="external",
                                          source="{src}\\setup-03.bin", languages="russian")])
        _picked, choice = self.cut(choice)
        self.assertEqual([g.name for g in choice.extract.left_out], ["setup-03.bin"])

    def test_a_condition_that_is_not_understood_keeps_the_archive(self):
        choice = self.make(run=[unpack("setup-03.bin", "russian and (")])
        _picked, choice = self.cut(choice)
        x = choice.extract
        self.assertEqual(x.left_out, ())
        self.assertEqual(len(x.archives), 3)
        self.assertEqual(x.selection_notes, ("setup-03.bin is kept: an entry that names it has "
                                             "a Languages condition gitfurl does not "
                                             "understand",))

    def test_code_that_also_names_the_archive_keeps_it(self):
        choice = self.make(run=[unpack("setup-03.bin", "russian")],
                           code=["{src}\\setup-03.bin"])
        _picked, choice = self.cut(choice)
        self.assertEqual(choice.extract.left_out, ())
        self.assertIn("the script's [Code] also names it", choice.extract.selection_notes[0])

    def test_no_markings_gives_the_note(self):
        choice = self.make(run=[unpack("setup-02.bin"), unpack("setup-03.bin")])
        _picked, choice = self.cut(choice)
        self.assertEqual(choice.extract.left_out, ())
        self.assertEqual(choice.extract.selection,
                         "This installer offers En and Russian. gitfurl can't tell which "
                         "files belong to which language (the choice is made in Setup's own "
                         "code), so it unpacks all of them.")

    def test_a_component_for_one_language_ties_its_archive(self):
        comps = [("main", "", 1, "Game files"),
                 ("voices_ru", "", 0, "Russian speech", "russian")]
        choice = self.make(components=comps,
                           run=[unpack("setup-03.bin", components="voices_ru")])
        _picked, en = self.cut(choice)
        self.assertEqual([g.name for g in en.extract.left_out], ["setup-03.bin"])
        _picked, ru = self.cut(choice, "russian")
        self.assertEqual(ru.extract.left_out, ())

    def test_one_language_changes_nothing(self):
        choice = self.make(run=[unpack("setup-03.bin", "en")], languages=[("en", 0x0409)])
        picked, after = self.cut(choice)
        self.assertIs(after, choice)

    def test_every_archive_marked_away_keeps_them_all(self):
        choice = self.make(run=[unpack(n, "russian") for n in
                                ("setup-01.bin", "setup-02.bin", "setup-03.bin")])
        _picked, choice = self.cut(choice)
        self.assertEqual(choice.extract.left_out, ())
        self.assertIn("leaves out none of them", choice.extract.selection_notes[-1])


class PlanAndRunTests(Base):
    def test_cli_dry_run_says_what_is_left_out(self):
        self.tied()
        code, out, err = run_cli("install", str(self.setup), "--prefix", "p1", "--dry-run",
                                 "--route", "native")
        self.assertEqual(code, 0, err)
        self.assertIn("on this route only the language is used: archives that Setup's own "
                      "entries mark for another language are left out", out)
        self.assertIn("  language used: En (the script's first language; choose another in "
                      "Setup's choices or with --language)", out)
        self.assertIn("  Language: En. Leaving out 2 files (archive setup-03.bin) marked for "
                      "Russian by the installer.", out)
        self.assertIn("left out, not opened or written: archive setup-03.bin (2 files, 100 bytes): "
                      "marked for Russian by the installer", out)
        self.assertIn("in total: 3 files", out)
        code, out, err = run_cli("install", str(self.setup), "--prefix", "p1", "--dry-run",
                                 "--route", "native", "--language", "russian")
        self.assertEqual(code, 0, err)
        self.assertIn("language used: Russian (your answer)", out)
        self.assertIn("Leaving out 1 file (archive setup-02.bin) marked for En", out)

    def test_cli_note_without_markings(self):
        self.make()
        code, out, err = run_cli("install", str(self.setup), "--prefix", "p1", "--dry-run",
                                 "--route", "native")
        self.assertEqual(code, 0, err)
        self.assertIn("This installer offers En and Russian. gitfurl can't tell", out)

    def test_unpack_writes_only_the_chosen_language_and_counts_it(self):
        picked, choice = self.cut(self.tied(), "russian")
        (self.prefix / "drive_c").mkdir(parents=True)
        tl = Timeline()
        plan = NativeInstallPlan(self.setup, "p1", self.prefix, choice, False, choices=picked)
        res = run_native(plan, env=self.env, timeline=tl)
        self.assertEqual(res.status, 0, res.lines)
        dest = choice.extract.dest
        self.assertEqual(sorted(p.name for p in dest.rglob("*")),
                         ["Game.exe", "base.dat", "fonts_ru.dat", "speech_ru.dat"])
        self.assertEqual((res.result.files, res.result.bytes_written), (4, 302 + 100 + 90 + 10))
        self.assertIn("left out, as the plan said (not written, not counted above): archive "
                      "setup-02.bin (1 file, 70 bytes): marked for En by the installer", res.lines)
        log = res.log_path.read_text()
        self.assertIn("language: Language: Russian. Leaving out 1 file", log)
        self.assertNotIn("archive: " + str(self.src / "setup-02.bin"), log)
        rows = [(e.kind, e.what) for e in tl.entries()]
        self.assertIn(("skip", "Language: Russian. Leaving out 1 file (archive setup-02.bin) "
                       "marked for En by the installer."), rows)
        tl.close()


class CardTests(Base):
    def test_native_card_answers_only_the_language(self):
        from gitfurl.planview import ChoicesState

        self.tied()
        state = ChoicesState()
        state.follow(str(self.setup), sc.MODE_NATIVE)
        self.assertTrue(state.live)
        rows = {r.key: r for r in state.rows()}
        self.assertTrue(rows["language"].enabled)
        state.set_values({"language": "russian"})
        picked = state.picked()
        self.assertEqual(picked.choice.language, "russian")
        self.assertEqual(picked.language_source(), "your answer")


class EdgeTests(Base):
    """Only the language decides the cut; names match exactly whatever their case or slashes;
    whatever gitfurl cannot settle keeps the archive."""

    def left(self, choice, language=None):
        return [g.name for g in self.cut(choice, language)[1].extract.left_out]

    def test_an_unselected_component_does_not_cut_an_archive(self):
        comps = [("main", "", 1, "Game files"), ("optional", "", 0, "Optional")]
        choice = self.make(components=comps,
                           run=[unpack("setup-03.bin", "en", components="optional"),
                                unpack("setup-03.bin", "russian")])
        for answer in (["!optional"], ["optional"]):  # --apply-setup-entries keeps them
            picked = sc.pick(self.setup, sc.MODE_ENTRIES, answers={"components": answer})
            self.assertEqual(native_language(choice, picked).extract.left_out, (), answer)
        self.assertEqual(self.left(choice), [])

    def test_the_cut_does_not_follow_a_later_component_answer(self):
        comps = [("main", "", 1, "Game files"), ("optional", "", 0, "Optional")]
        choice = self.make(components=comps,
                           run=[unpack("setup-02.bin", "en", components="optional"),
                                unpack("setup-03.bin", "russian")])
        before = sc.pick(self.setup, sc.MODE_ENTRIES, answers={"components": ["optional"]})
        after = sc.pick(self.setup, sc.MODE_ENTRIES, answers={"components": ["!optional"]})
        cuts = [[g.name for g in native_language(choice, p).extract.left_out]
                for p in (before, after)]
        self.assertEqual(cuts, [["setup-03.bin"], ["setup-03.bin"]])

    def test_neutral_chosen_and_other_entries_keep_the_archive(self):
        choice = self.make(run=[unpack("setup-03.bin"), unpack("setup-03.bin", "en"),
                                unpack("setup-03.bin", "russian")])
        self.assertEqual(self.left(choice), [])
        self.assertEqual(self.left(choice, "russian"), [])

    def test_names_match_whatever_the_case_and_slashes(self):
        run = [w.WRun(UNARC, parameters='x "{src}\\Setup-03.BIN"', languages="russian"),
               w.WRun(UNARC, parameters="x {src}/setup-02.bin", languages="en")]
        files = [w.WFile("{tmp}\\x.bin", kind="external", source="{src}/SETUP-03.bin",
                         languages="russian")]
        choice = self.make(run=run, files=files)
        self.assertEqual(self.left(choice), ["setup-03.bin"])
        self.assertEqual(self.left(choice, "russian"), ["setup-02.bin"])

    def test_a_wildcard_files_entry_keeps_the_archive(self):
        files = [w.WFile("{tmp}\\x.bin", kind="external", source="{src}\\setup-0*.bin",
                         languages="russian")]
        choice = self.make(run=[unpack("setup-03.bin", "russian")], files=files)
        picked, after = self.cut(choice)
        self.assertEqual(after.extract.left_out, ())
        self.assertIn("a [Files] entry with a wildcard also matches it",
                      after.extract.selection_notes[0])

    def test_unreadable_code_keeps_the_archive(self):
        choice = self.make(run=[unpack("setup-03.bin", "russian")])
        picked = sc.pick(self.setup, sc.MODE_NATIVE)
        picked.setup.code.present, picked.setup.code.walked = True, False
        after = native_language(choice, picked)
        self.assertEqual(after.extract.left_out, ())
        self.assertIn("could not be read for the names it uses",
                      after.extract.selection_notes[0])

    def test_a_language_the_setup_does_not_have_ties_nothing(self):
        choice = self.make(run=[unpack("setup-03.bin", "german")])
        self.assertEqual(self.left(choice), [])
        self.assertEqual(self.left(choice, "russian"), [])
        # named with one the setup has, the unknown name does not matter
        choice = self.make(run=[unpack("setup-03.bin", "russian german")])
        self.assertEqual(self.left(choice), ["setup-03.bin"])



def paired_spec():
    """A setup that defines its components, a task and its postinstall entries once per
    language (the same names, one copy marked Languages: en and one russian), plus a
    postinstall entry whose language condition is not understood."""
    comps = [("text", "", 1, "Game files RU", "russian"), ("text", "", 1, "Main game files", "en"),
             ("directx", "", 0, "DirectX RU", "russian"), ("directx", "", 0, "DirectX", "en")]
    tasks = [("desktopicon", 0, "Desktop icon RU", "", "", "", "russian"),
             ("desktopicon", 0, "Desktop icon", "", "", "", "en")]
    run = [w.WRun("{app}\\check.exe", flags=("post-install",), description=d, languages=lg)
           for d, lg in (("Check files RU", "russian"), ("Check files", "en"))]
    run += [w.WRun("{tmp}\\redist.exe", flags=("post-install",), description=d, languages=lg)
            for d, lg in (("Install DirectX RU", "russian"), ("Install DirectX", "en"))]
    run.append(w.WRun("{app}\\odd.exe", flags=("post-install",), description="Odd entry",
                      languages="en and ("))
    return w.Spec(languages=list(LANGS), components=comps, tasks=tasks, run=run)


class PairedEntryTests(Base):
    """Every listing shows the chosen language's copy only, once."""

    def setUp(self):
        super().setUp()
        self.setup.write_bytes(w.build(paired_spec())[0])

    def dry(self, *extra):
        code, out, err = run_cli("install", str(self.setup), "--prefix", "p1", "--dry-run",
                                 *extra)
        self.assertEqual(code, 0, err)
        return out

    def test_default_language_shows_one_copy_and_the_hidden_count(self):
        out = self.dry()
        for shown in ("Main game files (text)", "DirectX (directx)", "Desktop icon (desktopicon)",
                      "Check files ({app}\\check.exe)", "Install DirectX ({tmp}\\redist.exe)"):
            self.assertEqual(out.count(shown), 1, shown)
        for hidden in ("Game files RU", "DirectX RU", "Desktop icon RU", "Check files RU"):
            self.assertNotIn(hidden, out)
        self.assertIn("Showing Setup's entries for En; 5 entries for other languages are "
                      "hidden.", out)
        self.assertIn("Odd entry ({app}\\odd.exe) (language condition not understood)", out)
        self.assertIn("components text, directx; tasks desktopicon; language En", out)
        self.assertNotIn("text, text", out)
        # the detection's [Run] list: the script's first language
        self.assertIn("for En (the script's first language; 2 entries for other languages "
                      "hidden)", out)

    def test_russian_shows_the_other_copy(self):
        out = self.dry("--language", "russian")
        for shown in ("Game files RU (text)", "DirectX RU (directx)",
                      "Check files RU ({app}\\check.exe)"):
            self.assertEqual(out.count(shown), 1, shown)
        self.assertNotIn("Main game files", out)
        self.assertIn("Showing Setup's entries for Russian; 5 entries for other languages are "
                      "hidden.", out)

    def test_switches_name_each_component_once(self):
        out = self.dry("--unattended", "--language", "russian")
        self.assertIn("/LANG=russian /COMPONENTS=text,directx /TASKS=desktopicon", out)
        ch = sc.load(self.setup)[1]
        args, _notes = ch.switches(ch.answer(language="russian"))
        self.assertIn("/COMPONENTS=text,directx", args)

    def test_card_rows_follow_the_language(self):
        ch = sc.load(self.setup)[1]
        rows = sc.window_rows(ch)
        keys = [r.key for r in rows if r.kind != "text"]
        self.assertEqual(len(keys), len(set(keys)))
        texts = [r.text for r in rows]
        self.assertIn("Main game files (text) (fixed)", texts)
        self.assertNotIn("Game files RU (text) (fixed)", texts)
        ru = [r.text for r in sc.window_rows(ch, sc.window_choice(ch, {"language": "russian"}))]
        self.assertIn("Game files RU (text) (fixed)", ru)
        self.assertIn("Showing Setup's entries for Russian; 5 entries for other languages are "
                      "hidden.", ru)


if __name__ == "__main__":
    unittest.main()
