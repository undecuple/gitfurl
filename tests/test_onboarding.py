"""The language catalog and its view setting. The first-run guide is gone; the language is a
row in Settings, and older view.json files that still hold the guide's keys load."""
import json
from string import Formatter

from gitfurl import viewprefs
from gitfurl.i18n import CATALOGS, LANGUAGES, tr


def fields(message):
    return {name for _, name, _, _ in Formatter().parse(message) if name is not None}


def test_catalogs_and_placeholders():
    assert set(LANGUAGES) == {"en", "es", "ru"}
    for catalog in CATALOGS.values():
        assert set(catalog) == set(CATALOGS["en"])
        for key, value in catalog.items():
            assert value and fields(value) == fields(CATALOGS["en"][key])
    assert tr("unknown", "language") == tr("en", "language")
    assert tr("es", "missing-key") == "missing-key"


def test_preferences(tmp_path):
    path = tmp_path / "view.json"
    prefs = viewprefs.ViewPrefs(language="ru", reduced_motion=True)
    assert viewprefs.save(prefs, path) is None
    assert viewprefs.load(path) == prefs
    assert viewprefs.clean({"language": []}) == viewprefs.ViewPrefs()
    assert viewprefs.clean({"language": "es"}).language == "es"


def test_old_view_file_with_guide_keys_still_loads(tmp_path):
    path = tmp_path / "view.json"
    path.write_text(json.dumps({"text_size": "larger", "language": "es", "tutorial_seen": True,
                                "guided": True, "unknown": 3}), encoding="utf-8")
    prefs = viewprefs.load(path)
    assert prefs == viewprefs.ViewPrefs(text_size="larger", language="es")
    assert viewprefs.save(prefs, path) is None
    written = json.loads(path.read_text(encoding="utf-8"))
    assert "guided" not in written and "tutorial_seen" not in written
