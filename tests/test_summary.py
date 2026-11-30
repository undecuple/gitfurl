"""What happened (gitfurl.summary): one test per case, built from the recorded results."""
from pathlib import Path

from gitfurl import summary
from gitfurl.changes import ChangeReport
from gitfurl.extract import ExtractResult
from gitfurl.runner import ExecResult
from gitfurl.timeline import Timeline

DEST = Path("/home/u/.local/share/gitfurl/prefixes/demo/drive_c/Games/demo")
TARGET = "C:\\Games\\demo"


def wine_result(code=0, **kw):
    kw.setdefault("observation_measured", True)
    kw.setdefault("extraction_observed", True)
    return ExecResult(code, Path("run.log"), exit_status=code, **kw)


def no_internals(text):
    assert "drive_c" not in text and "/home/" not in text and "--" not in text, text


def test_short_place():
    assert summary.short_place("C:\\Games\\demo") == "Games/demo"
    assert summary.short_place("C:\\Apps\\Shelf\\My Game") == "Apps/Shelf/My Game"


def test_native_success():
    res = ExtractResult(DEST, files=5, bytes_written=3_100_000)
    got = summary.native(0, res, TARGET, "demo")
    assert got.tone == summary.OK and got.folder == DEST
    assert got.outcome == "The game files are unpacked: 5 files, all checksums OK."
    assert got.where == 'They are in Games/demo (prefix "demo").'
    assert "Setup was not run, so there are no shortcuts" in got.next
    assert len(got.lines()) == 3
    no_internals("\n".join(got.lines()))
    assert "Files written: 5 (3.1 MB)" in got.inventory[0]
    assert "Shortcuts (menu entries) written by gitfurl: 0" in got.inventory


def test_native_success_counts_the_setup_entries_from_the_timeline():
    tl = Timeline()
    tl.add("files", "Registry values written into user.reg: 3", "why")
    tl.add("files", "Menu entries written: 2", "why")
    got = summary.native(0, ExtractResult(DEST, files=1), TARGET, "demo", tl.entries())
    assert "gitfurl added 2 menu entries" in got.next
    assert "Registry values written by gitfurl: 3" in got.inventory


def test_crc_warning():
    res = ExtractResult(DEST, files=4, crc_errors=["data\\level3.pak", "music.pak"])
    got = summary.native(1, res, TARGET, "demo")
    assert got.tone == summary.WARN
    assert got.outcome.startswith("Unpacked, but 2 files may be damaged: level3.pak and "
                                  "music.pak did not match their checksums and were removed")
    assert "Keep files whose CRC-32 does not match" in got.next


def test_native_stopped_by_the_user():
    got = summary.native(130, ExtractResult(DEST, files=2, stopped=True), TARGET, "demo")
    assert got.tone == summary.WARN and got.outcome.startswith("You stopped")
    assert "kept in Games/demo" in got.where
    assert summary.native(130, None, TARGET, "demo").outcome.startswith("You stopped")


def test_native_nothing_written():
    got = summary.native(0, ExtractResult(DEST, files=0), TARGET, "demo")
    assert got.tone == summary.WARN and "wrote no files" in got.outcome


def test_native_not_run():
    got = summary.native(2, None, TARGET, "demo", message="ClamAV matched.\nmore")
    assert got.tone == summary.FAIL and got.outcome == "Nothing was unpacked. ClamAV matched."


def test_wine_success():
    got = summary.wine(wine_result(0), "demo")
    assert got.tone == summary.OK
    assert got.outcome == "Setup finished normally (exit code 0)."
    assert "installed" not in got.outcome  # an exit code is not proof of an installation
    assert got.where == 'Setup chose the folder inside prefix "demo".'
    got = summary.wine(wine_result(0), "demo", target=TARGET)
    assert "Games/demo" in got.where
    no_internals("\n".join(got.lines()))


def test_setup_exited_non_zero():
    got = summary.wine(wine_result(2), "demo")
    assert got.tone == summary.FAIL
    assert got.outcome == "Setup stopped with an error (exit code 2)."
    assert "support report" in got.next


def test_allocation_noise_is_harmless_only_after_exit_zero():
    ok = summary.wine(wine_result(0, wine_allocation_failures=14), "demo")
    assert ok.tone == summary.OK
    assert "14 memory-allocation messages" in ok.outcome and "harmless" in ok.outcome
    bad = summary.wine(wine_result(1, wine_allocation_failures=14), "demo")
    assert bad.tone == summary.FAIL and "harmless" not in bad.outcome
    assert "may be the cause" in bad.outcome and " was the cause" not in bad.outcome
    assert "proton" in bad.next


def test_wine_stopped_by_the_user():
    got = summary.wine(wine_result(1), "demo", cancelled=True)
    assert got.tone == summary.WARN and got.outcome == "You stopped Setup before it finished."


def test_nothing_observed():
    got = summary.wine(wine_result(0, extraction_observed=False), "demo")
    assert got.tone == summary.WARN
    assert "saw no files being written" in got.outcome
    assert "missed" in got.next
    # not measured: nothing is claimed either way
    got = summary.wine(wine_result(0, observation_measured=False, extraction_observed=False),
                       "demo")
    assert "saw no files" not in got.outcome


def test_crash_is_mentioned():
    got = summary.wine(wine_result(0, crash_seen_s=12.0), "demo")
    assert got.tone == summary.WARN and "crash handler" in got.outcome


def test_wine_inventory():
    changes = ChangeReport(prefix_new=["a", "b"], keys_new=["k"])
    got = summary.wine(wine_result(0), "demo", changes=changes)
    assert got.inventory == ["New in the prefix: 2 files, 1 registry key"]
    assert "not counted" in summary.wine(wine_result(0), "demo").inventory[0]


def test_a_plain_result_says_only_the_exit_code():
    got = summary.wine((0, Path("run.log"), None), "demo")
    assert got.outcome == "Setup finished normally (exit code 0)."
    assert summary.wine((3, Path("run.log")), "demo").outcome.endswith("(exit code 3).")


def test_open_folder_starts_only_xdg_open_on_a_real_folder(tmp_path, monkeypatch):
    from unittest import mock

    gui = __import__("pytest").importorskip("gitfurl.gui")
    link = tmp_path / "link"
    link.symlink_to(tmp_path)
    monkeypatch.setattr(gui.shutil, "which", lambda name: "/usr/bin/" + name)
    with mock.patch("subprocess.Popen") as popen:
        assert "not there" in gui.open_folder(tmp_path / "missing")
        assert "not there" in gui.open_folder(link)
        assert gui.open_folder(tmp_path) is None
    popen.assert_called_once()
    args, kwargs = popen.call_args
    assert args[0] == ["/usr/bin/xdg-open", str(tmp_path)]
    assert kwargs["start_new_session"] and not kwargs.get("shell")


def test_open_folder_passes_an_absolute_path(tmp_path, monkeypatch):
    from unittest import mock

    gui = __import__("pytest").importorskip("gitfurl.gui")
    (tmp_path / "-n").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(gui.shutil, "which", lambda name: "/usr/bin/" + name)
    with mock.patch("subprocess.Popen") as popen:
        assert gui.open_folder("-n") is None
    assert popen.call_args[0][0] == ["/usr/bin/xdg-open", str(tmp_path / "-n")]
