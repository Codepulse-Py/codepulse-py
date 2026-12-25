"""Score the v2 fine-tunes against v1 and the baselines (docs/finetune_v2.md).

    python scripts/score_v2.py [RUNS_DIR] [--locked] [--indentation-rule]

RUNS_DIR (default data/interim/runs_v2) holds ``<model>_<syn|real>/fold{k}_{val,test}_e{n}.csv``
and ``final_<model>/locked.csv`` from notebooks/finetune_v2.py.

- **Choice** (validation only): per round, the configuration and epoch with the best validation
  macro-F1; for the final model, the best macro-F1 on the five validation folds pooled. Ties go to
  the lower log loss.
- **2021 test**: mean ± sd over the rounds, and the five test folds pooled, on the items of v1.
- **2019 locked half**: only with ``--locked``, once, after the final model is chosen.

Windows without a detector flag are answered NONE, as in the live system. With
``--indentation-rule``, ``annotation.moves`` answers the indentation candidates and the model the
others. Writes eval/results/fusion_v2.json, or fusion_v2_rule.json with the rule.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from annotation.moves import TRIED  # noqa: E402
from evaluation import fusion_scores as fs  # noqa: E402
from evaluation.metrics import macro_f1, mean_sd, per_class  # noqa: E402
from scripts.baseline_xgb import _labelled  # noqa: E402

RUNS = ROOT / "data" / "interim" / "runs_v2"
SPLIT = ROOT / "data" / "split_2019_v2.json"
OUT = ROOT / "eval" / "results" / "fusion_v2.json"
DEPTHS = ROOT / "data" / "indentation_depths.csv"
FILE = re.compile(r"^fold(\d)_(val|test)_e(\d)\.csv$")


def scored(part: pd.DataFrame, pred: dict[str, str]) -> dict:
    """All items of ``part``; those that the model was not asked about are NONE."""
    unasked = set(part.item_id[part.kind == "candidate"]) - set(pred)
    if unasked:
        raise ValueError(f"{len(unasked)} candidates have no prediction")
    got = [pred.get(i, "NONE") for i in part.item_id]
    rows = per_class(list(part.truth), got, list(part.weight), list(part.covered))
    return {"macro_f1": macro_f1(rows), "per_class": rows}


def with_rule(p: pd.DataFrame, depths: dict[str, int]) -> pd.DataFrame:
    """The predictions with the indentation candidates (the keys of ``depths``) by the rule."""
    rule = [
        ("indentation_scope" if depths[i] >= TRIED else "NONE") if i in depths else label
        for i, label in zip(p.id, p.pred, strict=True)
    ]
    return p.assign(pred=rule)


def log_loss(p: pd.DataFrame) -> float:
    right = [r[f"p_{r['label']}"] for r in p.to_dict("records")]
    return float(-np.log(np.clip(right, 1e-6, 1)).mean())


def bootstrap(part: pd.DataFrame, pred: dict[str, str], n: int = 2000) -> list[float]:
    """95% interval of the macro-F1, resampling students."""
    rng = np.random.default_rng(1400)
    groups = [g for _, g in part.groupby("subject")]
    vals = []
    for _ in range(n):
        again = pd.concat([groups[i] for i in rng.integers(0, len(groups), len(groups))])
        vals.append(scored(again, pred)["macro_f1"] or 0.0)
    return [float(x) for x in np.percentile(vals, [2.5, 97.5])]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="?", type=Path, default=RUNS)
    ap.add_argument("--locked", action="store_true")
    ap.add_argument("--indentation-rule", action="store_true")
    args = ap.parse_args()
    depths = {}
    if args.indentation_rule:
        depths = pd.read_csv(DEPTHS).set_index("item_id").depths.to_dict()
    out = OUT.with_name("fusion_v2_rule.json") if args.indentation_rule else OUT
    df = _labelled()
    fold = pd.to_numeric(df.fold, errors="coerce")
    preds: dict = {}  # (configuration, epoch) -> split -> round -> predictions
    for d in sorted(p for p in args.runs.iterdir() if p.is_dir()):
        for f in sorted(d.iterdir()):
            if m := FILE.match(f.name):
                key = (d.name, int(m[3]))
                preds.setdefault(key, {}).setdefault(m[2], {})[int(m[1])] = with_rule(
                    fs.read_predictions(f), depths
                )
    whole = {c: v for c, v in preds.items() if len(v["val"]) == len(v["test"]) == 5}

    def fold_score(p, split, k):
        want = (k + 1) % 5 if split == "val" else k
        return scored(df[fold == want], dict(zip(p.id, p.pred, strict=True)))["macro_f1"]

    table, best = {}, {}
    for (name, epoch), v in whole.items():
        pooled = {}
        for split in ("val", "test"):
            every = pd.concat(v[split].values())
            pooled[split] = scored(
                df[fold.notna()], dict(zip(every.id, every.pred, strict=True))
            )  # fmt: skip
        rounds = {s: [fold_score(v[s][k], s, k) for k in range(5)] for s in ("val", "test")}
        table[f"{name}/e{epoch}"] = {
            "val_pooled": pooled["val"]["macro_f1"],
            "val_log_loss": log_loss(pd.concat(v["val"].values())),
            "val_rounds": rounds["val"],
            "test_rounds": rounds["test"],
            "test_mean_sd": mean_sd(rounds["test"]),
            "test_pooled": pooled["test"]["macro_f1"],
            "test_per_class": pooled["test"]["per_class"],
        }
        for k in range(5):
            rank = (-(rounds["val"][k] or 0), log_loss(v["val"][k]))
            if k not in best or rank < best[k][0]:
                best[k] = (rank, name, epoch)
    result: dict = {"configurations": table}
    if table:
        chosen = [whole[best[k][1:]]["test"][k] for k in range(5)]
        every = pd.concat(chosen)
        pred = dict(zip(every.id, every.pred, strict=True))
        part = df[fold.notna()]
        result["nested_2021"] = {
            "chosen": [f"{best[k][1]}/e{best[k][2]}" for k in range(5)],
            "test_mean_sd": mean_sd([fold_score(p, "test", k) for k, p in enumerate(chosen)]),
            "test_pooled": scored(part, pred),
            "pooled_95_interval": bootstrap(part, pred),
        }
        result["final_choice"] = min(
            table, key=lambda c: (-table[c]["val_pooled"], table[c]["val_log_loss"])
        )
    if args.locked:
        (path,) = args.runs.glob("final_*/locked.csv")
        p = with_rule(fs.read_predictions(path), depths)
        students = json.loads(SPLIT.read_text())["locked_test"]
        part = df[(df.cohort.astype(str) == "2019") & df.subject.isin(students)]
        flagged = part[part.kind == "candidate"]
        pred = dict(zip(p.id, p.pred, strict=True))
        rules = dict(zip(flagged.item_id, flagged.detector, strict=True))
        result["locked_2019"] = {
            "model": path.parent.name,
            "candidates": scored(flagged, pred),
            "candidates_95_interval": bootstrap(flagged, pred),
            "rules_on_candidates": scored(flagged, rules),
            "whole_population": scored(part, pred),
        }
    out.write_text(json.dumps(result, indent=1) + "\n")
    for name, t in table.items():
        sd = t["test_mean_sd"]
        print(f"{name:20} val {t['val_pooled']:.3f} (loss {t['val_log_loss']:.3f})  test pooled "
              f"{t['test_pooled']:.3f}, rounds {sd['mean']:.3f} ± {sd['sd']:.3f}")  # fmt: skip
    for part in ("nested_2021", "final_choice", "locked_2019"):
        if part in result:
            print(part, json.dumps(result[part], default=str)[:1500])
    return 0


if __name__ == "__main__":
    sys.exit(main())
