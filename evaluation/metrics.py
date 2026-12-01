"""Classification metrics shared by every baseline and model (§6.3).

Predictions and labels are one label per evaluated item: one of the seven
misconceptions or ``NONE``. Each item may carry a weight. A sampled item stands
for the population it was drawn from: the random unflagged windows are weighted
up to all eligible unflagged windows.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from annotation.codebook import LABELS

MISCONCEPTIONS = [label for label in LABELS if label != "NONE"]


def _div(a: float, b: float) -> float | None:
    return a / b if b else None


def per_class(
    truth: Sequence[str],
    pred: Sequence[str],
    weight: Sequence[float] | None = None,
    covered: Sequence[bool] | None = None,
) -> dict[str, dict]:
    """Precision, recall, F1 and false-positive rate for each misconception.

    ``covered[i]`` marks an item whose true class was also predicted for the
    same moment by another item. Such an item is a duplicate view of that moment,
    so it is not counted as a miss. It still counts as a false positive for the
    class it predicted.
    """
    n = len(truth)
    weight = weight or [1.0] * n
    covered = covered or [False] * n
    out = {}
    for c in MISCONCEPTIONS:
        tp = fp = fn = tn = 0.0
        for t, p, w, cov in zip(truth, pred, weight, covered, strict=True):
            if p == c:
                tp, fp = (tp + w, fp) if t == c else (tp, fp + w)
            elif t == c:
                fn += 0.0 if cov else w
            else:
                tn += w
        if tp == fp == fn == 0:
            continue  # class absent from this set
        precision, recall = _div(tp, tp + fp), _div(tp, tp + fn)
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision is not None and recall is not None and precision + recall
            else (0.0 if precision is not None or recall is not None else None)
        )
        out[c] = {
            "support": tp + fn,
            "predicted": tp + fp,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "fp_rate": _div(fp, fp + tn),
        }
    return out


def macro_f1(rows: dict[str, dict], classes: Sequence[str] | None = None) -> float | None:
    """Mean F1 over the given classes that occur (support or predictions)."""
    vals = [r["f1"] for c, r in rows.items() if (classes is None or c in classes)]
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def mean_sd(values: Sequence[float | None]) -> dict:
    """Mean and sample standard deviation over folds, ignoring undefined values."""
    v = [x for x in values if x is not None]
    if not v:
        return {"mean": None, "sd": None, "folds": 0}
    m = sum(v) / len(v)
    sd = math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1)) if len(v) > 1 else 0.0
    return {"mean": m, "sd": sd, "folds": len(v)}


def zero_event_upper(n: int, confidence: float = 0.95) -> float:
    """Upper confidence bound on a rate when 0 events were seen in n trials."""
    return 1 - (1 - confidence) ** (1 / n) if n else 1.0


def rate_ci(events: int, n: int, confidence: float = 0.95) -> tuple[float, float]:
    """Clopper-Pearson (exact) confidence interval for a binomial rate."""
    from scipy.stats import beta

    if n == 0:
        return 0.0, 1.0
    alpha = 1 - confidence
    lo = 0.0 if events == 0 else float(beta.ppf(alpha / 2, events, n - events + 1))
    hi = 1.0 if events == n else float(beta.ppf(1 - alpha / 2, events + 1, n - events))
    return lo, hi
