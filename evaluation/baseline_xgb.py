"""Baseline B: gradient-boosted trees on the window features (#13, §6.3 b).

**Items and truth** are exactly Baseline A's (``evaluation.baseline_rules``):

- the labelled candidates and unflagged windows;
- the resolved shared labels, with annotator A's labels elsewhere;
- real data only.

**Features.** Each item is described by two windows of Algorithm 2 features (52
behavioural and structural features plus the seven detector flags):

- ``at_``: the window containing the moment, the first window ending at or after
  the anchor (the flag onset, or the unflagged window itself);
- ``post_``: the first window ending at least 30 s later.

Together they cover the ±30 s the annotators saw. A window with no events does
not exist, and its features are left missing (XGBoost handles missing values
natively).

**Training.** Under the student-grouped five-fold CV (#74), round *k* does the
following:

- trains on the three folds that are neither the test fold *k* nor the tune fold
  *k* + 1;
- chooses hyper-parameters by macro-F1 on the tune fold, over a small grid;
- refits on the training folds and scores fold *k*.

Classes are balanced with sample weights. The unflagged windows' population
weights are used only for evaluation, as in Baseline A. Synthetic data is not
used: the #9 windows failed validation (#75), and the #88 synthetic gate items
are code snippets without window features.
"""

from __future__ import annotations

from itertools import product

import numpy as np
import pandas as pd

from annotation.codebook import LABELS
from evaluation.baseline_rules import K
from evaluation.metrics import macro_f1, mean_sd, per_class

ID_COLS = ["cohort", "subject", "assignment", "window_end_ms", "focus_file"]
POST_MS = 30_000
GRID = [
    {"max_depth": d, "num_boost_round": n, "eta": e}
    for d, n, e in product([2, 4], [100, 300], [0.05, 0.1])
]
SEED = 1400
CLASS = {label: i for i, label in enumerate(LABELS)}


def feature_columns(windows: pd.DataFrame) -> list[str]:
    return [c for c in windows.columns if c not in ID_COLS]


def item_features(items: pd.DataFrame, windows: pd.DataFrame) -> pd.DataFrame:
    """One row per item: ``at_*`` and ``post_*`` window features (NaN if no window)."""
    cols = feature_columns(windows)
    by_session = {
        key: g.sort_values("window_end_ms")
        for key, g in windows.groupby(["subject", "assignment"], sort=False)
    }
    rows = []
    for r in items.itertuples():
        g = by_session.get((r.subject, r.assignment))
        row = {}
        for prefix, t in (("at_", r.anchor_ms), ("post_", r.anchor_ms + POST_MS)):
            hit = None
            if g is not None:
                ends = g.window_end_ms.to_numpy()
                i = int(np.searchsorted(ends, t, side="left"))
                if i < len(ends):
                    hit = g.iloc[i]
            for c in cols:
                row[prefix + c] = float(hit[c]) if hit is not None else np.nan
        rows.append(row)
    return pd.DataFrame(rows, index=items.index)


def _balanced(y: np.ndarray) -> np.ndarray:
    counts = np.bincount(y, minlength=len(LABELS)).astype(float)
    w = np.zeros_like(counts)
    present = counts > 0
    w[present] = len(y) / (present.sum() * counts[present])
    return w[y]


def fit(x: pd.DataFrame, y: pd.Series, params: dict):
    import xgboost as xgb

    yi = y.map(CLASS).to_numpy()
    d = xgb.DMatrix(x, label=yi, weight=_balanced(yi), missing=np.nan)
    p = {
        "objective": "multi:softprob",
        "num_class": len(LABELS),
        "max_depth": params["max_depth"],
        "eta": params["eta"],
        "subsample": 1.0,
        "tree_method": "hist",
        "seed": SEED,
        "nthread": 1,
        "verbosity": 0,
    }
    return xgb.train(p, d, num_boost_round=params["num_boost_round"])


def predict(model, x: pd.DataFrame) -> list[str]:
    import xgboost as xgb

    prob = model.predict(xgb.DMatrix(x, missing=np.nan))
    return [LABELS[i] for i in prob.argmax(axis=1)]


