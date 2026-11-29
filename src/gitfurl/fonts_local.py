"""Use packaged open fonts in the GUI process only (Linux Fontconfig/Xft)."""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent / "fonts"
FONT_FILES = ("Exo2.ttf", "OpenSans.ttf", "PressStart2P.ttf")
_registered = False


def register_fonts(directory=FONT_DIR):
    """Register exact bundled paths before Tk starts; fall back if unavailable.

    The Fontconfig application font set is process-local. Do not install files
    in HOME or system font directories, alter the environment, or use a network.
    """
    global _registered
    if _registered:
        return True
    if not sys.platform.startswith("linux"):
        return False
    paths = [directory / name for name in FONT_FILES]
    if not all(path.is_file() for path in paths):
        return False
    try:
        fc = ctypes.CDLL("libfontconfig.so.1")
        fc.FcConfigGetCurrent.argtypes = []
        fc.FcConfigGetCurrent.restype = ctypes.c_void_p
        fc.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        fc.FcConfigAppFontAddFile.restype = ctypes.c_int
        config = fc.FcConfigGetCurrent()
        if not config:
            return False
        results = [fc.FcConfigAppFontAddFile(config, os.fsencode(path)) for path in paths]
        _registered = all(results)
    except (OSError, AttributeError):
        return False
    return _registered
