"""The ONLY code that loads a model bundle (PHASE_C.md 3.2). Everything else in the
application receives a LoadedModel and calls model.predict_records(); no other module reaches
into the model's internals.

Steps, in order:
  1. resolve the bundle path (the development checkout, or the frozen application's folder);
  2. SHA-256 against the release constant; a mismatch on the DEFAULT bundle is a hard error;
  3. load, then verify meta: model_version, schema_version == 2, eval == "none" (development
     bundles refused), and the scikit-learn and emoji versions equal to the running ones;
  4. restore normalisation state the training harness sets, if and only if the parity test
     shows the bundle does not restore it itself (see NORMALISATION_STATE below);
  5. return the model and a small read-only description for the Model information dialog.

User-supplied replacement bundles skip step 2's constant but must pass step 3.

The slang and emoji lists (researcher feature, M4) are also applied here, and only here: the
user's lists go onto a COPY of the loaded model through the model's own load_slot_map() and
load_emoji_slots(), exactly as training applies them, and the file as loaded is never touched,
so "Restore the lists that ship" is always exact.
"""
from __future__ import annotations

import dataclasses
import functools
import hashlib
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from app import constants as C
from app.errors import ProgramError
from app.paths import default_bundle_path, model_code_dir

# Step 4. SoftGatedMoE._forward passes the bundle's own phrase list and emoji lexicon to
# normalize() explicitly, so in principle it needs no process-wide state. That is NOT
# assumed: the parity test (tests/app/run_parity.py) compares this loading path, which sets no
# process-wide state, bitwise against the training harness's path, which sets both
# (register_phrases, load_emoji_slots). Its result decides this constant, and its negative
# controls show the test would catch a lost phrase list or emoji lexicon.
NORMALISATION_STATE = "none needed: proven by the parity test"


class ModelLoadError(ProgramError):
    """A failure from the catalogue (app/errors.py, keys model.*): a plain-language message for
    the user, plus technical detail for the run log."""


@dataclass(frozen=True)
class LoadedModel:
    model: object
    path: Path
    sha256: str
    is_default: bool
    info: MappingProxyType
    timings: dict = field(default_factory=dict)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _import_moe_core():
    """moe_core must be importable under the module name the bundle was pickled with. The
    frozen build ships it under that name; from source it lives in Model Code/."""
    try:
        import moe_core
        return moe_core
    except ImportError:
        d = model_code_dir()
        if d is None or not (d / "moe_core.py").is_file():
            raise ModelLoadError("model.part_missing", f"moe_core is not importable (looked in {d})")
        sys.path.insert(0, str(d))
        import moe_core
        return moe_core


