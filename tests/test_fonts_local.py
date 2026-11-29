"""Bundled font files, notices and process-local registration."""
from unittest.mock import Mock, patch

from gitfurl import fonts_local


def test_packaged_fonts_and_licenses_exist():
    for name in fonts_local.FONT_FILES:
        font = fonts_local.FONT_DIR / name
        assert font.read_bytes()[:4] == b"\x00\x01\x00\x00"
        notice = font.with_name(font.stem + "-OFL.txt")
        assert "SIL OPEN FONT LICENSE" in notice.read_text(encoding="utf-8")


def test_registration_uses_only_packaged_paths():
    fc = Mock()
    fc.FcConfigGetCurrent.return_value = 1
    fc.FcConfigAppFontAddFile.return_value = 1
    with patch.object(fonts_local, "_registered", False), patch.object(
        fonts_local.sys, "platform", "linux"
    ), patch.object(fonts_local.ctypes, "CDLL", return_value=fc) as load:
        assert fonts_local.register_fonts()
        assert fonts_local.register_fonts()
        load.assert_called_once_with("libfontconfig.so.1")
        assert fc.FcConfigAppFontAddFile.call_count == len(fonts_local.FONT_FILES)
        for call, name in zip(fc.FcConfigAppFontAddFile.call_args_list,
                              fonts_local.FONT_FILES):
            assert call.args == (1, fonts_local.os.fsencode(fonts_local.FONT_DIR / name))


def test_missing_font_library_falls_back():
    with patch.object(fonts_local, "_registered", False), patch.object(
        fonts_local.sys, "platform", "linux"
    ), patch.object(fonts_local.ctypes, "CDLL", side_effect=OSError):
        assert not fonts_local.register_fonts()


def test_missing_files_fall_back(tmp_path):
    with patch.object(fonts_local, "_registered", False):
        assert not fonts_local.register_fonts(tmp_path)
