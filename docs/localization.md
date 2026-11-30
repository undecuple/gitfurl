# Localization

The window is in English. Settings > Window has a **Language** row with English, Español and Русский.

- The choice is saved in `view.json` (see the [user guide](user-guide.md#menu-and-view-settings)). For now it translates only that row's own note.
- There is no first-run guide any more. A `view.json` written by an older version still loads; its `tutorial_seen` and `guided` keys are ignored and not written back.

## Adding or changing text
The catalog is `src/gitfurl/i18n.py` (UTF-8).
- Each text has a stable key. Each row holds English, Spanish and Russian, in that order.
- Add a new key with its English text first. Every row needs all three texts.
- Keep the keys and any named placeholders. Do not translate paths, command arguments or raw logs.

To print the keys and English texts for a translator:

```sh
PYTHONPATH=src python -c 'import json; from gitfurl.i18n import CATALOGS; print(json.dumps(CATALOGS["en"], ensure_ascii=False, indent=2))'
```

## Checking a change
- Run `PYTHONPATH=src python -m pytest -q tests/test_onboarding.py` and `ruff check .` with the versions CI pins.
- Look at the Language row in all three languages, with larger text and a small window, under Xvfb and on a real display.
- A person who reads the language must review each translation.
- Before calling the whole window translated, its other texts must move into the catalog first.
