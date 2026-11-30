"""planview.plan_sections: the approval's plan as labelled sections (no toolkit). The texts
are shaped like gitfurl's own plan texts, with synthetic names and paths."""

import unittest

from gitfurl import extract, planview
from gitfurl.planview import plan_sections, split_outside

NATIVE_SUMMARY = ("gitfurl unpacks the game files from setup.exe itself; Setup is not run.\n"
                  'Into Games/example-game in prefix "example-game" (Wine creates the prefix '
                  "first).")
NATIVE = """route: native (chosen by gitfurl). an Inno Setup installer; its payload is 2 FreeArc archives; gitfurl can unpack them itself; Setup is not run.
Setup is not run. Skipped: Setup's own files (for example its uninstaller and small extra files it holds itself), shortcuts, registry entries, redistributables it would run, and every step of its script. The archives are unpacked with their own folder layout into C:\\Games\\example-game; the script may have placed files elsewhere, picked only some archives, or done more after unpacking. If the program needs any of that, run again with the 'Run Setup instead (Wine/Proton route)' switch into a new prefix.
step 1: create the prefix /home/u/.local/share/gitfurl/prefixes/example-game with Wine: WINEDLLOVERRIDES='mscoree,mshtml=' /usr/bin/wine wineboot --init (with WINEPREFIX set; the override turns off dialogs); this is the only Wine step
step 2: unpack the archives with gitfurl's own reader (no Windows program runs):
  NATIVE EXTRACTION (FreeArc: storing, lzma): gitfurl reads the archives itself.
    This extracts files only. The installer is not run: no registry entries. The result may not work.
    archive: data-01.bin (476 bytes, 2 files)
    each archive's own folder layout is used; the installer's script may have placed files differently
step 3: list program candidates and redistributable installers found in the new folder (nothing is run)
One approval covers every step above.

route: native (chosen by gitfurl). an Inno Setup installer; its payload is 2 FreeArc archives; gitfurl can unpack them itself; Setup is not run.
A detection is a guess from a few bytes, not a promise that anything can be extracted or installed.

Only unpack installers you are authorised to use."""

WINE_SUMMARY = ('setup.exe runs under Wine; its own windows ask what to install.\n'
                'In prefix "example-game", created first.\n'
                "A Wine prefix is not a sandbox: Setup can reach files your user can reach.")
WINE = ("command:     wine '/home/u/Downloads/Example Game/setup.exe'\n"
        "prefix:      /home/u/.local/share/gitfurl/prefixes/example-game\n\n"
        "route: wine (chosen by you). you chose the Wine/Proton route; Setup runs and does all "
        "of its own steps.\n\n" + planview.STALL_PLAN_LINE + "\n\n" + planview.WARNING)


def by_kind(sections):
    return {s.kind: s for s in sections}


