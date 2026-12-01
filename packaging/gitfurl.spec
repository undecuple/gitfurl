# PyInstaller spec for the release program (.github/workflows/release.yml):
#   pyinstaller --noconfirm packaging/gitfurl.spec
# One Linux file with the Qt window (the default; PySide6 must be installed in the build
# environment, packaging/release-requirements.txt), the classic Tk window, the native decoder
# module when it was built (tools/build_codecs.sh), the fonts, the icon and the house pictures.
#
# Of Qt it keeps what gitfurl.qt imports (QtCore, QtGui, QtWidgets, QtSvg), the xcb platform
# plugin (and offscreen, for the release build's check), the plugins those need for input,
# SVG pictures and icons, and the libraries all of that links; the rest of PySide6 (Qml, Quick,
# WebEngine, Multimedia, 3D, Network and so on) is left out.
# -*- mode: python ; coding: utf-8 -*-
import importlib.util
import os
from pathlib import Path

from PyInstaller.depend.bindepend import get_imports

ROOT = Path(SPECPATH).resolve().parent
SRC = ROOT / "src"
PKG = SRC / "gitfurl"

QT_MODULES = {"QtCore", "QtGui", "QtWidgets", "QtSvg"}
QT_PLUGINS = {
    "platforms": {"libqxcb.so", "libqoffscreen.so"},
    "xcbglintegrations": None,  # None: every plugin of the kind
    "platforminputcontexts": None,  # compose and ibus keyboard input
    "imageformats": {"libqsvg.so"},
    "iconengines": {"libqsvgicon.so"},
}
QT_PLUGIN_DIR = ("PySide6", "Qt", "plugins")
QT_LIB_DIR = ("PySide6", "Qt", "lib")

spec = importlib.util.find_spec("PySide6")
qt_unused = []
if spec is not None and spec.submodule_search_locations:
    folder = Path(next(iter(spec.submodule_search_locations)))
    names = {p.name.split(".")[0] for p in folder.glob("Qt*.*so")}
    qt_unused = sorted(f"PySide6.{n}" for n in names - QT_MODULES)

a = Analysis(
    [str(PKG / "__main__.py")],
    pathex=[str(SRC)],
    binaries=[],
    datas=[
        (str(PKG / "icon.png"), "gitfurl"),
        (str(PKG / "fonts"), "gitfurl/fonts"),
        (str(PKG / "art"), "gitfurl/art"),
    ],
    hiddenimports=["tkinter", "gitfurl._codecs"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=qt_unused,
    noarchive=False,
    optimize=0,
)


def wanted_plugin(dest: str) -> bool:
    parts = Path(dest).parts
    if parts[:3] != QT_PLUGIN_DIR:
        return True
    keep = QT_PLUGINS.get(parts[3], set()) if len(parts) > 4 else set()
    return keep is None or parts[-1] in keep


binaries = [e for e in a.binaries if wanted_plugin(e[0])]
datas = [e for e in a.datas if wanted_plugin(e[0])]

# Qt's own libraries that nothing kept links (the dropped plugins pulled them in).
by_name = {Path(dest).name: src for dest, src, _ in binaries}
qt_libs = {Path(dest).name for dest, _, _ in binaries if Path(dest).parts[:3] == QT_LIB_DIR}
needed, todo = set(), [src for dest, src, _ in binaries if Path(dest).name not in qt_libs]
while todo:
    for name, _ in get_imports(todo.pop()):
        name = os.path.basename(name)
        if name in by_name and name not in needed:
            needed.add(name)
            todo.append(by_name[name])
binaries = [e for e in binaries if Path(e[0]).name not in qt_libs or Path(e[0]).name in needed]

# PyInstaller's links to moved libraries (SYMLINK entries; the source is the link's target,
# relative to its folder): keep only those whose target is still in the program.
kept = {os.path.normpath(e[0]) for e in binaries + datas if e[2] != "SYMLINK"}


def link_ok(entry) -> bool:
    dest, src, kind = entry
    return kind != "SYMLINK" or os.path.normpath(os.path.join(os.path.dirname(dest), src)) in kept


binaries = [e for e in binaries if link_ok(e)]
datas = [e for e in datas if link_ok(e)]

# A fixed order, so the same inputs give the same archive layout.
binaries.sort(key=lambda e: e[0])
datas.sort(key=lambda e: e[0])

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    binaries,
    datas,
    [],
    name="gitfurl",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
