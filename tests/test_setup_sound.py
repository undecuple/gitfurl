"""Setup's sound: muted by default for every Setup run under Wine or Proton (Wine's audio
drivers off for that run only), allowed with --setup-sound or the window's switch. Never for
wineboot, a shortcut or a start command. Fakes and synthetic installers only; nothing runs."""

import unittest
from pathlib import Path
from unittest import mock

try:
    from test_route import Base, lzma_blocks, no_process, run_cli
except ImportError:  # python -m unittest tests.test_setup_sound
    from tests.test_route import Base, lzma_blocks, no_process, run_cli

from gitfurl import installprefs, runner
from gitfurl.prefixes import (
    AUDIO_DRIVERS_OFF,
    MENU_BUILDER_OFF,
    SOUND_LINE,
    merge_dll_overrides,
    setup_env,
    with_wineboot_env,
)
from gitfurl.qt import model
from gitfurl.setup_entries import shortcut_text

DRIVERS = ("winealsa.drv", "winepulse.drv", "wineoss.drv", "winecoreaudio.drv")


class EnvTests(unittest.TestCase):
    def test_muted_and_unmuted(self):
        muted = setup_env({"WINEPREFIX": "/p"}, True)["WINEDLLOVERRIDES"]
        self.assertEqual(muted, f"{MENU_BUILDER_OFF};{AUDIO_DRIVERS_OFF}")
        for dll in DRIVERS:
            self.assertIn(dll, muted)
        self.assertEqual(setup_env({"WINEPREFIX": "/p"}, False)["WINEDLLOVERRIDES"],
                         MENU_BUILDER_OFF)

    def test_merged_with_an_existing_override(self):
        env = {"WINEDLLOVERRIDES": "d3d9=n,b;winepulse.drv=b"}
        out = setup_env(env, True)["WINEDLLOVERRIDES"]
        # what was there is kept in its order; winepulse's other mode gives way to ours
        self.assertEqual(out, f"d3d9=n,b;{MENU_BUILDER_OFF};{AUDIO_DRIVERS_OFF}")
        self.assertEqual(merge_dll_overrides(out, AUDIO_DRIVERS_OFF), out)  # idempotent
        self.assertEqual(env, {"WINEDLLOVERRIDES": "d3d9=n,b;winepulse.drv=b"})  # unchanged


class PlanTests(Base):
    def plan(self, **kw):
        return runner.build_plan(self.setup, "p1", self.env, **kw)

    def test_plan_keeps_its_env_and_the_setup_run_gets_the_drivers_off(self):
        plan = self.plan(mute_setup=True)
        self.assertEqual(plan.env_overrides["WINEDLLOVERRIDES"], MENU_BUILDER_OFF)
        self.assertIn(AUDIO_DRIVERS_OFF, plan.setup_overrides()["WINEDLLOVERRIDES"])
        self.assertNotIn(AUDIO_DRIVERS_OFF,
                         self.plan(mute_setup=False).setup_overrides()["WINEDLLOVERRIDES"])
        self.assertFalse(self.plan().mute_setup)  # the library default; callers set it

    def test_wineboot_never_gets_it(self):
        plan = self.plan(mute_setup=True)
        boot = with_wineboot_env({k: v for k, v in plan.env_overrides.items()
                                  if k != "WINEPREFIX"}, plan.runtime, plan.wine_addons)
        self.assertNotIn("winealsa", boot["WINEDLLOVERRIDES"])

    def test_execute_passes_it_to_setup_only(self):
        self.make_prefix()
        seen = {}

        class Done(Exception):
            pass

        def fake_child_env(base, overrides):
            seen.update(overrides)
            raise Done

        plan = self.plan(mute_setup=True)
        with mock.patch.object(runner, "build_child_env", fake_child_env), \
                self.assertRaises(Done):
            runner.execute(plan, "/nonexistent/wine", self.env)
        self.assertIn(AUDIO_DRIVERS_OFF, seen["WINEDLLOVERRIDES"])
        seen.clear()
        with mock.patch.object(runner, "build_child_env", fake_child_env), \
                self.assertRaises(Done):
            runner.execute(self.plan(mute_setup=False), "/nonexistent/wine", self.env)
        self.assertEqual(seen["WINEDLLOVERRIDES"], MENU_BUILDER_OFF)

    def test_proton_gets_it_too(self):
        proton = self.base / "proton-dir"
        proton.mkdir()
        (proton / "proton").write_text("")
        plan = self.plan(runtime="proton", proton_path=str(proton), mute_setup=True)
        self.assertIn(AUDIO_DRIVERS_OFF, plan.setup_overrides()["WINEDLLOVERRIDES"])

    def test_no_shortcut_gets_it(self):
        text = shortcut_text("Game", Path("/p"), "p1", "C:\\Games\\game.exe", [], None)
        self.assertIn(f"WINEDLLOVERRIDES={MENU_BUILDER_OFF} ", text)  # the menu builder only
        self.assertNotIn("winealsa", text)


