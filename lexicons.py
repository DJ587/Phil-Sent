"""The user's slang and emoji lists (PHASE_C.md M4; UI_SPEC.md "Slang and emoji lists").

Edits change the program's labels relative to the evaluated model, so they are kept apart from
the installation, under %LOCALAPPDATA%\\<APP_NAME>\\lists\\, in the same JSON form as the training
files (Model Code/slang_slots.json and emoji_slots.json), so a list made here can be fed back to
training as it is. A state file records which model file the lists were made for; lists made
for another file are not applied, and the user is told. Applying them is the loader's job
(model_loader.with_lists): this module only stores and reads files.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from app.errors import ProgramError
from app.paths import user_data_dir

SLANG_FILE = "slang_slots.json"
EMOJI_FILE = "emoji_slots.json"
STATE_FILE = "state.json"


class ListError(ProgramError):
    """A list file that cannot be read or kept (catalogue keys lists.*)."""


def lists_dir(create: bool = True) -> Path:
    d = user_data_dir(create) / "lists"
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def _atomic_json(path: Path, data) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".saving-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def state() -> dict | None:
    try:
        s = json.loads((lists_dir() / STATE_FILE).read_text(encoding="utf-8"))
        return s if isinstance(s, dict) else None
    except (OSError, ValueError):
        return None


def stored_paths(model_sha256: str) -> tuple[Path | None, Path | None, bool]:
    """(slang file, emoji file, made_for_another_model) for the model file with this SHA-256.
    A list is used only if it was saved for this very file."""
    s = state()
    d = lists_dir()
    if not s:
        return None, None, False
    if s.get("for_model_sha256") != model_sha256:
        return None, None, True
    slang = d / SLANG_FILE if s.get("slang") and (d / SLANG_FILE).is_file() else None
    emoji = d / EMOJI_FILE if s.get("emoji") and (d / EMOJI_FILE).is_file() else None
    return slang, emoji, False


def save(model_sha256: str, slang: dict | None, emoji: dict | None) -> None:
    """Keep the user's lists for this model file. None means "as shipped": that file is removed,
    so only lists that differ from the shipped ones are ever stored."""
    try:
        d = lists_dir()
        for name, data in ((SLANG_FILE, slang), (EMOJI_FILE, emoji)):
            p = d / name
            if data is None:
                if p.exists():
                    p.unlink()
            else:
                _atomic_json(p, data)
        if slang is None and emoji is None:
            clear()
            return
        _atomic_json(d / STATE_FILE, {"for_model_sha256": model_sha256,
                                      "saved": time.strftime("%Y-%m-%d %H:%M:%S"),
                                      "slang": slang is not None, "emoji": emoji is not None})
    except OSError as e:
        raise ListError("lists.cannot_save", repr(e))


def clear() -> None:
    """Back to the lists that ship: remove every stored list."""
    d = lists_dir()
    for name in (SLANG_FILE, EMOJI_FILE, STATE_FILE):
        p = d / name
        if p.exists():
            p.unlink()


def read_list_file(path: str | Path, kind: str) -> dict:
    """Import: a JSON object of term -> target, as the training files are. Emoji entries whose
    target is null mean "no polarity" and are dropped, as moe_core drops them."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise ListError("lists.cannot_read", f"{path}: {e!r}")
    if not isinstance(data, dict) or not data or not all(isinstance(k, str) for k in data):
        raise ListError("lists.cannot_read", f"{path}: not an object of text keys")
    out = {k: v for k, v in data.items() if isinstance(v, str)} if kind == "emoji" else data
    if not all(isinstance(v, str) for v in out.values()) or not out:
        raise ListError("lists.cannot_read", f"{path}: every entry needs a text target")
    return out


def write_list_file(path: str | Path, data: dict) -> None:
    """Export, in the training files' form."""
    from app.fileio import FileError
    p = Path(path)
    try:
        _atomic_json(p, data)
    except PermissionError as e:
        raise FileError("save.locked", repr(e))
    except OSError as e:
        raise FileError("save.folder", repr(e))


def activate(base):
    """(active LoadedModel, notice) for a freshly loaded model file: the user's stored lists
    applied when they were made for this file; the notice says when they were not."""
    from app.model_loader import with_lists
    slang, emoji, other = stored_paths(base.sha256)
    from app.i18n import N_
    notice = (N_("Your changed lists were made for another model file, so the original lists are "
                 "in use.") if other else "")
    return with_lists(base, slang, emoji), notice
