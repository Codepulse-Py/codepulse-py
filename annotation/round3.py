"""The third labelling sample: moments found by behaviour (mining/cues.py).

- every cue of the classes with few cases, and every error cue;
- the operator changes and moved statements with the most trial and error: these two groups are
  large and a single change is mostly a normal edit.

The students of the 2019 locked half stay apart from training, so their items are a new test set.
"""

from __future__ import annotations

import random

import pandas as pd

from splits.manifest import fold_of, load_folds

SEED = 1402
LEAST = {("int_division", "operator_changed"): 2, ("indentation_scope", "ran_at_depths"): 3}
INDENTATION = 80  # of each cohort
SHARED_SHARE = 0.20


def build_round3(cues: pd.DataFrame, locked: set[str], seed: int = SEED) -> pd.DataFrame:
    """The items to label. ``locked`` are the 2019 students kept for testing."""
    rng = random.Random(seed)
    least = [LEAST.get(k, 1) for k in zip(cues.detector, cues.rule, strict=True)]
    keep = cues[cues.cues >= least]
    moved = keep.detector == "indentation_scope"
    some = keep[moved].groupby("cohort", group_keys=False).sample(INDENTATION, random_state=seed)
    items = pd.concat([keep[~moved], some]).sample(frac=1, random_state=seed)
    items = items.reset_index(drop=True)
    folds = load_folds()
    items["kind"] = "candidate"
    items["split"] = [
        f"fold{fold_of(s, folds)}" if c == "2021" else "test" if s in locked else "train"
        for s, c in zip(items.subject, items.cohort, strict=True)
    ]
    items["shared"] = False
    for _, g in items.groupby(["detector", "cohort"]):
        k = max(1, round(SHARED_SHARE * len(g)))
        items.loc[rng.sample(list(g.index), k), "shared"] = True
    items.insert(0, "item_id", [f"R{i:04d}" for i in range(1, len(items) + 1)])
    return items