class CliTests(Base):
    def test_dry_run_muted_by_default(self):
        self.make_prefix()
        with no_process():
            code, out, _ = run_cli("install", str(self.setup), "--prefix", "p1", "--dry-run",
                                   "--route", "wine", "--no-memory-limit")
        self.assertEqual(code, 0)
        self.assertIn(f"sound:       {SOUND_LINE}", out)
        self.assertIn(f"WINEDLLOVERRIDES={MENU_BUILDER_OFF};{AUDIO_DRIVERS_OFF}", out)

    def test_setup_sound_allows_it(self):
        self.make_prefix()
        with no_process():
            code, out, _ = run_cli("install", str(self.setup), "--prefix", "p1", "--dry-run",
                                   "--route", "wine", "--no-memory-limit", "--setup-sound")
        self.assertEqual(code, 0)
        self.assertNotIn(SOUND_LINE, out)
        self.assertNotIn("winealsa", out)

    def test_not_a_setup_only_option(self):
        # --setup-sound does not make the automatic route Wine/Proton
        self.arc("NAME-01.bin", lzma_blocks())
        self.make_prefix()
        with no_process():
            code, out, _ = run_cli("install", str(self.setup), "--prefix", "p1", "--dry-run",
                                   "--setup-sound", "--no-memory-limit")
        self.assertEqual(code, 0)
        self.assertIn("route: native", out)
        self.assertIn("--setup-sound does not apply to the native route", out)


class PrefsTests(unittest.TestCase):
    def test_default_on_and_kept_by_clean(self):
        self.assertTrue(installprefs.InstallPrefs().mute_setup)
        self.assertTrue(installprefs.clean({}).mute_setup)
        self.assertFalse(installprefs.clean({"mute_setup": False}).mute_setup)
        self.assertTrue(installprefs.clean({"mute_setup": "no"}).mute_setup)  # not a bool

    def test_saved_and_loaded(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "install-defaults.json"
            self.assertIsNone(installprefs.save(installprefs.InstallPrefs(mute_setup=False),
                                                path))
            self.assertFalse(installprefs.load(path).mute_setup)


class WindowPlanTests(Base):
    def test_window_plan_has_the_line_and_the_switch_turns_it_off(self):
        self.make_prefix()
        opts = model.Options(setup_instead=True, memory_limit=False, existing_prefix="p1")
        self.assertTrue(opts.mute_setup)
        page = model.prepare(str(self.setup), opts, which=lambda n: f"/nonexistent/{n}")
        plan, _staging, text = model.wine_plan(page, opts, None)
        self.assertTrue(plan.mute_setup)
        self.assertIn(SOUND_LINE, text)
        opts.mute_setup = False
        plan, _staging, text = model.wine_plan(page, opts, None)
        self.assertFalse(plan.mute_setup)
        self.assertNotIn(SOUND_LINE, text)


if __name__ == "__main__":
    unittest.main()
