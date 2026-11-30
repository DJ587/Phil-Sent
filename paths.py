"""Where things live. The application never writes to its installation directory: settings,
logs, user lexicons and autosaves go under %LOCALAPPDATA%\\<APP_NAME>\\ (PHASE_C.md 1)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from app import constants as C


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def source_root() -> Path:
    """The checkout this source runs from (development only)."""
    return Path(__file__).resolve().parent.parent


def default_bundle_path() -> Path:
    """The release bundle: inside the frozen application, or, from source, the checkout's
    moe_output/ (moe_output/ is gitignored, so a phase-c worktree falls back to the main
    checkout that holds it)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "model" / C.BUNDLE_FILENAME
    root = source_root()
    candidates = [root / "moe_output" / C.BUNDLE_FILENAME]
    if root.parent.name == ".worktrees":                 # <main>/.worktrees/<name>
        candidates.append(root.parent.parent / "moe_output" / C.BUNDLE_FILENAME)
    for c in candidates:
        if c.is_file():
            return c
    return candidates[-1]


def model_code_dir() -> Path | None:
    """Where moe_core.py lives when running from source. The frozen build bundles moe_core
    under the same module name the bundle was pickled with (PHASE_C.md 3.4)."""
    return None if is_frozen() else source_root() / "Model Code"


def user_data_dir(create: bool = True) -> Path:
    override = os.environ.get("SL_USER_DATA_DIR")      # tests and screenshots only
    if override:
        d = Path(override)
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        d = Path(base) / C.APP_NAME
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def log_dir(create: bool = True) -> Path:
    d = user_data_dir(create) / "logs"
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d
