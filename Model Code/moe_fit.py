"""
moe_fit.py - the two ways to fit the soft-gated MoE. Training side only: the
desktop app never imports this file.

    fit_split     the current recipe. Experts, language classifier and
                  vectoriser fit on one part; the gate fits on a separate,
                  withheld part (60/20/20 in train_moe.py).
    fit_crossfit  NEXT_PHASE A1. K folds grouped by split key; every row gets
                  out-of-fold expert and language posteriors; the gate fits on
                  all of them; then the experts, language classifier and
                  vectoriser are refit on every row. No row is withheld from
                  the experts.

Both apply slot dropout (D-18) to the expert-training text exactly as
train_moe.py does, and both score gate inputs on the plain cleaned text.
fit_split reproduces train_moe.py's default recipe; check_fit_split.py-style
checks compare it against a saved bundle.
"""
from __future__ import annotations

import functools
import re

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedGroupKFold
from threadpoolctl import threadpool_limits

from moe_core import (SoftGatedMoE, aligned_proba, build_expert, build_vectorizer, stack_features,
                      fit_gate, gate_features)

SEED = 42
EXPERT_NAMES = ["english", "filipino", "taglish"]
CLASSES = np.array(["negative", "neutral", "positive"])
DEFAULT_ALGOS = {"english": "logreg", "filipino": "linsvm", "taglish": "linsvm"}

# The training recipe. Phase A settings are applied on top of moe_core's
# build_vectorizer() / build_expert() with set_params, so there is still one
# definition of each builder. Everything matches those builders except the
# calibration, which A3 changed from sigmoid to isotonic (cv 3; D-25).
DEFAULT_HP = {"svc_C": 0.5, "lr_C": 4.0, "word_min_df": 2, "word_ngram": (1, 2),
              "char_ngram": (2, 5), "char_max": 100_000,
              "calib_method": "isotonic", "calib_cv": 3}         # A3, D-25


def make_vectorizer(hp=None):
    hp = {**DEFAULT_HP, **(hp or {})}
    return build_vectorizer().set_params(
        word__min_df=hp["word_min_df"], word__ngram_range=tuple(hp["word_ngram"]),
        char__ngram_range=tuple(hp["char_ngram"]), char__max_features=hp["char_max"])


def make_expert(algorithm, hp=None):
    hp = {**DEFAULT_HP, **(hp or {})}
    expert = build_expert(algorithm)
    expert.set_params(method=hp["calib_method"], cv=hp["calib_cv"])
    if algorithm == "linsvm":
        expert.set_params(estimator__C=hp["svc_C"])
    elif algorithm == "logreg":
        expert.set_params(estimator__C=hp["lr_C"])
    return expert


def slot_dropout(clean, slot_map, rate, seed=SEED):
    """D-18, identical to train_moe.py: replace each slang occurrence by its
    slot token with probability `rate`, one draw per occurrence in row order."""
    if not slot_map or rate <= 0:
        return clean
    spat = re.compile(r"\b(?:" + "|".join(re.escape(k) for k in slot_map) + r")\b")
    rng = np.random.default_rng(seed)
    return clean.map(lambda s: spat.sub(
        lambda m: slot_map[m.group(0)] if rng.random() < rate else m.group(0), s))


def fit_members(X, rows, algos, other_weight, hp=None):
    """Experts (own language at weight 1, others at `other_weight`) and the
    language classifier, as train_moe.py fits them."""
    lang = rows["language"].values
    sent = rows["sentiment"].values
    lang_clf = LogisticRegression(max_iter=2000, C=4.0, class_weight="balanced").fit(X, lang)
    experts = {}
    for e in EXPERT_NAMES:
        w = np.where(lang == e, 1.0, other_weight)
        keep = w > 0
        experts[e] = make_expert(algos[e], hp).fit(X[keep], sent[keep], sample_weight=w[keep])
    return experts, lang_clf


def posteriors(experts, lang_clf, X):
    """(n, E, C) expert probabilities and (n, E) language probabilities."""
    P = np.stack([aligned_proba(experts[e], X, CLASSES) for e in EXPERT_NAMES], axis=1)
    order = [list(lang_clf.classes_).index(e) for e in EXPERT_NAMES]
    return P, lang_clf.predict_proba(X)[:, order]


def gate_inputs(P, lp, clean):
    return gate_features(lp, P, clean.str.split().str.len().values)


def fit_stacker(P, lp, clean, sentiment):
    """A5 (D-28): one logistic regression over the out-of-fold expert posteriors,
    language posteriors and length signal, predicting the sentiment label. No
    class weights and no scaling, like the gate. Trained on the label strings so
    its classes_ are the class names."""
    X = stack_features(P, lp, clean.str.split().str.len().values)
    return LogisticRegression(C=STACKER_C, max_iter=5000).fit(X, np.asarray(sentiment))


# Fitting is pinned to ONE BLAS thread. The fitted models depend on the BLAS thread
# count: iterative solvers converge to slightly different solutions when
# multithreaded reductions change order (found when W4's re-run on the stacker
# failed its reproduction check, D-28). One thread makes every rebuild
# bit-identical on any machine and any number of parallel jobs, and matches how
# A2, A2a and A3 ran (10 joblib workers on 16 cores = 1 thread each).
FIT_BLAS_THREADS = 1


