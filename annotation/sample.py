"""The verification sample for manual annotation (#10, final proposal §3.2.1).

Two kinds of item, each a moment in a real session:

- **candidate**: every persistent candidate episode from the RQ1 miner (#8), in
  both cohorts. The 50-case gate is on *verified* cases, and the classes near
  the gate need every candidate checked, not an estimate.
- **unflagged**: a random sample of windows where no detector fired and no
  candidate episode starts within a minute. Their labels estimate how many
  genuine misconceptions the detectors miss, so recall is not judged only
  against the rules' own coverage.

Items are stratified (class x cohort for candidates; cohort x fold for
unflagged) and ordered round-robin across strata with a random order inside
each, so an annotator who stops early still has a stratified sample. A
stratified ``shared`` subset (at least 20%) is the second annotator's set (#11).
"""

from __future__ import annotations

import math
import random
from collections import defaultdict

import pandas as pd

from splits.manifest import fold_of, load_folds

SEED = 1400
UNFLAGGED = {"2021": 100, "2019": 50}
SHARED_SHARE = 0.20
CLEAR_MS = 60_000  # an unflagged window has no candidate episode starting this close


def candidate_items(episodes: pd.DataFrame, cohort: str) -> pd.DataFrame:
    p = episodes[episodes.persistent]
    return pd.DataFrame(
        {
            "kind": "candidate",
            "cohort": cohort,
            "subject": p.subject,
            "assignment": p.assignment,
            "file": p.file,
            "detector": p.detector,
            "rule": p.rule,
            "anchor_ms": p.start_ms,
            "line": p.line,
            "stratum": cohort + "/" + p.detector,
        }
    )


def eligible_unflagged(windows: pd.DataFrame, episodes: pd.DataFrame) -> pd.DataFrame:
    """Windows with edits, no detector flag, and no candidate episode within CLEAR_MS."""
    flag_cols = [c for c in windows if c.startswith("flag_")]
    clean = windows[(windows[flag_cols].sum(axis=1) == 0) & (windows.n_edits > 0)]
    starts = defaultdict(list)
    for e in episodes.itertuples():
        starts[(e.subject, e.assignment)].append(e.start_ms)
    far = [
        all(abs(r.window_end_ms - s) > CLEAR_MS for s in starts.get((r.subject, r.assignment), []))
        for r in clean.itertuples()
    ]
    return clean[far]


def unflagged_items(
    windows: pd.DataFrame, episodes: pd.DataFrame, cohort: str, n: int, rng: random.Random
) -> pd.DataFrame:
    clean = eligible_unflagged(windows, episodes)
    if cohort == "2021":
        folds = load_folds()
        clean = clean.assign(stratum=[f"2021/fold{fold_of(s, folds)}" for s in clean.subject])
    else:
        clean = clean.assign(stratum="2019/unflagged")
    per = defaultdict(list)
    for r in clean.itertuples():
        per[r.stratum].append(r)
    picked = []
    quota = math.ceil(n / len(per))
    for stratum in sorted(per):
        rows = per[stratum]
        picked += rng.sample(rows, min(quota, len(rows)))
    picked = picked[:n]
    return pd.DataFrame(
        {
            "kind": "unflagged",
            "cohort": cohort,
            "subject": [r.subject for r in picked],
            "assignment": [r.assignment for r in picked],
            "file": [r.focus_file for r in picked],
            "detector": "",
            "rule": "",
            "anchor_ms": [r.window_end_ms for r in picked],
            "line": 0,
            "stratum": [r.stratum for r in picked],
        }
    )


def interleave(items: pd.DataFrame, rng: random.Random) -> pd.DataFrame:
    """Round-robin over strata (random order within each), so any prefix is stratified."""
    groups = {
        s: g.sample(frac=1, random_state=rng.randrange(2**31)) for s, g in items.groupby("stratum")
    }
    order, i = [], 0
    while any(i < len(g) for g in groups.values()):
        for s in sorted(groups):
            if i < len(groups[s]):
                order.append(groups[s].index[i])
        i += 1
    return items.loc[order].reset_index(drop=True)


def shared_subset(items: pd.DataFrame, share: float, rng: random.Random) -> pd.Series:
    """At least ``share`` of every stratum (at least one item each) for the second annotator."""
    shared = pd.Series(False, index=items.index)
    for _, g in items.groupby("stratum"):
        k = max(1, math.ceil(share * len(g)))
        shared[rng.sample(list(g.index), k)] = True
    return shared


def build_sample(
    episodes: dict[str, pd.DataFrame],
    windows: dict[str, pd.DataFrame],
    unflagged: dict[str, int] = UNFLAGGED,
    seed: int = SEED,
) -> pd.DataFrame:
    rng = random.Random(seed)
    parts = []
    for cohort in sorted(episodes):
        parts.append(candidate_items(episodes[cohort], cohort))
        if unflagged.get(cohort):
            parts.append(unflagged_items(windows[cohort], episodes[cohort], cohort,
                                         unflagged[cohort], rng))  # fmt: skip
    items = interleave(pd.concat(parts, ignore_index=True), rng)
    items["shared"] = shared_subset(items, SHARED_SHARE, rng)
    folds = load_folds()
    items["fold"] = [
        fold_of(s, folds) if c == "2021" else ""
        for s, c in zip(items.subject, items.cohort, strict=True)
    ]
    items.insert(0, "item_id", [f"I{i:04d}" for i in range(1, len(items) + 1)])
    return items


EXT_SEED = 1401
EXT_UNFLAGGED = {"2021": 300, "2019": 300}


def build_extension(
    episodes: dict[str, pd.DataFrame],
    windows: dict[str, pd.DataFrame],
    existing: pd.DataFrame,
    unflagged: dict[str, int] = EXT_UNFLAGGED,
    seed: int = EXT_SEED,
) -> pd.DataFrame:
    """More random unflagged windows, disjoint from ``existing`` (the main sample).

    Same eligibility and strata as the main sample (2021 per CV fold, 2019 as one
    stratum), with a different seed. The detectors' miss rate is estimated from the
    union of both samples. Ids are U0001..., to keep them apart from the main
    sample's I0001....
    """
    rng = random.Random(seed)
    taken = set(
        zip(existing.subject, existing.assignment, existing.anchor_ms.astype(int), strict=True)
    )
    parts = []
    for cohort in sorted(episodes):
        if not unflagged.get(cohort):
            continue
        # oversample, then drop windows already in the main sample
        pool = unflagged_items(windows[cohort], episodes[cohort], cohort,
                               unflagged[cohort] + 200, rng)  # fmt: skip
        keep = [
            (s, a, int(t)) not in taken
            for s, a, t in zip(pool.subject, pool.assignment, pool.anchor_ms, strict=True)
        ]
        pool = pool[keep]
        per = max(1, unflagged[cohort] // pool.stratum.nunique())
        parts.append(pool.groupby("stratum", group_keys=False).head(per))
    items = interleave(pd.concat(parts, ignore_index=True), rng)
    items["shared"] = shared_subset(items, SHARED_SHARE, rng)
    folds = load_folds()
    items["fold"] = [
        fold_of(s, folds) if c == "2021" else ""
        for s, c in zip(items.subject, items.cohort, strict=True)
    ]
    items.insert(0, "item_id", [f"U{i:04d}" for i in range(1, len(items) + 1)])
    return items
