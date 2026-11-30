# Localization

The first-run guide is available in English, Spanish and Russian. The rest of the window is in English only.

- Help > Getting started / Language opens the guide again.
- Finish or Skip saves the chosen language and that the guide was seen, in `view.json` (see the [user guide](user-guide.md#menu-and-view-settings)). Closing the guide any other way saves nothing.

## Adding or changing text
The catalog is `src/gitfurl/i18n.py` (UTF-8).
- Each text has a stable key. Each row holds English, Spanish and Russian, in that order.
- Add a new key with its English text first. Put `None` where a translation is missing; English is then shown.
- Keep the keys and the named placeholders, such as `{page}` and `{total}`. Do not translate paths, command arguments or raw logs.

To print the keys and English texts for a translator:

```sh
PYTHONPATH=src python -c 'import json; from gitfurl.i18n import CATALOGS; print(json.dumps(CATALOGS["en"], ensure_ascii=False, indent=2))'
```

## Checking a change
- Run `PYTHONPATH=src python -m pytest -q tests/test_onboarding.py` and `ruff check .` with the versions CI pins.
- Look at the guide in all three languages, with larger text and a small window, under Xvfb and on a real display.
- A person who reads the language must review each translation.
- Before calling the whole window translated, its other texts must move into the catalog first.
