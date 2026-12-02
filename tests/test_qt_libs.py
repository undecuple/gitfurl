import sys

import pytest

from gitfurl import app, doctor, qt

LOAD_ERROR = "cannot open shared object file: No such file or directory"


@pytest.mark.parametrize(
    ("problem", "expected"),
    [
        (f"PySide6.QtGui: libGL.so.1: {LOAD_ERROR}", "libGL.so.1"),
        (f"libexample-qt.so: {LOAD_ERROR}", "libexample-qt.so"),
        (f"PySide6.QtCore: /usr/lib/libexample.so.1.2: {LOAD_ERROR}", "libexample.so.1.2"),
        (f"PySide6.QtGui: example.so.1: {LOAD_ERROR}", None),
        ("PySide6.QtCore: libQt6Core.so.6: version `Qt_6.8' not found", None),
        ("PySide6 is not installed", None),
        ("", None),
    ],
)
def test_missing_library(problem, expected):
    assert qt.missing_library(problem) == expected


@pytest.mark.parametrize(
    ("library", "packages"),
    [
        ("libGL.so.1", "libgl1 and libegl1"),
        ("libEGL.so.1", "libgl1 and libegl1"),
        ("libxcb-cursor.so.0", "libxcb-cursor0 / xcb-util-cursor"),
        ("libxkbcommon.so.0", "libxkbcommon0 / libxkbcommon"),
        ("libfontconfig.so.1", "libfontconfig1 / fontconfig"),
    ],
)
def test_known_library_hint(library, packages):
    hint = qt.library_hint(library)
    assert hint.startswith(f"the system package that provides {library} (usually {packages}")


def test_unknown_library_hint():
    assert qt.library_hint("libexample.so.1") == "the system package that provides libexample.so.1"


@pytest.mark.parametrize("frozen", [False, True])
@pytest.mark.parametrize("library", ["libGL.so.1", "libexample.so.1"])
def test_doctor_missing_library(monkeypatch, frozen, library):
    problem = f"PySide6.QtGui: {library}: {LOAD_ERROR}"
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    monkeypatch.setattr(qt, "load_problem", lambda: problem)

    report = doctor.probe_pyside6()

    assert report == doctor.ToolReport(
        "PySide6", None, None, f"{problem}; install {qt.library_hint(library)}"
    )
    assert "pip install" not in report.problem


@pytest.mark.parametrize(
    ("frozen", "hint"),
    [
        (False, "try pip install PySide6-Essentials"),
        (True, "PySide6 is part of this program; please report this problem"),
    ],
)
def test_doctor_missing_pyside6(monkeypatch, frozen, hint):
    if frozen:
        monkeypatch.setattr(sys, "frozen", True, raising=False)
    else:
        monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setattr(qt, "load_problem", lambda: "PySide6 is not installed")

    assert doctor.probe_pyside6().problem == f"PySide6 is not installed; {hint}"


def test_doctor_other_import_problem(monkeypatch):
    problem = "PySide6.QtCore: libQt6Core.so.6: version `Qt_6.8' not found"
    monkeypatch.setattr(qt, "load_problem", lambda: problem)

    assert doctor.probe_pyside6().problem == f"{problem}; try pip install PySide6-Essentials"


def test_booklet_fallback_names_missing_library(monkeypatch, capsys):
    library = "libxcb-cursor.so.0"
    problem = f"PySide6.QtGui: {library}: {LOAD_ERROR}"
    monkeypatch.setattr(qt, "load_problem", lambda: problem)
    monkeypatch.setattr(app, "open_classic", lambda: 7)

    assert app.open_booklet(named=False) == 7
    assert capsys.readouterr().err == (
        f"gitfurl: the booklet window could not load ({problem}; install "
        f"{qt.library_hint(library)}); opening the classic window.\n"
    )
