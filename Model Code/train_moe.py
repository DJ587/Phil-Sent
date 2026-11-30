"""
train_moe.py - train and evaluate a soft-gated Mixture of Experts whose
experts are classical (non-deep-learning) ML models.

The gate is CROSS-FITTED (DECISIONS D-21): the experts train on every fit row,
the gate learns from their out-of-fold posteriors (K = 5 folds grouped by split
key), and the experts are then refit on all fit rows (moe_fit.fit_crossfit).

Which rows are fitted and which are scored is set by --eval, and scoring the
test split needs the explicit flag:

    --eval gate   (default, development) fit on the expert-train split only,
                  score the gate split. Writes to moe_output/dev_gate/.
    --eval none   fit the shippable bundle on train+gate; score nothing.
    --eval test   fit on train+gate and score the test split. Phase A6 only:
                  the test split is closed during Phase A (PHASE_A_LOG.md).

Usage
-----
    python train_moe.py --slots slang_slots.json            # development run
    python train_moe.py --slots slang_slots.json --eval none --out-dir moe_output
    python train_moe.py --algos auto                        # CV-pick each expert

Expected columns (rename with --text-col / --sent-col / --lang-col):
    Review     the raw row text, exactly as annotated
    Sentiment  Positive / Neutral / Negative   (or 3 / 2 / 1)
    Language   English / Filipino / Taglish    (NonLanguage rows are excluded)

Outputs (in --out-dir):
    moe_bundle.joblib            the model the desktop app loads
    evaluation_report.json       every number from the scored split (or meta only)
    <split>_predictions.csv      row-by-row predictions on the scored split
"""

from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path

import emoji
import joblib
import numpy as np
import pandas as pd
import scipy
import sklearn
from scipy.stats import binomtest
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.svm import LinearSVC

from corpus import (DEFAULT_DATA, DEFAULT_EMOJI_SLOTS, DEFAULT_SHEET, HERE, add_split_key,
                    lexicon_hash, load_corpus, split_fingerprint, split_three_way)
from moe_core import (ALGORITHMS, RECORD_SCHEMA_VERSION, build_vectorizer, core_hash,
                      load_emoji_slots, normalize, print_run_meta, register_phrases,
                      run_meta)
from moe_fit import (REVIEW_THRESHOLD, STACKER_C, fit_crossfit, make_expert,
                     slot_dropout, to_model)
from stats_util import family_report, mcnemar_exact

SEED = 42
K_FOLDS = 5                      # cross-fitting folds, fixed (D-21), not tuned
EXPERT_NAMES = ["english", "filipino", "taglish"]
CLASSES = np.array(["negative", "neutral", "positive"])


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def banner(msg):
    print("\n" + "=" * 72 + f"\n{msg}\n" + "=" * 72)


def load_dataset(path, sheet, text_col, sent_col, lang_col, slang):
    """Load the corpus, add the RAW-text split key (D-19), then normalise.
    No rows are dropped: near-duplicates are grouped onto one side of the split
    instead. Emoji and phrases are cleaned with the process-wide settings,
    which main() sets before calling this."""
    df = add_split_key(load_corpus(path, sheet, text_col, sent_col, lang_col))
    n0 = len(df)
    df["clean"] = df["text"].map(lambda t: normalize(t, slang))
    df = df[df["clean"].str.len() > 0]
    print(f"empty after cleaning: {n0 - len(df)} (non-zero means normalize() moved the split) | "
          f"usable: {len(df)} rows in {df['key'].nunique()} duplicate groups")
    return df.reset_index(drop=True)


def split(df):
    """60 / 20 / 20, grouped by duplicate key so near-duplicates never straddle
    the boundary, and stratified on sentiment x language (corpus.split_three_way,
    shared with bench.py)."""
    return split_three_way(df, SEED)


def choose_algorithm(X, y, lang):
    """Pick the best algorithm for one expert using 5-fold CV on that
    language's rows only. Test and gate data are never touched here."""
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=SEED)
    scores = {}
    for algo in ALGORITHMS:
        s = cross_val_score(make_expert(algo), X, y, cv=cv, scoring="f1_macro")
        scores[algo] = float(s.mean())
    best = max(scores, key=scores.get)
    pretty = ", ".join(f"{a}={v:.3f}" for a, v in scores.items())
    print(f"  {lang:9s} CV macro-F1: {pretty}  -> {best}")
    return best, scores


