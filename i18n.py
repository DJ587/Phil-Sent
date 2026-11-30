"""The interface in English or Filipino (UI_SPEC.md "Language"; Settings).

Every string the user sees goes through Qt's translate (self.tr, QCoreApplication.translate).
In Filipino, a small QTranslator answers from app/resources/i18n/fil.json, a plain table of
English text to Filipino text; anything missing falls back to the English. No Qt tooling is
needed to build or ship it. tests/app/test_m5r2.py checks that every translatable string in the
program has a Filipino entry.

Saved files stay in English (column names, the About sheet), so a file analyzed in either
language reads the same to whoever opens it, and to the thesis."""
from __future__ import annotations

import json

from PySide6.QtCore import QCoreApplication, QTranslator

LANGUAGES = {"en": "English", "fil": "Filipino"}
_installed = None


def N_(text: str) -> str:
    """Marks a string for translation where it is stored first and translated when shown."""
    return text


def table_path(lang: str):
    from app.theme.theme import resource_dir
    return resource_dir() / "i18n" / f"{lang}.json"


def load_table(lang: str) -> dict:
    if lang == "en":
        return {}
    try:
        data = json.loads(table_path(lang).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str) and v}


class JsonTranslator(QTranslator):
    def __init__(self, table: dict, parent=None):
        super().__init__(parent)
        self.table = table

    def translate(self, context, source_text, disambiguation=None, n=-1):
        # Qt takes an empty (not null) string as a translation, so a missing entry answers with
        # the English text itself rather than ""
        return self.table.get(source_text, source_text)

    def isEmpty(self):
        return not self.table


def install(app, lang: str):
    """Put the language in place before any window is built. Returns the translator or None."""
    global _installed
    if _installed is not None:
        app.removeTranslator(_installed)
        _installed = None
    table = load_table(lang)
    if not table:
        return None
    _installed = JsonTranslator(table, app)
    app.installTranslator(_installed)
    return _installed


def tr(text: str, context: str = "App") -> str:
    return QCoreApplication.translate(context, text)