class PlanSectionsTests(unittest.TestCase):
    def test_native_sections_in_order(self):
        secs = plan_sections(NATIVE, NATIVE_SUMMARY, "Games/example-game", "example-game",
                             True, "wine")
        self.assertEqual([s.kind for s in secs], ["what", "where", "skipped", "check",
                                                  "details"])
        self.assertEqual([s.title for s in secs], ["What happens", "Where it goes", "Skipped",
                                                   "Check after", "Details"])
        k = by_kind(secs)
        self.assertEqual(k["what"].lines[:2], ("gitfurl unpacks the game files from setup.exe "
                                               "itself.", "Setup is not run."))
        self.assertIn("Create the prefix with Wine.", k["what"].lines)  # no path, no command
        self.assertIn("Unpack the archives with gitfurl's own reader.", k["what"].lines)
        self.assertEqual(k["where"].lines, ("Games/example-game",
                                            "prefix example-game (Wine creates it first)"))
        self.assertEqual(k["skipped"].lines, (
            "Setup's own files (for example its uninstaller and small extra files it holds "
            "itself).", "Shortcuts.", "Registry entries.", "Redistributables it would run.",
            "Every step of its script."))
        check = k["check"].lines
        self.assertTrue(check[0].startswith("The script may have placed files elsewhere"))
        self.assertEqual(sum("may have placed" in c for c in check), 1)
        self.assertIn("The result may not work.", check)
        self.assertIn("Only unpack installers you are authorised to use.", check)
        self.assertTrue(any(c.startswith("A detection is a guess") for c in check))

    def test_native_details_keep_the_technical_lines_once(self):
        k = by_kind(plan_sections(NATIVE, NATIVE_SUMMARY, "Games/example-game",
                                  "example-game", True))
        details = k["details"].lines
        self.assertEqual(sum(d.startswith("route: native") for d in details), 1)
        self.assertTrue(any("wineboot --init" in d for d in details))
        self.assertIn("    archive: data-01.bin (476 bytes, 2 files)", details)  # as it is
        self.assertFalse(any("Skipped:" in d for d in details))
        self.assertNotEqual(details[-1], "")

    def test_bullets_are_split_at_semicolons(self):
        k = by_kind(plan_sections(NATIVE, NATIVE_SUMMARY))
        for kind in ("what", "check", "skipped"):
            for line in k[kind].lines:
                self.assertNotIn("; ", line.split(" (")[0], line)
                self.assertTrue(line.endswith((".", "!", "?")), line)

    def test_wine_sections(self):
        secs = plan_sections(WINE, WINE_SUMMARY, "", "example-game", True, "proton")
        k = by_kind(secs)
        self.assertNotIn("skipped", k)
        self.assertEqual(k["what"].lines, ("setup.exe runs under Wine.",
                                           "Its own windows ask what to install."))
        self.assertEqual(k["where"].lines, ("prefix example-game (Proton creates it first)",))
        self.assertIn("A Wine prefix is not a sandbox: the installer can reach files your user "
                      "can reach.", k["check"].lines)
        self.assertIn("Only run installers you are authorised to use and have chosen to "
                      "trust.", k["check"].lines)
        self.assertTrue(k["details"].lines[0].startswith("command:"))
        self.assertIn(planview.STALL_PLAN_LINE, k["details"].lines)

    def test_existing_prefix_is_used_as_it_is(self):
        k = by_kind(plan_sections(WINE, WINE_SUMMARY, "", "old-game", False))
        self.assertEqual(k["where"].lines, ("prefix old-game (used as it is)",))

    def test_bad_crc_notes_go_to_check_after(self):
        warning = ("The archive's footer failed its CRC check (stored 00000001, computed "
                   "00000002). You chose to read it anyway; each file is still checked "
                   "against its own CRC, and a file that fails is KEPT "
                   "(--keep-bad-file-crc) and listed.")
        text = NATIVE.replace(
            "    archive: data-01.bin",
            f"    {extract.KEEP_BAD_CRC_WARNING}\n    warning: data-01.bin: {warning}\n"
            "    each file's CRC-32 is checked; a file that does not match is KEPT and listed "
            "with its stored and computed CRC-32 (--keep-bad-file-crc)\n"
            "    archive: data-01.bin")
        k = by_kind(plan_sections(text, NATIVE_SUMMARY))
        check = k["check"].lines
        self.assertTrue(any(c.startswith("Files whose CRC-32 does not match the archive are KEPT")
                            for c in check))
        self.assertTrue(any(c.startswith("Data-01.bin: The archive's footer failed its CRC")
                            or c.startswith("data-01.bin: The archive's footer failed")
                            for c in check))
        self.assertTrue(any("is KEPT and listed" in c for c in check))
        self.assertFalse(any("warning:" in d.lower() for d in k["details"].lines))

    def test_nothing_is_lost(self):
        """Every word of the text is in some section (the plan stays fully readable)."""
        for text, summary in ((NATIVE, NATIVE_SUMMARY), (WINE, WINE_SUMMARY)):
            shown = " ".join(" ".join(s.lines) for s in plan_sections(text, summary)).lower()
            for word in ("wineboot", "data-01.bin", "uninstaller", "redistributables",
                         "authorised"):
                if word in text.lower():
                    self.assertIn(word, shown)

    def test_split_outside_keeps_parentheses(self):
        self.assertEqual(split_outside("a (b; c); d", "; "), ["a (b; c)", "d"])
        self.assertEqual(split_outside("", "; "), [])


if __name__ == "__main__":
    unittest.main()
