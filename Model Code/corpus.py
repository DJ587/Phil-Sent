"""
corpus.py
=========
Loads the annotated corpus for training, benchmarking and experiments.
Training side only: the desktop app never imports this file.

The only training source is reviews_dataset_CORRECTED.xlsx, sheet "Annotated"
(columns Review / Language / Sentiment; see DATASET.md). Rows labelled
NonLanguage are excluded (D-17).

Paths default to locations relative to this file, so every script runs the
same way whatever the current directory is.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

from moe_core import group_split, split_key

HERE = Path(__file__).resolve().parent
DEFAULT_DATA = HERE.parent / "reviews_dataset_CORRECTED.xlsx"
DEFAULT_SHEET = "Annotated"
DEFAULT_EMOJI_SLOTS = HERE / "emoji_slots.json"
DEFAULT_SLANG_SLOTS = HERE / "slang_slots.json"

LANG_MAP = {"english": "english", "en": "english", "eng": "english",
            "filipino": "filipino", "fil": "filipino", "tl": "filipino", "tagalog": "filipino",
            "taglish": "taglish"}
SENT_MAP = {"negative": "negative", "neg": "negative", "1": "negative",
            "neutral": "neutral", "neu": "neutral", "2": "neutral",
            "positive": "positive", "pos": "positive", "3": "positive"}


def load_corpus(path: str | Path | None = None, sheet: str = DEFAULT_SHEET,
                text_col: str = "Review", sent_col: str = "Sentiment",
                lang_col: str = "Language", keep_nonlanguage: bool = False,
                verbose: bool = True) -> pd.DataFrame:
    """Return a frame with columns text / sentiment / language, labels
    lower-cased and mapped to the canonical names. Rows whose sentiment or
    language does not map (NonLanguage, blanks) are dropped.

    Not deduplicated: dedup happens on NORMALISED text, which each caller
    computes with moe_core.normalize before splitting.

    keep_nonlanguage keeps the NonLanguage rows (language = "nonlanguage"),
    only for the experiment that tests adding them back (D-17).
    """
    path = Path(path) if path else DEFAULT_DATA
    if not path.exists():
        raise SystemExit(f"Dataset not found: {path}\n"
                         f"Pass --data, or place reviews_dataset_CORRECTED.xlsx at {DEFAULT_DATA}")

    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm", ".xls"):
        df = pd.read_excel(path, sheet_name=sheet, keep_default_na=False)
    elif suffix == ".csv":
        df = pd.read_csv(path, encoding="utf-8-sig", keep_default_na=False)
    else:
        raise SystemExit(f"Unsupported dataset type '{suffix}'. Use .xlsx or .csv.")

    missing = {text_col, sent_col, lang_col} - set(df.columns)
    if missing:
        raise SystemExit(f"Missing columns in {path.name}: {sorted(missing)}. "
                         f"Found: {list(df.columns)}")

    df = df[[text_col, sent_col, lang_col]].rename(
        columns={text_col: "text", sent_col: "sentiment", lang_col: "language"})
    lang_map = {**LANG_MAP, "nonlanguage": "nonlanguage"} if keep_nonlanguage else LANG_MAP
    df["text"] = df["text"].astype(str)
    df["sentiment"] = df["sentiment"].astype(str).str.strip().str.lower().map(SENT_MAP)
    df["language"] = df["language"].astype(str).str.strip().str.lower().map(lang_map)

    n0 = len(df)
    bad_sent = int(df["sentiment"].isna().sum())
    bad_lang = int(df["language"].isna().sum())
    df = df.dropna(subset=["sentiment", "language"])
    blank = int((df["text"].str.strip() == "").sum())
    df = df[df["text"].str.strip() != ""]
    if verbose:
        source = path.name if suffix == ".csv" else f"{path.name} [{sheet}]"
        print(f"Loaded {n0} rows from {source} | unmapped sentiment: {bad_sent} | "
              f"excluded language (NonLanguage/other): {bad_lang} | blank text: {blank} | "
              f"kept: {len(df)}")
    return df.reset_index(drop=True)


def add_split_key(df: pd.DataFrame) -> pd.DataFrame:
    """Add the raw-text split key (D-19). No rows are dropped: rows sharing a
    key are kept and grouped onto one side of every split instead."""
    return df.assign(key=df["text"].map(split_key)).reset_index(drop=True)


def split_three_way(df: pd.DataFrame, seed: int = 42):
    """60% experts / 20% gate / 20% test, grouped by split key and stratified
    on sentiment x language. The ONE split: train_moe.py, bench.py and every
    experiment use it, so their fingerprints match. (The 80/20 split_two_way
    was removed in Phase A: its test side overlapped this test split, D-22.)"""
    df = df.assign(_strat=df["sentiment"] + "_" + df["language"])
    tr, rest = group_split(df, "key", "_strat", 0.4, seed)
    gate, test = group_split(rest, "key", "_strat", 0.5, seed)
    f = lambda d: d.drop(columns="_strat").reset_index(drop=True)
    return f(tr), f(gate), f(test)


def _h(s: str) -> str:
    return hashlib.md5(s.encode()).hexdigest()[:12]


def split_fingerprint(keys) -> str:
    """12-character fingerprint of a test split, from its split keys. Quote it
    beside any number; numbers with different fingerprints are not comparable."""
    return _h("".join(sorted(keys)))


def lexicon_hash(lexicon: dict) -> str:
    """12-character hash of a loaded lexicon (slang or emoji). Part of every
    result: changing a lexicon changes lexicon-defined subsets (STATS_POLICY 2)."""
    return _h(json.dumps(lexicon, sort_keys=True))
