"""
moe_core.py
===========
Single source of truth for the soft-gated Mixture-of-Experts sentiment model.

Both the TRAINING script and the DESKTOP APP must import this file, so that
text is cleaned exactly the same way in both places. If training and the app
clean text differently, accuracy silently drops ("train/serve skew").

Contents
--------
normalize()          text cleaning for classical ML models
build_vectorizer()   word + character TF-IDF features shared by every model
build_expert()       one expert = one classical ML classifier (LR / SVM / NB)
fit_gate()           trains the soft gate on sentiment loss (the "real" MoE part)
SoftGatedMoE         the saved model object the app loads and calls
"""

from __future__ import annotations

import functools
import json
import re
import unicodedata
from dataclasses import dataclass, field

# Hard dependency, imported at module level on purpose. If `emoji` were missing
# and imported lazily inside a try/except, every emoji would silently become
# emj_other, and training and the app would disagree without any error.
# Pin its version: emoji names (and so the lexicon keys) change between releases.
import emoji as _emoji_lib
import numpy as np
from scipy.optimize import minimize
from scipy.special import softmax
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import ComplementNB, MultinomialNB
from sklearn.pipeline import FeatureUnion
from sklearn.svm import LinearSVC

# ---------------------------------------------------------------------------
# 1. Text normalisation
# ---------------------------------------------------------------------------
# Unlike the current system, we KEEP signals that carry sentiment:
#   "!" and "?" become tokens, emoji become tokens, elongation is shortened
#   (not deleted), and slang is mapped to canonical words or reserved slots.

_URL = re.compile(r"https?://\S+|www\.\S+")
_MENTION = re.compile(r"@\w+")
_ELONG = re.compile(r"(.)\1{2,}")                   # gandaaaa -> gandaa
_NUM = re.compile(r"\d+")
_JUNK = re.compile(r"[^a-z_\s]")
_SPACE = re.compile(r"\s+")

# ---- emoji -----------------------------------------------------------------
# Full coverage, including the blocks the first version missed: stars and other
# misc symbols (U+2B00), arrows, dingbats, flags, keycaps. Variation selectors
# and skin-tone modifiers are stripped so a thumbs-up is one token regardless of
# the tone it was typed with.
_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\u2190-\u21FF\u2300-\u27BF\u2B00-\u2BFF"
    "\u2600-\u26FF\u3030\u303D\u2122\u00A9\u00AE]")
_EMOJI_SKIN = re.compile("[\U0001F3FB-\U0001F3FF\uFE0F\uFE0E\u200D\u20E3]")
_NAME_OK = re.compile(r"[^a-z]+")


_EMOJI_SLOTS: dict = {}
_PHRASES = None          # compiled pattern of multi-word slang, set by register_phrases


@functools.lru_cache(maxsize=32)
def _phrase_pattern(phrases: tuple):
    """Compiled pattern for a tuple of multi-word slang phrases, or None."""
    ph = sorted({p for p in phrases if " " in p}, key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(re.escape(p) for p in ph) + r")\b") if ph else None


def register_phrases(phrases) -> None:
    """Set the multi-word slang that normalize() glues into single tokens when
    it is called WITHOUT an explicit `phrases` argument (training scripts).

    A trained SoftGatedMoE stores its own phrases and passes them explicitly,
    so the application never depends on this process-wide setting: a bundle
    loaded in a fresh process cleans text exactly as it did in training."""
    global _PHRASES
    _PHRASES = _phrase_pattern(tuple(phrases))


def load_emoji_slots(path: str = "data/emoji_slots.json") -> dict:
    """Load the emoji -> polarity-slot lexicon. Editable without retraining,
    exactly like the slang lexicon. Entries whose value is null are emoji
    deliberately left without a polarity; they fall back to emj_other.

    A missing file is an error, not an empty lexicon: silently training with
    no emoji slots would produce a different model with no warning."""
    global _EMOJI_SLOTS
    try:
        with open(path, encoding="utf-8") as f:
            _EMOJI_SLOTS = {k: v for k, v in json.load(f).items() if isinstance(v, str)}
    except FileNotFoundError:
        raise FileNotFoundError(f"Emoji slot lexicon not found: {path}") from None
    return _EMOJI_SLOTS


@functools.lru_cache(maxsize=None)
def emoji_name(ch: str) -> str:
    """emj_red_heart, emj_enraged_face, ... Digit-free on purpose: the first
    version emitted a hex token that the digit rule later shredded.
    Cached: the same few hundred emoji recur across every row."""
    name = _emoji_lib.demojize(ch, delimiters=("", "")).lower()
    name = _NAME_OK.sub("_", name).strip("_")
    return f"emj_{name}" if name else "emj_other"