def mcnemar(y, pred_a, pred_b):
    """Exact McNemar (two-sided binomial on the discordant rows), ALWAYS.
    It used to switch to a chi-square approximation above 25 discordant rows:
    a test chosen by the data, which STATS_POLICY 3c forbids."""
    a, b = pred_a == y, pred_b == y
    n01, n10 = int(np.sum(a & ~b)), int(np.sum(~a & b))
    p = binomtest(n01, n01 + n10, 0.5).pvalue if n01 + n10 else 1.0
    return {"a_only_right": n01, "b_only_right": n10, "p_value": float(p)}


def bootstrap_ci(y, pred, n=1000):
    rng = np.random.default_rng(SEED)
    scores = []
    for _ in range(n):
        i = rng.integers(0, len(y), len(y))
        scores.append(f1_score(y[i], pred[i], average="macro", zero_division=0))
    return [float(np.percentile(scores, 2.5)), float(np.percentile(scores, 97.5))]


def a6_performance(path, fingerprint, slang_hash, emoji_hash):
    """PD1 (PHASE_A_LOG.md): the shipped bundle's test metrics, read from A6's results file at
    BUILD time, so a measured bundle is never hand-edited or re-pickled. Two fields, never a
    bare test score:
      expected_performance  the ten-seed estimate of the recipe (arm 1, seeds 43-52): how well
                            the method performs on new data from this distribution;
      artifact_heldout      this file's own score on seed 42's test split, which it never
                            trained on (A6 seed 42 arm 1, proven bitwise identical by P4).
    Refuses unless A6's P4 identity check passed and every A6 run carries this build's core
    hash and lexicon hashes."""
    import hashlib
    raw = Path(path).read_bytes()
    S = json.loads(raw)
    h = S["seed42_previously_scored_split"]["harness_p4"]
    if not (h and h.get("bitwise_identical") is True):
        raise SystemExit("PD1: A6's P4 identity check did not pass; no test metrics are written")
    for name, st in S["stamps"].items():
        if (st["core_hash"], st["slang_lexicon_hash"], st["emoji_lexicon_hash"]) != (
                core_hash(), slang_hash, emoji_hash):
            raise SystemExit(f"PD1: A6 run {name} used a different core or lexicon")
    if S["stamps"]["s42_recipe"]["split_fingerprint"] != fingerprint:
        raise SystemExit("PD1: A6's seed-42 run is not on this build's split")
    seeds = sorted(int(k) for k in S["per_seed"])
    if seeds != list(range(43, 53)):
        raise SystemExit(f"PD1: A6's primary seeds are {seeds}, not 43-52")
    est, s42 = S["per_arm"]["recipe"], S["seed42_previously_scored_split"]["arms"]["recipe"]
    breakdown = lambda d: {"per_class_f1": {c: d[f"f1_{c}"] for c in CLASSES},
                           "per_language_macro_f1": {e: d[f"macro_f1_{e}"] for e in EXPERT_NAMES}}
    source = {"file": Path(path).name, "sha256": hashlib.sha256(raw).hexdigest()}
    return {
        "expected_performance": {
            "what": "ten-seed estimate of the recipe on new data from this distribution: A6 arm 1, "
                    "each seed trained on its own train+gate and scored once on its own test split",
            "seeds": seeds, "macro_f1": est["macro_f1"], "accuracy": est["accuracy"],
            **breakdown(est), "source": source},
        "artifact_heldout": {
            "what": "this file's score on seed 42's test split, which it never trained on "
                    "(the split update rounds 1-3 scored repeatedly)",
            "test_fingerprint": fingerprint, "rows": s42["n"], "macro_f1": s42["macro_f1"],
            "accuracy": s42["accuracy"], **breakdown(s42), "p4_bitwise_identical": True,
            "source": source}}


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(DEFAULT_DATA),
                    help="annotated corpus (.xlsx or .csv); default: %(default)s")
    ap.add_argument("--sheet", default=DEFAULT_SHEET, help="Excel sheet to read")
    ap.add_argument("--text-col", default="Review")
    ap.add_argument("--sent-col", default="Sentiment")
    ap.add_argument("--lang-col", default="Language")
    ap.add_argument("--eval", choices=["none", "gate", "test"], default="gate",
                    help="split to score. gate (default): fit on the expert-train split, "
                         "score the gate split. none: fit the shippable bundle on "
                         "train+gate, score nothing. test: fit on train+gate, score the "
                         "test split (Phase A6 only)")
    ap.add_argument("--algos", default="english=logreg,filipino=linsvm,taglish=linsvm",
                    help="'auto' to pick each expert's algorithm by cross-validation, "
                         "or an explicit map e.g. english=logreg,filipino=linsvm,taglish=linsvm")
    ap.add_argument("--emoji-slots", default=str(DEFAULT_EMOJI_SLOTS),
                    help="emoji -> polarity slot lexicon; emoji are treated as slang")
    ap.add_argument("--slot-dropout", type=float, default=0.30,
                    help="fraction of a slang term's TRAINING occurrences replaced by its "
                         "slot token, so the model learns both the term and the slot. "
                         "0 disables; 0.30 is a declared default, not a tuned value (D-18)")
    ap.add_argument("--slots", default=None,
                    help="JSON lexicon mapping slang terms to reserved slot tokens "
                         "(applied at inference only to terms absent from the vocabulary)")
    ap.add_argument("--other-weight", type=float, default=0.25,
                    help="how much each expert also studies the OTHER languages (0 = not at all)")
    ap.add_argument("--slang", default=None, help="optional slang JSON used during training")
    ap.add_argument("--a6-summary", default=None,
                    help="PD1: A6's results file (moe_output/a6/a6_summary.json). With --eval none, "
                         "writes expected_performance and artifact_heldout into meta at build time")
    ap.add_argument("--out-dir", default=None,
                    help="default: moe_output for --eval none/test, moe_output/dev_gate for "
                         "--eval gate, so a development run never overwrites the shipped bundle")
    args = ap.parse_args()
    if args.a6_summary and args.eval != "none":
        raise SystemExit("--a6-summary is for the shipped build only (--eval none)")

    root = HERE.parent / "moe_output"
    out = Path(args.out_dir) if args.out_dir else (root / "dev_gate" if args.eval == "gate"
                                                   else root)
    out.mkdir(parents=True, exist_ok=True)
    slang = json.load(open(args.slang, encoding="utf-8")) if args.slang else {}
    slot_lex = json.load(open(args.slots, encoding="utf-8")) if args.slots else {}
    phrases = tuple(sorted(k for k in slot_lex if " " in k))
    register_phrases(phrases)          # training text; the bundle stores its own copy
    emoji_lex = load_emoji_slots(args.emoji_slots)
    print(f"emoji lexicon: {len(emoji_lex)} entries from {args.emoji_slots} "
          f"(emoji library {emoji.__version__}) | hash {lexicon_hash(emoji_lex)}")
    print(f"slang lexicon: {len(slot_lex)} entries ({len(phrases)} multi-word, glued into "
          f"one token) | hash {lexicon_hash(slot_lex)}")

    banner("1. Load and split")
    df = load_dataset(args.data, args.sheet, args.text_col, args.sent_col, args.lang_col, slang)
    tr, gt, te = split(df)
    fingerprint = split_fingerprint(te["key"])
    n_split = {"expert_train": len(tr), "gate": len(gt), "test": len(te)}
    if args.eval == "gate":
        fit_df, ev, ev_name = tr, gt, "gate"
    else:
        fit_df = pd.concat([tr, gt], ignore_index=True)
        ev, ev_name = (te, "test") if args.eval == "test" else (None, None)
    if ev is not None:
        assert not set(fit_df["key"]) & set(ev["key"]), "a split key is in both fit and eval rows"
    eval_fp = split_fingerprint(ev["key"]) if ev is not None else None
    meta_stamp = run_meta(te["key"], slot_lex, emoji_lex, extra={
        "script": "train_moe", "split": "60/20/20", "eval": args.eval,
        "eval_fingerprint": eval_fp, "fit_rows": len(fit_df),
        "eval_rows": len(ev) if ev is not None else 0,
        "gate_fit": f"crossfit K={K_FOLDS}"})
    if args.eval != "test":
        del te                         # closed: only its keys were used, for the stamp
    print(f"expert-train: {n_split['expert_train']} | gate: {n_split['gate']} | "
          f"test: {n_split['test']} | split fingerprint {fingerprint}")
    print(f"--eval {args.eval}: fitting on {len(fit_df):,} rows"
          + (f", scoring the {ev_name} split ({len(ev):,} rows, {eval_fp})" if ev is not None
             else ", scoring nothing"))
    print_run_meta(meta_stamp)
    print(pd.crosstab(df["language"], df["sentiment"], margins=True))

    banner("2. Algorithms")
    # every slang key as it appears after normalisation: phrases are one token
    slot_map = {k.replace(" ", "_"): v for k, v in slot_lex.items()}
    dropout = args.slot_dropout if args.slots else 0.0
    if args.algos == "auto":
        # CV inside the fit rows only; neither the scored split nor test is touched
        vec0 = build_vectorizer()
        X0 = vec0.fit_transform(slot_dropout(fit_df["clean"], slot_map, dropout))
        algos, cv_scores = {}, {}
        for lang in EXPERT_NAMES:
            m = (fit_df["language"] == lang).values
            algos[lang], cv_scores[lang] = choose_algorithm(X0[m], fit_df.loc[m, "sentiment"], lang)
        del vec0, X0
    else:
        algos = dict(pair.split("=") for pair in args.algos.split(","))
        cv_scores = {}
    print("  " + "  ".join(f"{e} -> {algos[e]}" for e in EXPERT_NAMES))

    banner(f"3. Cross-fitted experts and gate (K = {K_FOLDS})")
    if dropout > 0:
        # D-18: slot tokens must appear in TRAINING text, or the vectoriser has
        # no feature for them and substituting at inference equals deleting.
        print(f"slot dropout {dropout:.0%} applied to {len(slot_map)} slang terms "
              f"(phrases included) in the fit rows")
    fit = fit_crossfit(fit_df, k=K_FOLDS, algos=algos, other_weight=args.other_weight,
                       slot_map=slot_map, dropout=dropout, seed=SEED)
    vec, experts = fit["vectorizer"], fit["experts"]
    print(f"feature columns: {fit['X'].shape[1]:,} | gate parameters learned: {fit['gate_W'].size}")
    if args.slots:
        word_vocab = dict(vec.transformer_list)["word"].vocabulary_
        slot_tokens = sorted({v.lower() for v in slot_lex.values()})
        learned = [s for s in slot_tokens if s in word_vocab]
        print(f"slot tokens with a learned feature: {len(learned)}/{len(slot_tokens)} {learned}")
        glued = [p for p in slot_map if "_" in p and p in word_vocab]
        print(f"glued phrases with a learned feature: {len(glued)}/{len(phrases)}")

    # phrases go in slot_map as glued tokens (unknown-only, D-6) and the bundle
    # keeps its own phrase list, so the app cleans text exactly as training did
    model = to_model(fit, slot_map=slot_map, emoji_slots=emoji_lex, phrases=phrases,
                     slang=slang)
    print(f"slot lexicon: {len(model.slot_map)} terms, {len(model.phrases)} of them glued phrases")

    # the stacker's coefficients (A5): it has no language prior, so its weights are
    # interpretable. The language posteriors sum to 1, so only the spread across
    # their three columns is identified; compare it with the expert block's.
    lang_cols = [f"lang_{e}" for e in EXPERT_NAMES]
    coef = pd.DataFrame(model.stacker.coef_, index=model.stacker.classes_,
                        columns=[f"P_{e}_{c}" for e in EXPERT_NAMES for c in CLASSES]
                        + lang_cols + ["length"])
    spread = pd.DataFrame({
        "language_posteriors": coef[lang_cols].max(axis=1) - coef[lang_cols].min(axis=1),
        "expert_posteriors": coef.iloc[:, :9].max(axis=1) - coef.iloc[:, :9].min(axis=1)})
    print(f"\ncombiner: {model.combiner} (C = {STACKER_C}); coefficient spread within each block:")
    print(spread.round(3))

    report = {"cv_scores": cv_scores, "stacker_coefficient_spread": spread.round(4).to_dict()}
    metrics = {}
    if ev is not None:
        banner(f"4. Baselines on the same features (one model, no routing)")
        pooled = make_expert("logreg").fit(fit["X"], fit_df["sentiment"])   # recipe calibration
        strongest = LinearSVC(C=0.5, class_weight="balanced", random_state=SEED).fit(
            fit["X"], fit_df["sentiment"])

        banner(f"5. Evaluation on the {ev_name} split ({len(ev):,} rows, never fitted)")
        X_ev = vec.transform(ev["clean"])
        lang_acc = accuracy_score(ev["language"], fit["lang_clf"].predict(X_ev))
        print(f"language accuracy on the {ev_name} split: {lang_acc:.3f}")
        y = ev["sentiment"].values
        preds, weights = {}, {}
        for mode in ["learned", "gate", "lang", "hard"]:
            probs, w, _, _ = model.blend(ev["text"].tolist(), mode=mode)
            # the app's decision rule: label from the multipliers, confidence unmultiplied
            k, conf = model.decide(probs)
            preds[mode], weights[mode] = CLASSES[k], w
            if mode == "learned":
                conf_learned = conf             # the confidence the review queue uses
        preds["pooled"] = pooled.predict(X_ev)
        preds["svm"] = strongest.predict(X_ev)
        for e in EXPERT_NAMES:
            preds[f"only_{e}"] = experts[e].predict(X_ev)

        names = {"learned": "Stacker (shipped combiner)",
                 "gate": "Soft gate, language prior (pre-A5)", "lang": "Soft MoE (language gate)",
                 "hard": "Hard routing (old style)", "pooled": "Pooled single model",
                 "svm": "Single word+char SVM",
                 **{f"only_{e}": f"{e.title()} expert alone" for e in EXPERT_NAMES}}
        rows = []
        for k, p in preds.items():
            r = {"system": names[k], "accuracy": accuracy_score(y, p),
                 "macro_f1": f1_score(y, p, average="macro", zero_division=0)}
            for lang in EXPERT_NAMES:
                m = ev["language"].values == lang
                r[f"f1_{lang}"] = (f1_score(y[m], p[m], average="macro", zero_division=0)
                                   if m.any() else np.nan)
            rows.append(r)
        table = pd.DataFrame(rows).sort_values("macro_f1", ascending=False)
        print(table.to_string(index=False, float_format=lambda v: f"{v:.4f}"))

        print("\nPer-class report, Soft MoE (learned gate):")
        print(classification_report(y, preds["learned"], digits=3, zero_division=0))
        cm = confusion_matrix(y, preds["learned"], labels=CLASSES)
        print("Confusion matrix (rows = true, cols = predicted):")
        print(pd.DataFrame(cm, index=CLASSES, columns=CLASSES))

        ci = bootstrap_ci(y, preds["learned"])
        print(f"\n95% bootstrap CI for learned-gate macro-F1: [{ci[0]:.3f}, {ci[1]:.3f}]")

        # Exploratory on a single split. The primary test for the architecture
        # claim is A6's five-seed paired Wilcoxon (STATS_POLICY rule 1).
        vs_svm = mcnemar(y, preds["learned"], preds["svm"])
        print(f"\nMoE vs single word+char SVM on the {ev_name} split (exact McNemar, one "
              f"split, exploratory): MoE-only-right={vs_svm['a_only_right']} "
              f"SVM-only-right={vs_svm['b_only_right']} p={vs_svm['p_value']:.4f}")
        exploratory = {"stacker vs pooled single model": mcnemar_exact(y, preds["learned"], preds["pooled"]),
                       "stacker vs pre-A5 gate": mcnemar_exact(y, preds["learned"], preds["gate"]),
                       "stacker vs hard routing": mcnemar_exact(y, preds["learned"], preds["hard"])}
        print("\n".join(family_report(exploratory)))

        # The shipped combiner is the stacker, which has no gate weights. The pre-A5
        # gate is kept for comparison; its table is collapse detection only, and its
        # language routing comes from the prior (D-2 reversed, A5c).
        banner("6. Pre-A5 gate, comparison only: has it collapsed?")
        W_gate = weights["gate"]
        gate_usage = pd.DataFrame(W_gate, columns=EXPERT_NAMES)
        gate_usage["true_language"] = ev["language"].values
        usage = gate_usage.groupby("true_language")[EXPERT_NAMES].mean()
        print(f"pre-A5 gate: mean weight per expert on the {ev_name} split, by TRUE language:")
        print(usage.round(3))
        overall = gate_usage[EXPERT_NAMES].mean()
        if overall.max() > 0.85:
            print(f"WARNING: '{overall.idxmax()}' receives {overall.max():.0%} of all weight "
                  "(expert collapse). Report this honestly; it is a finding.")
        metrics = {f"{ev_name}_macro_f1_learned": float(f1_score(y, preds["learned"],
                                                                  average="macro"))}
        report.update({"language_accuracy": lang_acc, "results": table.to_dict(orient="records"),
                       "confusion_matrix_learned": cm.tolist(), "classes": CLASSES.tolist(),
                       "bootstrap_ci_learned": ci,
                       "mcnemar": {"learned_vs_svm_exploratory": vs_svm,
                                   "exploratory": exploratory},
                       "pre_a5_gate_usage_by_language": usage.round(4).to_dict()})

    banner("7. Save")
    # W4: the review-queue budget curve the app uses for live error-capture
    # estimates. It is estimated on validation rows (review_queue_w4.py), so the
    # default threshold must agree with the recipe's.
    with open(HERE / "review_curve.json", encoding="utf-8") as fh:
        curve = json.load(fh)
    if abs(curve["default_threshold"] - REVIEW_THRESHOLD) > 1e-9:
        raise SystemExit(f"review_curve.json default {curve['default_threshold']} != recipe "
                         f"REVIEW_THRESHOLD {REVIEW_THRESHOLD}: re-run review_queue_w4.py")
    model.meta = {
        "created": datetime.datetime.now().isoformat(timespec="seconds"),
        "model_version": "2.0.0",            # Phase B: stacker, schema v2 (D-28)
        "sklearn_version": sklearn.__version__, "scipy_version": scipy.__version__,
        "emoji_version": emoji.__version__,     # emoji names = lexicon keys; verify at load
        "core_hash": core_hash(),               # the moe_core.py this bundle was trained with
        "training_data": f"{Path(args.data).name} [{args.sheet}]",
        "eval": args.eval, "gate_fit": f"crossfit K={K_FOLDS}",
        "fit_rows": len(fit_df), "eval_fingerprint": eval_fp,
        "algorithms": algos, "other_weight": args.other_weight,
        "slot_terms": len(slot_lex),
        "slot_phrases": len(phrases),
        "emoji_slot_terms": len(emoji_lex),
        "slot_dropout": dropout,
        "combiner": model.combiner, "stacker_C": STACKER_C,            # A5, D-28
        "schema_version": RECORD_SCHEMA_VERSION,                       # D1: record schema
        "class_multipliers": list(model.class_multipliers),   # A4, D-26
        "review_threshold": model.review_threshold,           # W4, D-27: the default budget
        "review_curve": {k: curve[k] for k in ("default_threshold", "base_error_rate",
                                               "budget_curve", "what")}
                        | {"stamp_core_hash": curve["stamp"]["core_hash"],
                           "stamp_train_gate": curve["stamp"]["train_gate_fingerprint"]},
        # STATS_POLICY rule 3: quote all three beside any number from this run
        "split_fingerprint": fingerprint,
        "slang_lexicon_hash": lexicon_hash(slot_lex),
        "emoji_lexicon_hash": lexicon_hash(emoji_lex),
        "split_sizes": n_split,
        **metrics,
    }
    if args.a6_summary:                                # PD1: never a bare test_macro_f1
        model.meta.update(a6_performance(args.a6_summary, fingerprint, lexicon_hash(slot_lex),
                                         lexicon_hash(emoji_lex)))
        print(f"PD1: meta carries expected_performance (seeds 43-52) and artifact_heldout "
              f"(seed 42's test split), from {args.a6_summary}")
    joblib.dump(model, out / "moe_bundle.joblib", compress=3)
    report = {"meta": model.meta, "run_meta": meta_stamp, **report}
    with open(out / "evaluation_report.json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=float)
    saved = ["evaluation_report.json"]
    if ev is not None:
        pred_df = ev[["text", "language", "sentiment"]].copy()
        for k in ["learned", "gate", "hard", "pooled", "svm"]:
            pred_df[f"pred_{k}"] = preds[k]
        pred_df["confidence_learned"] = conf_learned.round(4)
        # the record fields the app shows, schema v2 (signed contributions)
        recs = pd.DataFrame(model.predict_records(ev["text"].tolist()))
        for col in ["strongest_contributor"] + [f"contrib_{e}" for e in EXPERT_NAMES]:
            pred_df[col] = recs[col].values
        pred_df.to_csv(out / f"{ev_name}_predictions.csv", index=False, encoding="utf-8-sig")
        saved.append(f"{ev_name}_predictions.csv")

    size_mb = (out / "moe_bundle.joblib").stat().st_size / 1e6
    import hashlib
    sha = hashlib.sha256((out / "moe_bundle.joblib").read_bytes()).hexdigest()
    (out / "moe_bundle.joblib.sha256").write_text(f"{sha}  moe_bundle.joblib\n", encoding="utf-8")
    print(f"saved {out/'moe_bundle.joblib'} ({size_mb:.1f} MB), {', '.join(saved)}")
    print(f"SHA-256 {sha}")


if __name__ == "__main__":
    main()
