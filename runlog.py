"""The run log (UI_SPEC.md "Run log"): what the program did, one JSON line per event, under
%LOCALAPPDATA%\\<APP_NAME>\\logs\\. It records times, row counts, versions, file names and
failures with their technical detail. It never records the text of a comment, and it never
leaves the computer; Copy details puts an entry on the clipboard for the user to send.
Writing to the log never stops the program: a failure to write is ignored.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication

from app import constants as C
from app.paths import log_dir

LOG_FILE = "run_log.jsonl"
OLD_FILE = "run_log.1.jsonl"
MAX_BYTES = 1_000_000          # then the log starts a new file, keeping one older file

# event -> how it reads in the run log window (%name, %rows ... from the entry)
WORDS = {
    "started": "Program started",
    "model_ready": "Ready to analyze, with model %model_version",
    "model_failed": "Could not get ready to analyze",
    "model_replaced": "Started using a replacement model file",
    "model_restored": "Went back to the model that ships",
    "lists_changed": "Started using changed slang and emoji lists",
    "lists_restored": "Went back to the slang and emoji lists that ship",
    "file_opened": "Opened %file (%rows rows)",
    "file_refused": "Could not open %file",
    "analysis_finished": "Analyzed %rows comments from %file",
    "analysis_cancelled": "Cancelled the analysis of %file",
    "analysis_failed": "The analysis of %file stopped",
    "saved": "Saved %file",
    "save_failed": "Could not save %file",
    "error": "%title",
    "restarting": "Restarting to apply the new settings",
    "restart_failed": "Could not restart",
}


def path() -> Path:
    return log_dir() / LOG_FILE


def write(event: str, **fields) -> dict:
    entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event,
             "app_version": C.APP_VERSION, **fields}
    try:
        p = path()
        if p.exists() and p.stat().st_size > MAX_BYTES:
            p.replace(p.with_name(OLD_FILE))
        with open(p, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass
    return entry


def read(limit: int = 500) -> list[dict]:
    """The newest `limit` entries, newest first."""
    out = []
    for name in (LOG_FILE, OLD_FILE):
        try:
            lines = (log_dir() / name).read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict):
                out.append(e)
            if len(out) >= limit:
                return out
    return out


def summary(entry: dict) -> str:
    text = QCoreApplication.translate("RunLog", WORDS.get(entry.get("event"), str(entry.get("event"))))
    for k, v in entry.items():
        text = text.replace(f"%{k}", f"{v:,}" if isinstance(v, int) else str(v))
    return text


def details(entry: dict) -> str:
    """The text Copy details puts on the clipboard: every field, one per line, detail last."""
    lines = [f"{C.APP_DISPLAY_NAME} {entry.get('app_version', C.APP_VERSION)}",
             f"{entry.get('time', '')}  {summary(entry)}"]
    for k, v in entry.items():
        if k in ("time", "app_version", "detail"):
            continue
        lines.append(f"{k}: {json.dumps(v, ensure_ascii=False, default=str) if isinstance(v, (dict, list)) else v}")
    if entry.get("detail"):
        lines += ["", "Technical detail:", str(entry["detail"])]
    return "\n".join(lines)