def _emoji_sub(ch: str, lexicon: dict) -> str:
    """Emoji are treated exactly like slang: replaced by a POLARITY SLOT, not by
    their own identity. The designs are statistically indistinguishable (D-16
    correction; do not claim otherwise), but the slot leads every point
    estimate, needs 3 tokens instead of ~412, and scores emoji released after
    training. Unrecognised emoji fall back to emj_other so presence survives."""
    slot = lexicon.get(emoji_name(ch))
    return f" {slot.strip('_').lower()} " if slot else " emj_other "


def _strip_accents(text: str) -> str:
    text = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


def normalize(text, slang: dict | None = None, emoji_slots: dict | None = None,
              phrases=None) -> str:
    """Clean one string. `slang` maps a word (or phrase) to its replacement;
    `emoji_slots` maps an emoji name to a polarity slot; `phrases` lists the
    multi-word slang to glue into single tokens. None for `emoji_slots` or
    `phrases` means the process-wide setting (load_emoji_slots /
    register_phrases); an empty value disables it."""
    if text is None:
        return ""
    t = str(text).strip().lower()
    t = _URL.sub(" tokurl ", t)
    t = _MENTION.sub(" tokuser ", t)
    t = _strip_accents(t)
    t = t.replace("!", " tokexcl ").replace("?", " tokq ")
    t = _NUM.sub(" toknum ", t)          # BEFORE the emoji pass, never after
    t = _EMOJI_SKIN.sub("", t)           # drop skin tone, variation selector, ZWJ
    lex = _EMOJI_SLOTS if emoji_slots is None else emoji_slots
    # one token per emoji, so a run of three carries its own intensity
    t = _EMOJI.sub(lambda m: _emoji_sub(m.group(), lex), t)
    t = _ELONG.sub(r"\1\1", t)
    t = _JUNK.sub(" ", t)
    t = _SPACE.sub(" ", t).strip()
    # Multi-word slang is joined into ONE token ("ma lowbat" -> "ma_lowbat") so
    # that slot dropout and the unknown-only substitution treat phrases exactly
    # like single words. Leaving them as phrases meant they could only ever be
    # rewritten at prediction time, never learned during training.
    pat = _PHRASES if phrases is None else _phrase_pattern(tuple(phrases))
    if pat:
        t = pat.sub(lambda m: m.group(0).replace(" ", "_"), t)
    if slang:
        for phrase in sorted((k for k in slang if " " in k), key=len, reverse=True):
            t = re.sub(rf"\b{re.escape(phrase)}\b", slang[phrase], t)
        t = " ".join(slang.get(tok, tok) for tok in t.split())
    return t


# Punctuation and whitespace are collapsed; letters, digits and EMOJI are kept,
# because emoji are features and two reviews differing only by emoji are two
# different rows. Frozen: changing this changes every split fingerprint.
_CANON = re.compile(r"[^0-9a-zñ\U0001F000-\U0001FAFF←-⇿"
                    r"⌀-➿⬀-⯿☀-⛿]+")


def split_key(text) -> str:
    """Grouping key computed from the RAW text only, never from normalize().
    Changing normalisation must not move the train/test split."""
    return _CANON.sub(" ", str(text).lower()).strip()


def core_hash() -> str:
    """12-character md5 of this file's source, line endings normalised to LF so
    a Windows checkout and a Unix checkout of the same code agree. This file is
    the ONE authoritative copy of the shared module; the hash in every stamp and
    in every bundle's meta shows which version produced a number or a model.
    Returns "unavailable" when the source is not on disk (a frozen app)."""
    import hashlib
    from pathlib import Path
    try:
        src = Path(__file__).read_bytes().replace(b"\r\n", b"\n")
    except OSError:
        return "unavailable"
    return hashlib.md5(src).hexdigest()[:12]


