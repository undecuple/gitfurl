"""Onboarding translations, bounded navigation and view settings."""
from string import Formatter

from gitfurl import viewprefs
from gitfurl.i18n import CATALOGS, LANGUAGES, tr
from gitfurl.tutorial import PAGES, next_page


def fields(message):
    return {name for _, name, _, _ in Formatter().parse(message) if name is not None}


def test_catalogs_and_placeholders():
    assert set(LANGUAGES) == {"en", "es", "ru"}
    for catalog in CATALOGS.values():
        assert set(catalog) <= set(CATALOGS["en"])
        for key, value in catalog.items():
            assert fields(value) == fields(CATALOGS["en"][key])
    for language in LANGUAGES:
        for page in PAGES[1:]:
            assert tr(language, page + ".title")
            assert tr(language, page + ".body")
        assert "2" in tr(language, "page", page=2, total=6)
    assert tr("unknown", "next") == tr("en", "next")


def test_navigation():
    assert PAGES[0] == "language"
    assert next_page(0, -1) == 0
    assert next_page(0, 1) == 1
    assert next_page(len(PAGES) - 1, 1) == len(PAGES) - 1


def test_preferences(tmp_path):
    path = tmp_path / "view.json"
    assert not viewprefs.load(path).tutorial_seen
    prefs = viewprefs.ViewPrefs(language="ru", tutorial_seen=True, reduced_motion=True)
    assert viewprefs.save(prefs, path) is None
    assert viewprefs.load(path) == prefs
    assert viewprefs.clean({"language": [], "tutorial_seen": "yes"}) == viewprefs.ViewPrefs()
    assert viewprefs.clean({"language": "es"}).language == "es"


def test_guided_view_preference(tmp_path):
    path = tmp_path / "view.json"
    prefs = viewprefs.ViewPrefs(guided=True)
    assert viewprefs.save(prefs, path) is None
    assert viewprefs.load(path).guided
    assert not viewprefs.clean({"guided": "yes"}).guided
