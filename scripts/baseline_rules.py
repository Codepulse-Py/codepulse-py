"""Baseline A: rule-only detector evaluation under five-fold CV (#12).

    python scripts/baseline_rules.py

Writes eval/results/baseline_rules.json and prints a summary. See docs/baseline_rules.md.

Needs: data/labels (sample, A's labels, the resolved shared labels) and, to weight the
unflagged sample, the window features and RQ1 episodes for both cohorts.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from annotation.sample import eligible_unflagged  # noqa: E402
from evaluation.baseline_rules import (  # noqa: E402
    cross_validated,
    evaluation_frame,
    held_out_2019,
    truth_labels,
)
from splits.manifest import fold_of, load_folds  # noqa: E402

LABELS = ROOT / "data" / "labels"
INTERIM = ROOT / "data" / "interim"
OUT = ROOT / "eval" / "results" / "baseline_rules.json"


def eligible_counts() -> dict[str, int]:
    counts = {}
    folds = load_folds()
    for cohort in ("2021", "2019"):
        w = pd.read_parquet(INTERIM / "features" / cohort / "windows.parquet")
        e = pd.read_parquet(INTERIM / "rq1" / cohort / "episodes.parquet")
        clean = eligible_unflagged(w, e)
        if cohort == "2021":
            for k, n in clean.subject.map(lambda s: fold_of(s, folds)).value_counts().items():
                counts[f"2021/fold{k}"] = int(n)
        else:
            counts["2019/unflagged"] = len(clean)
    return counts


def _fmt(x: dict) -> str:
    return "–" if x["mean"] is None else f"{x['mean']:.3f} ± {x['sd']:.3f}"


def main() -> int:
    read = lambda n: pd.read_csv(LABELS / n, keep_default_na=False)  # noqa: E731
    sample, a, resolved = read("sample.csv"), read("annotations_A.csv"), read("resolved_shared.csv")
    # The unflagged extension (U0001...) adds random unflagged windows, so misses are
    # estimated from both samples together. Its resolved labels are used once they exist.
    if (LABELS / "sample_ext.csv").exists() and (LABELS / "annotations_ext_A.csv").exists():
        sample = pd.concat([sample, read("sample_ext.csv")], ignore_index=True)
        a = pd.concat([a, read("annotations_ext_A.csv")], ignore_index=True)
        if (LABELS / "resolved_ext_shared.csv").exists():
            resolved = pd.concat([resolved, read("resolved_ext_shared.csv")], ignore_index=True)
    truth = truth_labels(sample, a, resolved)
    df = evaluation_frame(sample, truth, eligible_counts())
    result = {
        "baseline": "A (rule-only AST detectors, persistent flags)",
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "truth": "resolved shared labels (#11) + annotator A elsewhere; real data only",
        "items": {
            f"{k}/{c}": int(v) for (k, c), v in sample.groupby(["kind", "cohort"]).size().items()
        },
        "cv_2021": cross_validated(df),
        "held_out_2019": held_out_2019(df),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2) + "\n")

    s = result["cv_2021"]["summary"]["test"]
    print("2021, test folds (mean ± sd over 5 folds)")
    print(f"{'misconception':18} {'precision':>15} {'recall':>15} {'F1':>15} {'FP rate':>17}")
    for c, r in s["per_class"].items():
        print(f"{c:18} {_fmt(r['precision']):>15} {_fmt(r['recall']):>15} "
              f"{_fmt(r['f1']):>15} {_fmt(r['fp_rate']):>17}")  # fmt: skip
    print(f"macro-F1: {_fmt(s['macro_f1'])}")
    u = result["cv_2021"]["pooled_2021"]["unflagged"]
    print(
        f"unflagged 2021: {u['labelled_misconception']} of {u['sampled']} sampled windows labelled"
        f" a misconception; 95% upper bound on miss rate {u['miss_rate_upper_95']:.3f}"
        f" of {u['eligible_windows']} eligible windows"
    )
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
