"""The columns appended to the user's table (UI_SPEC.md, "Output schema").

The original columns are kept, in their order, unchanged. Added columns never overwrite an
existing column: a colliding name gets a numeric suffix, and the caller tells the user.
"""
from __future__ import annotations

import pandas as pd

SENTIMENT_CODE = {"positive": 3, "negative": 1, "neutral": 2}
CONTRIB_COLUMNS = ("contrib_english", "contrib_filipino", "contrib_taglish")


def _free_name(name: str, taken: set) -> str:
    if name not in taken:
        return name
    i = 2
    while f"{name}_{i}" in taken:
        i += 1
    return f"{name}_{i}"


def needs_review(rec: dict, threshold: float | None) -> bool:
    """The record's own flag, or the user's threshold when one is set: confidence below it,
    or a comment that could not be analyzed (UI_SPEC.md)."""
    if threshold is None:
        return bool(rec["needs_review"])
    return rec["confidence"] is None or rec["confidence"] < threshold


DETAILS = ("label", "details")


def added_columns(detail: str = "label", technical: bool = False, corrections: bool = False) -> list[str]:
    """The names of the columns a save adds, in order, before any prefix or renaming."""
    names = ["sentiment_label"]
    if detail == "details":
        names += ["sentiment_code", "confidence", "language_guess", "needs_review"]
    if technical:
        names += ["strongest_contributor", *CONTRIB_COLUMNS]
    if detail == "details" or technical:
        names += ["schema_version", "model_version"]
    if corrections:
        names.append("label_changed_to")
    return names


def append_outputs(df: pd.DataFrame, records: list[dict], model_version: str,
                   schema_version: int, detail: str = "label", technical: bool = False,
                   prefix: str = "", threshold: float | None = None,
                   corrections: dict[int, str] | None = None) -> tuple[pd.DataFrame, dict]:
    """Returns the new table and {intended name: actual name} for renamed columns.

    `detail` "label" (the default) adds only sentiment_label; "details" adds the code,
    confidence, language, needs_review and the versions; `technical` (advanced mode) adds the
    strongest contributor and the signed contributions. `corrections` maps a row to the label
    the user chose; label_changed_to appears only when there is at least one."""
    assert len(records) == len(df), "one record per row"
    assert detail in DETAILS, detail
    every = {
        "sentiment_label": lambda: [r["sentiment"] or "" for r in records],
        "sentiment_code": lambda: [SENTIMENT_CODE.get(r["sentiment"], "") for r in records],
        "confidence": lambda: ["" if r["confidence"] is None else r["confidence"] for r in records],
        "language_guess": lambda: [r["language_guess"] or "" for r in records],
        "needs_review": lambda: [needs_review(r, threshold) for r in records],
        "strongest_contributor": lambda: [r["strongest_contributor"] or "" for r in records],
        **{c: (lambda c=c: ["" if r[c] is None else r[c] for r in records]) for c in CONTRIB_COLUMNS},
        "schema_version": lambda: [schema_version] * len(records),
        "model_version": lambda: [model_version] * len(records),
    }
    cols = {name: every[name]() for name in added_columns(detail, technical) }
    if corrections:
        cols["label_changed_to"] = [corrections.get(i, "") for i in range(len(records))]

    out = df.copy()
    taken, renamed = set(out.columns), {}
    for name, values in cols.items():
        want = f"{prefix}{name}"
        actual = _free_name(want, taken)
        if actual != want:
            renamed[want] = actual
        out[actual] = values
        taken.add(actual)
    return out, renamed