def _score(part: pd.DataFrame, pred: list[str]) -> dict:
    rows = per_class(list(part.truth), pred, list(part.weight), list(part.covered))
    return {"items": len(part), "per_class": rows, "macro_f1": macro_f1(rows)}


def shap_importance(model, x: pd.DataFrame) -> pd.Series:
    """Mean |SHAP| per feature, summed over the seven misconception classes."""
    import xgboost as xgb

    contrib = model.predict(xgb.DMatrix(x, missing=np.nan), pred_contribs=True)
    # shape (n, classes, features + bias)
    keep = [CLASS[c] for c in LABELS if c != "NONE"]
    mean_abs = np.abs(contrib[:, keep, :-1]).mean(axis=0).sum(axis=0)
    return pd.Series(mean_abs, index=x.columns)


def gain_importance(model, columns: list[str]) -> pd.Series:
    gain = model.get_score(importance_type="gain")
    return pd.Series({c: gain.get(c, 0.0) for c in columns})


def cross_validated(df: pd.DataFrame, x: pd.DataFrame) -> dict:
    """2021 five-fold CV: tune on fold k+1, test on fold k; paired with Baseline A."""
    d = df[df.cohort.astype(str) == "2021"]
    fold = pd.to_numeric(d.fold, errors="coerce")
    rounds, shap, gain = [], [], []
    for k in range(K):
        tune_k = (k + 1) % K
        train = d[~fold.isin([k, tune_k])]
        tune, test = d[fold == tune_k], d[fold == k]
        best, best_f1 = None, -1.0
        for params in GRID:
            model = fit(x.loc[train.index], train.truth, params)
            f1 = _score(tune, predict(model, x.loc[tune.index]))["macro_f1"] or 0.0
            if f1 > best_f1:
                best, best_f1 = params, f1
        model = fit(x.loc[train.index], train.truth, best)
        pred = predict(model, x.loc[test.index])
        rounds.append(
            {
                "test_fold": k,
                "tune_fold": tune_k,
                "params": best,
                "tune_macro_f1": best_f1,
                "train_items": len(train),
                "test": _score(test, pred),
                "baseline_a": _score(test, list(test.pred)),
            }
        )
        shap.append(shap_importance(model, x.loc[test.index]))
        gain.append(gain_importance(model, list(x.columns)))
    summary = {}
    for name in ("test", "baseline_a"):
        per = {}
        for c in LABELS:
            if c == "NONE":
                continue
            vals = {m: [r[name]["per_class"].get(c, {}).get(m) for r in rounds]
                    for m in ("precision", "recall", "f1")}  # fmt: skip
            if any(v is not None for v in vals["precision"] + vals["recall"]):
                per[c] = {m: mean_sd(v) for m, v in vals.items()}
        summary[name] = {
            "per_class": per,
            "macro_f1": mean_sd([r[name]["macro_f1"] for r in rounds]),
        }
    diff = [
        (r["test"]["macro_f1"] or 0) - (r["baseline_a"]["macro_f1"] or 0) for r in rounds
    ]  # fmt: skip
    shap_mean = pd.concat(shap, axis=1).mean(axis=1).sort_values(ascending=False)
    gain_mean = pd.concat(gain, axis=1).mean(axis=1).sort_values(ascending=False)
    return {
        "rounds": rounds,
        "summary": summary,
        "macro_f1_minus_baseline_a": mean_sd(diff),
        "importance": {
            "shap_mean_abs_top20": {c: float(v) for c, v in shap_mean.head(20).items()},
            "gain_top20": {c: float(v) for c, v in gain_mean.head(20).items()},
        },
    }


def held_out_2019(df: pd.DataFrame, x: pd.DataFrame, params: dict) -> dict:
    """Train on every labelled 2021 item, test on 2019 (a preview of Stage C)."""
    train = df[df.cohort.astype(str) == "2021"]
    test = df[df.cohort.astype(str) == "2019"]
    model = fit(x.loc[train.index], train.truth, params)
    return {
        "params": params,
        "test": _score(test, predict(model, x.loc[test.index])),
        "baseline_a": _score(test, list(test.pred)),
    }