def _thread_stamp() -> dict:
    """Thread configuration, part of every stamp, because fitted models depend on
    the BLAS thread count (D-28, B0). `fit_blas_threads` is moe_fit's training pin
    when training code is loaded; `blas_threads_now` is what this process's BLAS
    and OpenMP libraries are set to when the stamp is taken; the environment
    variables are the usual overrides."""
    import os
    import sys
    out = {}
    try:
        import threadpoolctl
        libs = threadpoolctl.threadpool_info()
        out["blas_threads_now"] = (",".join(f"{d.get('internal_api')}:{d.get('num_threads')}"
                                            for d in libs) or "none loaded")
    except Exception:                       # the stamp must never break a run
        out["blas_threads_now"] = "unavailable"
    out["fit_blas_threads"] = getattr(sys.modules.get("moe_fit"), "FIT_BLAS_THREADS", "n/a")
    for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        out[k] = os.environ.get(k, "unset")
    return out


def run_meta(test_keys, slang_lexicon=None, emoji_lexicon=None, extra=None) -> dict:
    """Provenance stamp. EVERY script that produces a number must print this.
    A result without it cannot be traced, compared, or defended.

    Pass the lexicons the run actually used: a missing slang lexicon is stamped
    as the hash of an empty one. The hashes use the same formula as
    corpus.split_fingerprint / corpus.lexicon_hash, so the stamp and the
    fingerprints printed elsewhere agree."""
    import hashlib
    import platform

    import sklearn

    h = lambda x: hashlib.md5(str(x).encode()).hexdigest()[:12]
    meta = {
        "split_fingerprint": h("".join(sorted(test_keys))),
        "slang_lexicon_hash": h(json.dumps(slang_lexicon or {}, sort_keys=True)),
        "emoji_lexicon_hash": h(json.dumps(emoji_lexicon or _EMOJI_SLOTS, sort_keys=True)),
        "sklearn": sklearn.__version__,
        "python": platform.python_version(),
        "emoji": _emoji_lib.__version__,      # emoji names are the lexicon keys
        "core_hash": core_hash(),             # which moe_core.py produced this number
        **_thread_stamp(),                    # fitted models depend on the BLAS threads (B0)
    }
    meta.update(extra or {})
    return meta


def print_run_meta(meta: dict) -> None:
    print("RUN META  " + "  ".join(f"{k}={v}" for k, v in meta.items()))
    print()


def group_split(df, key_col, strat_col, test_size, seed):
    """Split WITHOUT discarding rows. Every row sharing a key goes to the same
    side, which stops near-duplicates leaking across the boundary while keeping
    rows that an aggressive dedup would have thrown away. Returns (left, right).

    Dropping duplicates instead loses real data and makes the survivor depend on
    file order; grouping keeps all of it and is leakage-safe either way.
    `df` must have a unique index."""
    from sklearn.model_selection import train_test_split as _tts
    rep = (df.groupby(key_col, observed=True)[strat_col]
             .agg(lambda v: v.iloc[0]).reset_index())
    counts = rep[strat_col].value_counts()
    strat = rep[strat_col].where(rep[strat_col].map(counts) >= 2, "__rare__")
    left_keys, right_keys = _tts(rep[key_col], test_size=test_size,
                                 stratify=strat, random_state=seed)
    right = df[df[key_col].isin(set(right_keys))]
    return df.drop(right.index), right


# ---------------------------------------------------------------------------
# 2. Shared features
# ---------------------------------------------------------------------------
def build_vectorizer(max_word: int = 50_000, max_char: int = 100_000) -> FeatureUnion:
    """Word 1-2 grams catch meaning; character 2-5 grams catch spelling,
    affixes (nag-, -in) and misspellings, which also makes them good at
    telling English, Filipino and Taglish apart."""
    return FeatureUnion([
        ("word", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True,
                                 max_features=max_word)),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=2,
                                 sublinear_tf=True, max_features=max_char)),
    ])


# ---------------------------------------------------------------------------
# 3. Experts
# ---------------------------------------------------------------------------
ALGORITHMS = ("logreg", "linsvm", "cnb", "mnb")


def build_expert(algorithm: str, seed: int = 42):
    """Return an UNFITTED expert. Every expert is wrapped in calibration so
    that its probabilities mean the same thing as every other expert's.
    Without this, an over-confident expert (Naive Bayes is notorious)
    dominates the blend no matter what the gate says."""
    if algorithm == "logreg":
        base = LogisticRegression(max_iter=2000, C=4.0, class_weight="balanced")
    elif algorithm == "linsvm":
        base = LinearSVC(C=0.5, class_weight="balanced", random_state=seed)
    elif algorithm == "cnb":
        base = ComplementNB(alpha=0.3)
    elif algorithm == "mnb":
        base = MultinomialNB(alpha=0.3)
    else:
        raise ValueError(f"Unknown algorithm '{algorithm}'. Choose from {ALGORITHMS}.")
    return CalibratedClassifierCV(base, method="sigmoid", cv=3)


