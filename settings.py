"""Small persistent state under %LOCALAPPDATA%\\<APP_NAME>\\ (never the install folder): the
program's settings and the recent-files list. All state is files (CLAUDE.md: no database).

Settings (settings.json):
  theme            "dark" (the default), "light" or "system" (follow Windows)
  remember_recent  whether files opened are listed on the Welcome screen
  output_detail    what a saved file gets: "label" (the sentiment label only, the default) or
                   "details" (also confidence, language, needs review and versions)
  advanced         advanced mode: Model information, the slang and emoji lists, technical
                   columns and technical details (off by default)
  model_path       a replacement model file chosen in Model information, or null
  text_size        "normal", "large" or "larger", times Windows' own text size
  language         "en" (English) or "fil" (Filipino)
  tour_done        the first-run tour was finished or skipped
  window_geometry  the window's size and place, to reopen as it was left
  last_folder      where the last file was opened from, for the next Open dialog
  columns          {header fingerprint: column}: the comments column chosen for files with
                   the same columns, proposed again next time
  rows_per_s       how fast this computer analyzed comments, for the time estimate
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from app.paths import user_data_dir

MAX_RECENT = 8
DEFAULTS = {"theme": "dark", "remember_recent": True, "output_detail": "label",
            "advanced": False, "model_path": None, "text_size": "normal", "language": "en",
            "tour_done": False, "window_geometry": None, "last_folder": None, "columns": {},
            "rows_per_s": None}
MAX_COLUMNS = 50


def headers_key(columns) -> str:
    import hashlib
    return hashlib.md5(json.dumps([str(c) for c in columns]).encode()).hexdigest()[:12]


def remembered_column(columns):
    col = (get("columns") or {}).get(headers_key(columns))
    return col if col in [str(c) for c in columns] else None


def remember_column(columns, column) -> None:
    cols = dict(get("columns") or {})
    cols.pop(headers_key(columns), None)
    cols[headers_key(columns)] = str(column)
    put("columns", dict(list(cols.items())[-MAX_COLUMNS:]))


def _settings_file() -> Path:
    return user_data_dir() / "settings.json"


def _all() -> dict:
    try:
        s = json.loads(_settings_file().read_text(encoding="utf-8"))
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def get(key: str):
    return _all().get(key, DEFAULTS.get(key))


def put(key: str, value) -> None:
    s = _all()
    s[key] = value
    try:
        _settings_file().write_text(json.dumps(s, indent=1), encoding="utf-8")
    except OSError:
        pass


def _file() -> Path:
    return user_data_dir() / "recent.json"


def recent_files() -> list[dict]:
    try:
        items = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [i for i in items if isinstance(i, dict) and "path" in i][:MAX_RECENT]


def add_recent(path: str | Path) -> None:
    if not get("remember_recent"):
        return
    p = str(Path(path).resolve())
    items = [i for i in recent_files() if i["path"] != p]
    items.insert(0, {"path": p, "opened": time.time()})
    _file().write_text(json.dumps(items[:MAX_RECENT], indent=1), encoding="utf-8")


def clear_recent() -> None:
    try:
        _file().unlink()
    except OSError:
        pass
