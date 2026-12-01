"""Baseline A: the rule-only AST detectors, evaluated against the verified labels (#12).

**Prediction.** At a moment where a detector's flag persists (a persistent
candidate episode, #8), Baseline A predicts that detector's misconception. At an
unflagged moment it predicts NONE. This is the detectors exactly as they run,
with no learning, so nothing is fitted on any fold.

**Ground truth.** The final labels of the verification sample (#10, #11):

- the resolved labels for the 123 shared items;
- annotator A's labels for the rest.

Synthetic items are never evaluated.

**Population weights.** All persistent candidates are labelled, so each has
weight 1. The unflagged windows are a random sample per fold (2021) or per
cohort (2019). Each is weighted by eligible ÷ sampled windows in its stratum, so
the false-positive rate refers to all eligible moments, not to the sample.

**Duplicates.** Several detectors can flag the same moment, giving one item per
detector. An item whose true class differs from its own detector, but whose
true class *was* flagged at the same moment (same session, ±30 s) by another
item, is not counted as a miss. That moment's hit is already counted on the
other item.

**Recall.** Detector misses can only be seen in unflagged windows. Their rate is
estimated from the sampled unflagged windows (main sample plus the unflagged
extension sample), with an exact 95% interval, and scaled to the eligible windows.
"""

from __future__ import annotations

import pandas as pd

from evaluation.metrics import (
    MISCONCEPTIONS,
    macro_f1,
    mean_sd,
    per_class,
    rate_ci,
    zero_event_upper,
)

COVER_MS = 30_000
K = 5


def truth_labels(sample: pd.DataFrame, a: pd.DataFrame, resolved: pd.DataFrame) -> pd.Series:
    final = dict(zip(a.item_id, a.label, strict=True))
    final.update(dict(zip(resolved.item_id, resolved.label, strict=True)))
    return sample.item_id.map(final)


def evaluation_frame(
    sample: pd.DataFrame, truth: pd.Series, eligible: dict[str, int]
) -> pd.DataFrame:
    """One row per labelled item, with prediction, truth, weight and duplicate cover.

    ``eligible`` maps a stratum of unflagged windows (e.g. ``2021/fold3``,
    ``2019/unflagged``) to its number of eligible windows.
    """
    df = sample.copy()
    df["truth"] = truth.values
    df["pred"] = df.detector.where(df.kind == "candidate", "NONE").replace("", "NONE")
    sampled = df[df.kind == "unflagged"].groupby("stratum").size()
    df["weight"] = [
        eligible[s] / sampled[s] if k == "unflagged" else 1.0
        for k, s in zip(df.kind, df.stratum, strict=True)
    ]
    cand = df[df.kind == "candidate"]
    covered = []
    for r in df.itertuples():
        if r.truth in ("NONE", r.pred):
            covered.append(False)
            continue
        near = cand[
            (cand.subject == r.subject)
            & (cand.assignment == r.assignment)
            & (cand.detector == r.truth)
            & ((cand.anchor_ms - r.anchor_ms).abs() <= COVER_MS)
            & (cand.item_id != r.item_id)
        ]
        covered.append(bool(len(near)))
    df["covered"] = covered
    return df


def _score(part: pd.DataFrame) -> dict:
    rows = per_class(
        list(part.truth), list(part.pred), list(part.weight), list(part.covered)
    )  # fmt: skip
    unweighted = per_class(list(part.truth), list(part.pred), None, list(part.covered))
    n_unflagged = int((part.kind == "unflagged").sum())
    missed = int(((part.kind == "unflagged") & (part.truth != "NONE")).sum())
    eligible = float(part.loc[part.kind == "unflagged", "weight"].sum())
    lo, hi = rate_ci(missed, n_unflagged)
    return {
        "items": len(part),
        "per_class": rows,
        "macro_f1": macro_f1(rows),
        "per_class_unweighted": unweighted,
        "unflagged": {
            "sampled": n_unflagged,
            "labelled_misconception": missed,
            "eligible_windows": round(eligible),
            "miss_rate_upper_95": zero_event_upper(n_unflagged) if missed == 0 else None,
            "miss_rate": missed / n_unflagged if n_unflagged else None,
            "miss_rate_ci_95": [lo, hi],
            "missed_windows_ci_95": [round(lo * eligible), round(hi * eligible)],
        },
    }


def _fold_of(df: pd.DataFrame) -> pd.Series:
    return pd.to_numeric(df.fold, errors="coerce")


def cross_validated(df: pd.DataFrame) -> dict:
    """2021 under the five-fold CV: each round's test fold and tune (validation) fold."""
    d = df[df.cohort.astype(str) == "2021"]
    fold = _fold_of(d)
    rounds = []
    for k in range(K):
        rounds.append(
            {
                "test_fold": k,
                "tune_fold": (k + 1) % K,
                "test": _score(d[fold == k]),
                "validation": _score(d[fold == (k + 1) % K]),
            }
        )
    summary = {}
    for split in ("test", "validation"):
        per = {}
        for c in MISCONCEPTIONS:
            vals = {m: [r[split]["per_class"].get(c, {}).get(m) for r in rounds]
                    for m in ("precision", "recall", "f1", "fp_rate")}  # fmt: skip
            if any(v is not None for v in vals["precision"] + vals["recall"]):
                per[c] = {m: mean_sd(v) for m, v in vals.items()}
        summary[split] = {
            "per_class": per,
            "macro_f1": mean_sd([r[split]["macro_f1"] for r in rounds]),
        }
    return {"rounds": rounds, "summary": summary, "pooled_2021": _score(d)}


def held_out_2019(df: pd.DataFrame) -> dict:
    """2019 is never in any fold; reported here for reference (Stage C uses it)."""
    return _score(df[df.cohort.astype(str) == "2019"])