def aligned_proba(model, X, classes: np.ndarray) -> np.ndarray:
    """predict_proba with columns forced into the global class order.
    Protects against an expert that never saw one of the classes."""
    raw = model.predict_proba(X)
    out = np.zeros((X.shape[0], len(classes)))
    for j, c in enumerate(model.classes_):
        out[:, int(np.where(classes == c)[0][0])] = raw[:, j]
    return out


# ---------------------------------------------------------------------------
# 4. The gate
# ---------------------------------------------------------------------------
def gate_features(lang_probs: np.ndarray, expert_P: np.ndarray,
                  n_tokens: np.ndarray) -> np.ndarray:
    """Small dense input for the gate:
    [language probabilities (E), each expert's top confidence (E),
     text length signal (1), bias (1)]"""
    conf = expert_P.max(axis=2)                                 # (n, E)
    length = np.log1p(n_tokens).reshape(-1, 1) / 3.0
    bias = np.ones((lang_probs.shape[0], 1))
    return np.hstack([lang_probs, conf, length, bias])


def language_prior(n_features: int, n_experts: int, strength: float = 5.0) -> np.ndarray:
    """Starting point for the gate: 'trust whichever expert matches the
    detected language'. The first E gate features are the language
    probabilities, so a scaled identity there reproduces the language gate."""
    W0 = np.zeros((n_features, n_experts))
    W0[:n_experts, :n_experts] = strength * np.eye(n_experts)
    return W0


def fit_gate(G: np.ndarray, P: np.ndarray, y_idx: np.ndarray,
             l2: float = 1e-2, W0: np.ndarray | None = None) -> np.ndarray:
    """Learn gate weights W so that the BLENDED sentiment prediction is as
    accurate as possible (minimises log-loss). The gate is never told the
    language; it learns on its own which expert to trust for which rows.

    G: (n, F) gate features   P: (n, E, C) expert probabilities
    y_idx: (n,) true class index
    """
    n, F = G.shape
    E = P.shape[1]
    P_true = P[np.arange(n), :, y_idx]                         # (n, E)
    if W0 is None:
        W0 = language_prior(F, E)
    # Regularise TOWARD the language prior rather than toward zero: the gate
    # starts out trusting the language classifier and only departs from it
    # where the gate split gives it evidence to.

    def loss_and_grad(theta):
        W = theta.reshape(F, E)
        w = softmax(G @ W, axis=1)                              # (n, E)
        b = (w * P_true).sum(axis=1) + 1e-12                    # (n,)
        loss = -np.mean(np.log(b)) + l2 * np.sum((W - W0) ** 2)
        dZ = -(w * (P_true / b[:, None] - 1.0)) / n             # (n, E)
        grad = G.T @ dZ + 2 * l2 * (W - W0)
        return loss, grad.ravel()

    res = minimize(loss_and_grad, W0.ravel(), jac=True, method="L-BFGS-B")
    return res.x.reshape(F, E)


# ---------------------------------------------------------------------------
# 4b. The stacker: the shipped combiner since Phase A5 (D-28)
# ---------------------------------------------------------------------------
def stack_features(expert_P: np.ndarray, lang_probs: np.ndarray,
                   n_tokens: np.ndarray) -> np.ndarray:
    """Input of the stacker: every expert's class posteriors (E x C, expert-major),
    the language posteriors (E) and the gate's length signal (1)."""
    n = expert_P.shape[0]
    return np.hstack([expert_P.reshape(n, -1), lang_probs,
                      (np.log1p(n_tokens) / 3.0).reshape(-1, 1)])


# The record schema predict_records() emits. Version 1 carried gate weights
# (w_english ...) and top_expert; version 2 carries SIGNED per-expert
# contributions and strongest_contributor (D1). Every record has every key.
RECORD_SCHEMA_VERSION = 2
RECORD_KEYS = ("sentiment", "confidence", "language_guess", "strongest_contributor",
               "contrib_english", "contrib_filipino", "contrib_taglish",
               "needs_review", "note")


