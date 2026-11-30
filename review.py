"""The review queue (UI_SPEC.md step 4; D-27): a ranked list with a budget, not a binary flag.

The program ranks every comment by confidence, least confident first. The user chooses how
many to read. Beside each budget is a live estimate, read from the bundle's
meta["review_curve"] (share of a file reviewed -> share of its errors caught, and precision)
and interpolated at budget / file size. It is labelled as an estimate: the curve comes from the
training corpus, not from the user's file."""
from __future__ import annotations

import math

BUDGETS = (100, 500, 1000)


def default_budget(records: list[dict], threshold: float) -> int:
    """The comments below the review threshold: a default, not a hard boundary."""
    return sum(1 for r in records if r["sentiment"] is not None and r["confidence"] < threshold)


def ranks(records: list[dict]) -> list[int | None]:
    """Rank of each comment by confidence, least confident first; None if not analyzed.
    Ties keep file order, so the ranking is stable."""
    conf = [r["confidence"] for r in records]
    # sorted() is stable and the indices go in in file order, so ties keep file order
    order = sorted((i for i, r in enumerate(records) if r["sentiment"] is not None),
                   key=conf.__getitem__)
    out: list[int | None] = [None] * len(records)
    for rank, i in enumerate(order):
        out[i] = rank
    return out


def estimate(curve: dict | None, budget: int, n_analyzed: int) -> dict | None:
    """{"share": reviewed share, "caught": share of errors caught, "precision": share of the
    reviewed comments likely to be wrong, "wrong": expected number of them} or None."""
    if not curve or n_analyzed <= 0 or budget <= 0:
        return None
    pts = sorted(((p["share"], p["errors_caught"], p["precision"]) for p in curve["budget_curve"]))
    share = min(1.0, budget / n_analyzed)
    if share <= pts[0][0]:
        s0, c0, p0 = 0.0, 0.0, pts[0][2]
        s1, c1, p1 = pts[0]
    else:
        lo = max(i for i, p in enumerate(pts) if p[0] <= share)
        hi = min(lo + 1, len(pts) - 1)
        (s0, c0, p0), (s1, c1, p1) = pts[lo], pts[hi]
    f = 0.0 if s1 == s0 else (share - s0) / (s1 - s0)
    caught = c0 + f * (c1 - c0)
    precision = p0 + f * (p1 - p0)
    reviewed = min(budget, n_analyzed)
    return {"share": share, "caught": min(1.0, caught), "precision": precision,
            "wrong": int(math.floor(precision * reviewed + 0.5))}
