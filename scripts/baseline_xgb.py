"""Baseline B: XGBoost on the window features under five-fold CV (#13).

    python scripts/baseline_xgb.py

Writes eval/results/baseline_xgb.json and prints a summary next to Baseline A on the same
test items. See docs/baseline_xgb.md.

Needs the same inputs as scripts/baseline_rules.py.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evaluation import baseline_xgb as bx  # noqa: E402
from evaluation.baseline_rules import evaluation_frame, truth_labels  # noqa: E402
from scripts.baseline_rules import INTERIM, LABELS, eligible_counts  # noqa: E402

OUT = ROOT / "eval" / "results" / "baseline_xgb.json"


def _labelled() -> pd.DataFrame:
    read = lambda n: pd.read_csv(LABELS / n, keep_default_na=False)  # noqa: E731
    sample, a, resolved = read("sample.csv"), read("annotations_A.csv"), read("resolved_shared.csv")
    if (LABELS / "sample_ext.csv").exists():
        sample = pd.concat([sample, read("sample_ext.csv")], ignore_index=True)
        a = pd.concat([a, read("annotations_ext_A.csv")], ignore_index=True)
        if (LABELS / "resolved_ext_shared.csv").exists():
            resolved = pd.concat([resolved, read("resolved_ext_shared.csv")], ignore_index=True)
    return evaluation_frame(sample, truth_labels(sample, a, resolved), eligible_counts())


def _features(df: pd.DataFrame) -> pd.DataFrame:
    parts = []
    for cohort in ("2021", "2019"):
        items = df[df.cohort.astype(str) == cohort]
        windows = pd.read_parquet(INTERIM / "features" / cohort / "windows.parquet")
        parts.append(bx.item_features(items, windows))
    return pd.concat(parts).loc[df.index]


def _fmt(x: dict) -> str:
    return "–" if x["mean"] is None else f"{x['mean']:.3f} ± {x['sd']:.3f}"


def main() -> int:
    df = _labelled()
    x = _features(df)
    cv = bx.cross_validated(df, x)
    chosen = Counter(json.dumps(r["params"], sort_keys=True) for r in cv["rounds"])
    params = json.loads(chosen.most_common(1)[0][0])
    result = {
        "baseline": "B (XGBoost on window features)",
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "truth": "same items and labels as Baseline A; real data only",
        "features": len(x.columns),
        "grid": bx.GRID,
        "cv_2021": cv,
        "held_out_2019": bx.held_out_2019(df, x, params),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2) + "\n")

    s = cv["summary"]
    print("2021 test folds (mean ± sd): Baseline B vs Baseline A on the same items")
    print(f"{'misconception':18} {'B precision':>15} {'B F1':>15} {'A precision':>15} {'A F1':>15}")
    for c, r in s["test"]["per_class"].items():
        a = s["baseline_a"]["per_class"].get(c, {})
        print(f"{c:18} {_fmt(r['precision']):>15} {_fmt(r['f1']):>15} "
              f"{_fmt(a.get('precision', {'mean': None})):>15} "
              f"{_fmt(a.get('f1', {'mean': None})):>15}")  # fmt: skip
    print(f"macro-F1  B {_fmt(s['test']['macro_f1'])}   A {_fmt(s['baseline_a']['macro_f1'])}")
    print(f"B − A macro-F1: {_fmt(cv['macro_f1_minus_baseline_a'])}")
    print("top features (mean |SHAP|):", list(cv["importance"]["shap_mean_abs_top20"])[:8])
    h = result["held_out_2019"]
    b19, a19 = h["test"]["macro_f1"], h["baseline_a"]["macro_f1"]
    print(f"2019 held out: B macro-F1 {b19:.3f}, A {a19:.3f}")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