def _pinned(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with threadpool_limits(limits=FIT_BLAS_THREADS):
            return fn(*args, **kwargs)
    return wrapper


@_pinned
def fit_split(train, gate, algos=DEFAULT_ALGOS, other_weight=0.25, slot_map=None,
              dropout=0.0, hp=None):
    """The withheld-gate recipe: members on `train`, gate on the `gate` rows."""
    vec = make_vectorizer(hp)
    X = vec.fit_transform(slot_dropout(train["clean"], slot_map, dropout))
    experts, lang_clf = fit_members(X, train, algos, other_weight, hp)
    P, lp = posteriors(experts, lang_clf, vec.transform(gate["clean"]))
    G = gate_inputs(P, lp, gate["clean"])
    W = fit_gate(G, P, np.searchsorted(CLASSES, gate["sentiment"].values))
    stacker = fit_stacker(P, lp, gate["clean"], gate["sentiment"].values)
    return {"vectorizer": vec, "experts": experts, "lang_clf": lang_clf, "gate_W": W,
            "stacker": stacker,
            "gate_fit_inputs": {"G": G, "P": P, "lp": lp, "rows": gate}}


@_pinned
def fit_crossfit(train, k=5, algos=DEFAULT_ALGOS, other_weight=0.25, slot_map=None,
                 dropout=0.0, seed=SEED, hp=None, verbose=True):
    """Cross-fitted gate. One dropout draw is shared by every fold and the
    refit, so a row's training text is the same wherever it is used. Each fold
    gets its own vectoriser, so out-of-fold posteriors are fully out of sample."""
    train = train.reset_index(drop=True)
    text = slot_dropout(train["clean"], slot_map, dropout, seed)
    strat = (train["sentiment"] + "_" + train["language"]).values
    keys = train["key"].values
    n, E, C = len(train), len(EXPERT_NAMES), len(CLASSES)
    P, lp = np.zeros((n, E, C)), np.zeros((n, E))
    fold_id = np.full(n, -1)
    folds = StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=seed)
    for f, (i_fit, i_out) in enumerate(folds.split(np.zeros(n), strat, groups=keys)):
        assert not set(keys[i_fit]) & set(keys[i_out]), "a split key straddles folds"
        vec_f = make_vectorizer(hp)
        X_f = vec_f.fit_transform(text.iloc[i_fit])
        ex_f, lc_f = fit_members(X_f, train.iloc[i_fit], algos, other_weight, hp)
        P[i_out], lp[i_out] = posteriors(ex_f, lc_f, vec_f.transform(train["clean"].iloc[i_out]))
        fold_id[i_out] = f
        if verbose:
            print(f"    fold {f + 1}/{k}: fit {len(i_fit):,} rows, out-of-fold {len(i_out):,}",
                  flush=True)
    assert (fold_id >= 0).all(), "a row received no out-of-fold posterior"
    G = gate_inputs(P, lp, train["clean"])
    W = fit_gate(G, P, np.searchsorted(CLASSES, train["sentiment"].values))
    stacker = fit_stacker(P, lp, train["clean"], train["sentiment"].values)
    vec = make_vectorizer(hp)
    X = vec.fit_transform(text)
    experts, lang_clf = fit_members(X, train, algos, other_weight, hp)
    return {"vectorizer": vec, "experts": experts, "lang_clf": lang_clf, "gate_W": W,
            "stacker": stacker,
            "gate_fit_inputs": {"G": G, "P": P, "lp": lp, "rows": train},
            "fold_id": fold_id, "X": X}      # X: the refit training matrix, for baselines


# A4 (D-26): the class decision multipliers stay at 1.0 (no guarded point gained
# +0.003). W4 (D-27): the review threshold is the DEFAULT REVIEW BUDGET, the
# highest threshold that flags at most 5% of rows with a flag precision of at
# least 3x the base error rate, on the unmultiplied calibrated confidence. It
# must equal review_curve.json's default_threshold (train_moe.py checks).
CLASS_MULTIPLIERS = (1.0, 1.0, 1.0)        # in CLASSES order: negative, neutral, positive
# A5 (D-28): the combiner is a logistic-regression stacker over the cross-fitted
# out-of-fold posteriors, replacing the softmax gate. The gate is still fitted
# (it is cheap) for comparison, but no bundle built from the recipe uses it.
COMBINER = "stacker"
STACKER_C = 1.0
REVIEW_THRESHOLD = 0.63


def to_model(fit, slot_map=None, emoji_slots=None, phrases=(), slang=None, combiner=None):
    """Wrap a fit result as the bundle class the app loads, with the recipe's
    combiner, decision multipliers and review threshold stored in it. Pass
    combiner="gate" only to compare against the pre-A5 combiner."""
    combiner = combiner or COMBINER
    return SoftGatedMoE(vectorizer=fit["vectorizer"], lang_clf=fit["lang_clf"],
                        experts=fit["experts"], expert_names=EXPERT_NAMES,
                        gate_W=fit["gate_W"], classes=CLASSES, slang=slang or {},
                        slot_map=slot_map or {}, emoji_slots=emoji_slots or {},
                        phrases=tuple(phrases), review_threshold=REVIEW_THRESHOLD,
                        class_multipliers=tuple(CLASS_MULTIPLIERS), combiner=combiner,
                        stacker=fit.get("stacker") if combiner == "stacker" else None)
