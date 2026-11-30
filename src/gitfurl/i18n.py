"""Stable keys for the few translated window strings, with English fallback."""
from __future__ import annotations

LANGUAGES = {"en": "English", "es": "Español", "ru": "Русский"}

# Each row is English, Spanish, Russian.
_ROWS = {
    "language": ("Language", "Idioma", "Язык"),
    "language_note": (
        "Saved for the next start. The rest of the window is in English for now.",
        "Se guarda para el próximo inicio. El resto de la ventana está en inglés por ahora.",
        "Сохраняется до следующего запуска. Остальная часть окна пока на английском."),
}

CATALOGS = {
    language: {key: row[i] for key, row in _ROWS.items()}
    for i, language in enumerate(LANGUAGES)
}


def tr(language: str, key: str, **values) -> str:
    """Look up a translated string, falling back to English for missing entries."""
    message = CATALOGS.get(language, {}).get(key, CATALOGS["en"].get(key, key))
    return message.format(**values)