def load_model(path: str | Path | None = None) -> LoadedModel:
    is_default = path is None
    p = Path(path) if path is not None else default_bundle_path()
    if not p.is_file():
        if is_default:
            raise ModelLoadError("model.default_missing", f"not found: {p}")
        raise ModelLoadError("model.not_found", f"not found: {p}")

    t0 = time.perf_counter()
    sha = sha256_file(p)
    t_sha = time.perf_counter() - t0
    if is_default and sha != C.RELEASE_BUNDLE_SHA256:
        raise ModelLoadError("model.damaged",
                             f"SHA-256 {sha} at {p}; release {C.RELEASE_BUNDLE_SHA256}")

    moe_core = _import_moe_core()
    import emoji
    import joblib
    import sklearn

    t1 = time.perf_counter()
    try:
        model = joblib.load(p)
    except Exception as e:                                  # unpickling a foreign file
        raise ModelLoadError("model.not_a_model", f"{type(e).__name__}: {e}")
    t_load = time.perf_counter() - t1

    meta = dict(getattr(model, "meta", None) or {})
    problems = []
    if not isinstance(model, moe_core.SoftGatedMoE):
        problems.append(f"object is {type(model).__name__}, not SoftGatedMoE")
    if meta.get("schema_version") != C.RELEASE_SCHEMA_VERSION or \
            moe_core.RECORD_SCHEMA_VERSION != C.RELEASE_SCHEMA_VERSION:
        problems.append(f"record schema {meta.get('schema_version')}, needs {C.RELEASE_SCHEMA_VERSION}")
    if meta.get("eval") != "none":
        problems.append(f"eval={meta.get('eval')!r}: a development bundle, not a release build")
    if not meta.get("model_version"):
        problems.append("no model_version in meta")
    elif is_default and meta.get("model_version") != C.RELEASE_MODEL_VERSION:
        problems.append(f"model_version {meta.get('model_version')}, release {C.RELEASE_MODEL_VERSION}")
    if meta.get("sklearn_version") != sklearn.__version__:
        problems.append(f"trained with scikit-learn {meta.get('sklearn_version')}, "
                        f"running {sklearn.__version__}")
    if meta.get("emoji_version") != emoji.__version__:
        problems.append(f"trained with emoji {meta.get('emoji_version')}, running {emoji.__version__}")
    running_core = moe_core.core_hash()                      # "unavailable" in the frozen build
    if running_core != "unavailable" and meta.get("core_hash") != running_core:
        problems.append(f"trained with moe_core {meta.get('core_hash')}, running {running_core}")
    if problems:
        # the shipped file failing these checks means the installation is damaged
        raise ModelLoadError("model.damaged" if is_default else "model.mismatch", "; ".join(problems))

    info = MappingProxyType({
        "path": str(p), "sha256": sha, "is_default": is_default,
        "model_version": meta.get("model_version"), "created": meta.get("created"),
        "schema_version": meta.get("schema_version"), "core_hash": meta.get("core_hash"),
        "training_data": meta.get("training_data"), "fit_rows": meta.get("fit_rows"),
        "algorithms": dict(meta.get("algorithms") or {}),
        "review_threshold": float(getattr(model, "review_threshold", meta.get("review_threshold"))),
        "slang_lexicon_hash": meta.get("slang_lexicon_hash"),
        "emoji_lexicon_hash": meta.get("emoji_lexicon_hash"),
        "expected_performance": meta.get("expected_performance"),
        "artifact_heldout": meta.get("artifact_heldout"),
        "review_curve": meta.get("review_curve"),
        "normalisation_state": NORMALISATION_STATE,
        "split_sizes": dict(meta.get("split_sizes") or {}),
        "combiner": meta.get("combiner"),
        "sklearn_version": meta.get("sklearn_version"), "emoji_version": meta.get("emoji_version"),
        # the lists in use: as the file carries them until the user changes them (with_lists)
        "shipped_slang_lexicon_hash": meta.get("slang_lexicon_hash"),
        "shipped_emoji_lexicon_hash": meta.get("emoji_lexicon_hash"),
        "slang_entries": len(getattr(model, "slot_map", {}) or {}),
        "emoji_entries": len(getattr(model, "emoji_slots", {}) or {}),
        "slang_modified": False, "emoji_modified": False,
    })
    return LoadedModel(model=model, path=p, sha256=sha, is_default=is_default, info=info,
                       timings={"sha256_s": t_sha, "load_s": t_load})


def class_probabilities(loaded: LoadedModel, text: str) -> dict:
    """One comment's calibrated class probabilities, for the detail panel's Technical details
    (UI_SPEC.md). Through the loader, the one module allowed to touch model internals."""
    probs = parity_probabilities(loaded, [text])[0]
    return {c: float(p) for c, p in zip(loaded.model.classes, probs)}


def parity_probabilities(loaded: LoadedModel, texts):
    """Calibrated class probabilities, for the parity test only (PHASE_C.md 3.3). Kept in the
    loader, the one module allowed to touch model internals; the application itself uses
    predict_records()."""
    probs, _, _, _ = loaded.model.blend(list(texts), mode="learned")
    return probs


# ------------------------------------------------------------------------------ word lists
SLANG_SLOTS = ("__SLANG_POS__", "__SLANG_NEG__", "__SLANG_SARC__", "__SLANG_INT__")
EMOJI_SLOTS = ("__EMOJI_POS__", "__EMOJI_NEG__")


def lexicon_hash(lexicon: dict) -> str:
    """The training side's formula (corpus.lexicon_hash): 12 hex characters of the md5 of the
    list as sorted JSON. The same list gives the same hash here and in every training stamp."""
    return hashlib.md5(json.dumps(lexicon, sort_keys=True).encode()).hexdigest()[:12]


def shipped_lists(loaded: LoadedModel) -> tuple[dict, dict]:
    """The slang and emoji lists the loaded file carries, in the training files' own form
    (multi-word slang with spaces, as in slang_slots.json), so lexicon_hash() of each equals the
    hash recorded in meta. tests/app/test_m4.py checks that equality."""
    m = loaded.model
    glued = {p.replace(" ", "_"): p for p in getattr(m, "phrases", ())}
    slang = {glued.get(k, k): v for k, v in (m.slot_map or {}).items()}
    return slang, dict(m.emoji_slots or {})


