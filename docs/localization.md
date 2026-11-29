# Localization

The getting-started guide currently supports English, Spanish and Russian.
The main application remains in English. Help → Getting started / Language
opens the guide again; Finish or Skip saves the selected language and dismissal
in the existing local view preferences. Closing the guide without either action
does not change preferences.

The UTF-8 catalog is `src/gitfurl/i18n.py`. Stable keys identify UI strings;
each row contains English, Spanish and Russian in that order. Add new keys
with English text first; put `None` in missing translations to use English.
To extract keys and English messages for translation:

```sh
PYTHONPATH=src python -c 'import json; from gitfurl.i18n import CATALOGS; print(json.dumps(CATALOGS["en"], ensure_ascii=False, indent=2))'
```

Update translated rows without changing keys or named placeholders such as
`{page}` and `{total}`. Do not translate paths, command arguments or raw logs.
Run `PYTHONPATH=src python -m pytest -q tests/test_onboarding.py` and
`ruff check .` with the CI-pinned versions. Review the guide under Xvfb and on a
real display with all three languages, enlarged fonts and small windows.
Translation correctness requires human review; additional main-window strings
must be migrated before claiming full localization.