# ---------------------------------------------------------------------------
# 5. The saved model
# ---------------------------------------------------------------------------
@dataclass
class SoftGatedMoE:
    vectorizer: FeatureUnion
    lang_clf: object                    # predicts which language a row is in
    experts: dict                       # {"english": model, ...}
    expert_names: list                  # order used by the gate
    gate_W: np.ndarray                  # learned gate weights (F, E)
    classes: np.ndarray                 # e.g. ['negative','neutral','positive']
    slang: dict = field(default_factory=dict)
    slot_map: dict = field(default_factory=dict)   # slang term -> reserved slot token
    emoji_slots: dict = field(default_factory=dict)  # emoji name -> polarity slot
    phrases: tuple = ()                 # multi-word slang glued into one token, as in training
    meta: dict = field(default_factory=dict)
    review_threshold: float = 0.55      # below this confidence -> needs review (the
                                        # training recipe stores the A4-tuned value)
    class_multipliers: tuple = ()       # A4: per-class decision multipliers, in
                                        # `classes` order; () means all 1.0
    combiner: str = "gate"              # "stacker" (shipped since A5) or "gate" (older bundles)
    stacker: object = None              # LogisticRegression over stack_features (A5)

    # -- reserved slots -----------------------------------------------------
    def _vocab(self):
        """Union of every sub-vectoriser's vocabulary, cached."""
        if not hasattr(self, "_vocab_cache"):
            vocab = set()
            for _, v in self.vectorizer.transformer_list:
                vocab |= set(v.vocabulary_)
            object.__setattr__(self, "_vocab_cache", vocab)
        return self._vocab_cache

    def apply_slots(self, text: str) -> str:
        """Map slang terms to their reserved slot token, but ONLY when the term
        is absent from the training vocabulary. A term the model already knows
        carries more information as itself than as a shared slot (measured:
        collapsing known terms costs accuracy, recovering unknown ones gains it,
        and the gain is confined to short texts)."""
        if not self.slot_map:
            return text
        vocab = self._vocab()
        out = []
        for tok in text.split():
            slot = self.slot_map.get(tok)
            out.append(slot if (slot and tok not in vocab) else tok)
        return " ".join(out)

    # -- core maths -------------------------------------------------------
    def _expert_stack(self, X) -> np.ndarray:
        return np.stack([aligned_proba(self.experts[e], X, self.classes)
                         for e in self.expert_names], axis=1)        # (n, E, C)

    def _lang_probs(self, X) -> np.ndarray:
        lp = self.lang_clf.predict_proba(X)
        order = [list(self.lang_clf.classes_).index(e) for e in self.expert_names]
        return lp[:, order]

    def _combiner(self) -> str:
        return getattr(self, "combiner", "gate")       # bundles before A5 are gates

    def _forward(self, texts):
        """Clean the texts exactly as training did and run the members."""
        # the model's OWN phrases, never the process-wide register_phrases()
        phrases = tuple(getattr(self, "phrases", ()))
        clean = [self.apply_slots(normalize(t, self.slang, self.emoji_slots, phrases))
                 for t in texts]
        X = self.vectorizer.transform(clean)
        n_tok = np.array([len(c.split()) for c in clean])
        return clean, self._expert_stack(X), self._lang_probs(X), n_tok

    def _combine(self, P, lp, n_tok, mode: str):
        """(class probabilities, gate weights or None for the stacker)."""
        if mode == "learned":                          # the bundle's own combiner
            mode = self._combiner()
        if mode == "stacker":
            probs = aligned_proba(self.stacker, stack_features(P, lp, n_tok), self.classes)
            return probs, None
        if mode == "gate":
            w = softmax(gate_features(lp, P, n_tok) @ self.gate_W, axis=1)
        elif mode == "lang":
            w = lp
        elif mode == "hard":
            w = np.eye(len(self.expert_names))[lp.argmax(axis=1)]
        else:
            raise ValueError(mode)
        return np.einsum("ne,nec->nc", w, P), w

    def blend(self, texts, mode: str = "learned"):
        """mode: 'learned' = the bundle's own combiner (the stacker for a shipped
        bundle, the softmax gate before A5); or explicitly 'stacker', 'gate'
        (language prior), 'lang' (language-probability weights), 'hard' (routing),
        the last three for comparison only. Returns (probs, gate weights or None,
        language probabilities, cleaned texts)."""
        clean, P, lp, n_tok = self._forward(texts)
        probs, w = self._combine(P, lp, n_tok, mode)
        return probs, w, lp, clean

    def contributions(self, P: np.ndarray, labels: np.ndarray):
        """SIGNED per-expert contribution to each row's chosen label (stacker only).

        The expert's block of terms in that label's logit, x_e . beta_(label, e),
        with the stacker's coefficients CENTRED across classes (softmax is
        unchanged by that shift, so the centred form is the identified one).
        Positive = pushes toward the chosen label relative to the average label;
        negative = pushes away from it. Units are logits. NOT shares: they do not
        sum to 1, and the language posteriors, length and intercept make up the
        rest of the logit. Returns (n, E), or None for a gate bundle."""
        if self._combiner() != "stacker":
            return None
        order = [list(self.stacker.classes_).index(c) for c in self.classes]
        coef = self.stacker.coef_[order]
        coef = coef - coef.mean(axis=0, keepdims=True)
        n, E, C = P.shape
        blocks = coef[:, :E * C].reshape(len(self.classes), E, C)   # (label, expert, input class)
        per_label = np.einsum("kec,nec->nke", blocks, P)            # (n, label, expert)
        return per_label[np.arange(n), labels]

    # -- what the app calls ------------------------------------------------
    def decide(self, probs: np.ndarray):
        """The decision rule, shared by the app and every evaluation script.

        LABEL = argmax over classes of p_c x m_c, with the stored class
        multipliers (A4). CONFIDENCE = the UNMULTIPLIED calibrated probability
        of that label. Multiplied scores are not probabilities, so they never
        reach the confidence or the review flag. Returns (label index, confidence)."""
        m = tuple(getattr(self, "class_multipliers", ()) or ())
        m = np.asarray(m if m else np.ones(probs.shape[1]), dtype=float)
        k = (probs * m).argmax(axis=1)
        return k, probs[np.arange(len(probs)), k]

    def _blank_record(self, note: str) -> dict:
        rec = dict.fromkeys(RECORD_KEYS)
        rec.update(needs_review=True, note=note)
        return rec

    def predict_records(self, texts, batch_size: int = 2000, progress=None):
        """Batch prediction, record schema RECORD_SCHEMA_VERSION. Every record has
        every key in RECORD_KEYS, None where undefined. `progress(done, total)` is
        called after each batch so the app can update its progress bar."""
        texts = ["" if t is None else str(t) for t in texts]
        out, total = [], len(texts)
        for start in range(0, total, batch_size):
            chunk = texts[start:start + batch_size]
            clean, P, lp, n_tok = self._forward(chunk)
            probs, _ = self._combine(P, lp, n_tok, "learned")
            labels, confidence = self.decide(probs)
            contrib = self.contributions(P, labels)
            for i in range(len(chunk)):
                if not clean[i]:
                    out.append(self._blank_record("empty after cleaning"))
                    continue
                k = int(labels[i])
                conf = float(confidence[i])         # unmultiplied, calibrated
                rec = {"sentiment": str(self.classes[k]), "confidence": round(conf, 4),
                       "language_guess": self.expert_names[int(lp[i].argmax())],
                       "strongest_contributor": None,
                       **{f"contrib_{e}": None for e in self.expert_names},
                       "needs_review": conf < self.review_threshold, "note": ""}
                if contrib is not None:
                    rec["strongest_contributor"] = self.expert_names[int(contrib[i].argmax())]
                    rec.update({f"contrib_{e}": round(float(contrib[i, j]), 4)
                                for j, e in enumerate(self.expert_names)})
                out.append(rec)
            if progress:
                progress(min(start + batch_size, total), total)
        return out

    def load_emoji_slots(self, path: str):
        """Replace the emoji lexicon without retraining. A newly released emoji
        only needs a line here to be scored."""
        with open(path, encoding="utf-8") as f:
            self.emoji_slots = {k: v for k, v in json.load(f).items() if isinstance(v, str)}
        self.meta["emoji_slot_source"] = path

    def load_slot_map(self, path: str):
        """Replace the slot lexicon without retraining. Every key goes to
        slot_map (applied only to unknown tokens); multi-word phrases are
        glued into one token first ("ma lowbat" -> "ma_lowbat"), exactly as
        train_moe.py does. Phrases the model was trained with stay glued even
        if the new file drops them, so their learned tokens keep matching."""
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        self.slot_map = {k.replace(" ", "_"): v for k, v in raw.items()}
        self.phrases = tuple(sorted(set(getattr(self, "phrases", ()))
                                    | {k for k in raw if " " in k}))
        if hasattr(self, "_vocab_cache"):
            object.__delattr__(self, "_vocab_cache")
        self.meta["slot_source"] = path

    def load_slang_override(self, path: str):
        """Swap in an updated slang file WITHOUT retraining (see earlier notes:
        targets must be words or reserved slots the model already knows)."""
        with open(path, encoding="utf-8") as f:
            self.slang = json.load(f)
        self.meta["slang_source"] = path