def with_lists(loaded: LoadedModel, slang_path=None, emoji_path=None) -> LoadedModel:
    """A copy of `loaded` that uses the user's slang and/or emoji list files. The model's own
    methods read them (load_slot_map, load_emoji_slots), so multi-word slang is glued exactly as
    in training. They change the copy's meta, so the copy gets its own meta dictionary; the
    vectoriser, experts and stacker are shared and never written."""
    if slang_path is None and emoji_path is None:
        return loaded
    m = dataclasses.replace(loaded.model, meta=dict(loaded.model.meta))
    info = dict(loaded.info)
    if slang_path is not None:
        m.load_slot_map(str(slang_path))
        with open(slang_path, encoding="utf-8") as f:
            raw = json.load(f)
        info.update(slang_lexicon_hash=lexicon_hash(raw), slang_entries=len(raw),
                    slang_modified=lexicon_hash(raw) != info["shipped_slang_lexicon_hash"])
    if emoji_path is not None:
        m.load_emoji_slots(str(emoji_path))
        info.update(emoji_lexicon_hash=lexicon_hash(m.emoji_slots), emoji_entries=len(m.emoji_slots),
                    emoji_modified=lexicon_hash(m.emoji_slots) != info["shipped_emoji_lexicon_hash"])
    return dataclasses.replace(loaded, model=m, info=MappingProxyType(info))


def _norm(text: str, phrases=()) -> str:
    moe_core = _import_moe_core()
    return moe_core.normalize(text, None, {}, tuple(phrases))


def check_slang_term(loaded: LoadedModel, term: str) -> dict:
    """How the program would read a slang entry typed by the user.

    key      the entry as it would be stored (cleaned exactly as comments are cleaned: lower
             case, accents removed, long letter runs shortened), or "" when unusable;
    changed  True when cleaning changed what was typed, so the editor can say so;
    problem  None, "empty" or "letters" (digits, emoji and symbols are read as other tokens);
    known    True when the program learned the word in training: slot entries apply only to
             words it never saw (SoftGatedMoE.apply_slots), so such an entry is never used."""
    typed = " ".join(str(term).strip().lower().split())
    if not typed:
        return {"key": "", "changed": False, "problem": "empty", "known": False}
    clean = _norm(typed)
    if not clean or any(t.startswith(("tok", "emj_", "emoji_")) for t in clean.split()):
        return {"key": "", "changed": False, "problem": "letters", "known": False}
    token = clean.replace(" ", "_")
    return {"key": clean, "changed": clean != typed, "problem": None,
            "known": token in loaded.model._vocab()}


def known_target(loaded: LoadedModel, target: str, kind: str = "slang") -> bool:
    """Whether a list entry's target means anything to the program. A target the program never
    learned would make the entry silently do nothing (UI_SPEC.md, slang list maintenance).
    A slang target is put into the text as it is (apply_slots); an emoji target is written
    without its underscores (moe_core._emoji_sub); the vectoriser lower-cases both."""
    token = str(target).strip("_").lower() if kind == "emoji" else str(target).lower()
    return token in loaded.model._vocab()


def known_terms(loaded: LoadedModel, terms) -> set:
    """The entries among `terms` that the program learned in training (never substituted)."""
    vocab = loaded.model._vocab()
    return {t for t in terms if t.replace(" ", "_") in vocab}


def emoji_names_in(text: str) -> list[str]:
    """The emoji names the program would read in `text`, in order, exactly as normalize() finds
    them: skin tones, variation selectors and joiners removed, then one name per emoji."""
    moe_core = _import_moe_core()
    t = moe_core._EMOJI_SKIN.sub("", str(text))
    return [moe_core.emoji_name(ch) for ch in moe_core._EMOJI.findall(t)]


@functools.lru_cache(maxsize=1)
def _emoji_chars() -> dict:
    import emoji
    out = {}
    for ch in emoji.EMOJI_DATA:
        names = emoji_names_in(ch)
        if len(names) == 1 and len(ch) <= 2:
            out.setdefault(names[0], ch)
    return out


def emoji_char(name: str) -> str:
    """One emoji character that has this name, for display; "" when none does."""
    return _emoji_chars().get(name, "")


def warm_up(loaded: LoadedModel) -> None:
    """The first prediction in a process is slower (the vocabulary set, the emoji-name and
    phrase caches are built, some library code runs for the first time). Doing it once on the
    loading thread keeps that pause out of the user's first analysis. Only caches are filled;
    no result changes (each comment is labelled independently)."""
    texts = ["warm up, ayos naman 🙂"]
    try:                       # the shipped sample: varied text, slang and emoji, like real files
        import csv

        from app.paths import source_root  # noqa: F401  (resource path below)
        from app.theme.theme import resource_dir
        with open(resource_dir() / "sample" / "sample_comments.csv", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        texts += [r.get("comment", "") for r in rows]
    except Exception:
        pass
    loaded.model.predict_records(texts, batch_size=len(texts))
