"""
stats_util.py
=============
The tests the experiment scripts report, implemented once so they follow
STATS_POLICY.md the same way everywhere. Training side only.

Rule of thumb from the policy: a raw p below 0.05 inside a family of tests is
not evidence. Every family is Holm-Bonferroni adjusted, and only the
pre-registered primary test (MoE vs the strongest classical baseline on the
full test split, in train_moe.py) is ever labelled anything but exploratory.
"""

from __future__ import annotations

import numpy as np
from scipy.stats import binomtest


def mcnemar_exact(y, pred_new, pred_old, mask=None) -> dict:
    """Exact McNemar on discordant pairs. fixed = new right & old wrong,
    broken = new wrong & old right."""
    y, a, b = np.asarray(y), np.asarray(pred_new), np.asarray(pred_old)
    if mask is not None:
        y, a, b = y[mask], a[mask], b[mask]
    ra, rb = a == y, b == y
    fixed, broken = int((ra & ~rb).sum()), int((~ra & rb).sum())
    p = binomtest(fixed, fixed + broken, 0.5).pvalue if fixed + broken else 1.0
    return {"fixed": fixed, "broken": broken, "p": float(p)}


def holm(pvalues) -> list[float]:
    """Holm-Bonferroni adjusted p-values, in the input order."""
    p = np.asarray(pvalues, dtype=float)
    m = len(p)
    order = np.argsort(p)
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, (m - rank) * p[i])
        adj[i] = min(1.0, running)
    return adj.tolist()


def family_report(tests: dict, label: str = "exploratory") -> list[str]:
    """Format a family of {name: mcnemar_exact result} with Holm-adjusted p.
    Never prints the word 'significant' for an exploratory family."""
    names = list(tests)
    adj = holm([tests[n]["p"] for n in names])
    lines = [f"   {label} family of {len(names)} tests, Holm-adjusted "
             f"(STATS_POLICY rule 4):"]
    for n, a in zip(names, adj):
        t = tests[n]
        lines.append(f"   {n:46s} fixed={t['fixed']:3d} broken={t['broken']:3d} "
                     f"p={t['p']:.4f}  p_holm={a:.4f}")
    return lines
