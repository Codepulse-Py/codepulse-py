"""Score the fine-tuned fusion classifier's predictions (#15, §6.5).

The Colab notebook (``notebooks/finetune_fusion.ipynb``) writes
``predictions_<split>_e<epoch>.csv`` for every epoch of a run. Each row holds an
item id, the label with the highest probability, and the probability of each of
the 8 labels. This module scores those rows exactly as Baselines A and B are
scored:

- the same items and truth (``evaluation.baseline_rules.evaluation_frame``);
- the unflagged windows weighted up to the population they were drawn from;
- a duplicate view of a moment that another item already caught is not a miss.

Round *k* tests on 2021 fold *k*, so it is paired with Baseline A and Baseline B
on the same test items.

**Epoch.** The number of epochs is chosen per round on the validation fold
(*k* + 1) only, the way Baseline B chooses its hyper-parameters. The test fold
never takes part in the choice. The fixed last epoch (the issue's recipe) is
reported as well.
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from annotation.codebook import LABELS
from evaluation.metrics import MISCONCEPTIONS, macro_f1, mean_sd, per_class

PRED_FILE = re.compile(r"^predictions_(?P<split>val|test|heldout_2019)(?:_e(?P<epoch>\d+))?\.csv$")
RUN_DIR = re.compile(
    r"^fold(?P<fold>\d)_(?P<variant>fusion|ast_only|behaviour_only)(?P<syn>_syn)?$"
)


def read_predictions(path: Path) -> pd.DataFrame:
    """One row per item: ``id``, ``pred`` and ``p_<label>`` for the 8 labels."""
    pred = pd.read_csv(path, keep_default_na=False)
    missing = {"id", "pred", *(f"p_{lab}" for lab in LABELS)} - set(pred.columns)
    if missing:
        raise ValueError(f"{path}: missing columns {sorted(missing)}")
    bad = set(pred.pred) - set(LABELS)
    if bad:
        raise ValueError(f"{path}: unknown labels {sorted(bad)}")
    return pred


def score(items: pd.DataFrame, pred: pd.DataFrame) -> dict:
    """Weighted per-class scores for the items that have a prediction.

    ``items`` is the evaluation frame (``item_id``, ``truth``, ``weight``,
    ``covered``). Every predicted id must be one of its items, and no id may
    appear twice.
    """
    if pred.id.duplicated().any():
        raise ValueError("duplicate item ids in the predictions")
    part = items.set_index("item_id").loc[pred.id]  # raises KeyError on an unknown id
    rows = per_class(list(part.truth), list(pred.pred), list(part.weight), list(part.covered))
    conf = pred[[f"p_{lab}" for lab in LABELS]].max(axis=1)
    return {
        "items": len(pred),
        "per_class": rows,
        "macro_f1": macro_f1(rows),
        "accuracy_unweighted": float((part.truth.to_numpy() == pred.pred.to_numpy()).mean()),
        "predicted_positive": int((pred.pred != "NONE").sum()),
        "mean_confidence": float(conf.mean()),
    }


def find_runs(root: Path) -> dict[tuple[str, int], Path]:
    """``(variant, fold) -> run directory`` for every ``fold{k}_{variant}[_syn]`` folder."""
    runs = {}
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        m = RUN_DIR.match(d.name)
        if m:
            variant = m["variant"] + (m["syn"] or "")
            runs[(variant, int(m["fold"]))] = d
    return runs


def summarise(rounds: list[dict], key: str = "test") -> dict:
    """Mean ± sd over the rounds of per-class precision, recall, F1 and macro-F1."""
    per = {}
    for c in MISCONCEPTIONS:
        vals = {
            m: [r[key]["per_class"].get(c, {}).get(m) for r in rounds]
            for m in ("precision", "recall", "f1")
        }
        if any(v is not None for v in vals["precision"] + vals["recall"]):
            per[c] = {m: mean_sd(v) for m, v in vals.items()}
    return {
        "rounds": len(rounds),
        "per_class": per,
        "macro_f1": mean_sd([r[key]["macro_f1"] for r in rounds]),
    }


def prediction_files(run_dir: Path) -> dict[int, dict[str, Path]]:
    """``epoch -> split -> file``. A file without an epoch (the round 0 pilot) is epoch 0."""
    out: dict[int, dict[str, Path]] = {}
    for f in sorted(run_dir.iterdir()):
        m = PRED_FILE.match(f.name)
        if m:
            out.setdefault(int(m["epoch"] or 0), {})[m["split"]] = f
    return out


def choose_epoch(val_macro_f1: dict[int, float | None]) -> int | None:
    """The epoch with the best validation macro-F1; ties go to the fewest epochs."""
    scored = {e: f for e, f in val_macro_f1.items() if f is not None}
    if not scored:
        return None
    best = max(scored.values())
    return min(e for e, f in scored.items() if f == best)
