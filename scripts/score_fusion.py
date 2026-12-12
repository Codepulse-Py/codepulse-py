"""Score the fine-tuned fusion classifier's Colab predictions (#15).

    python scripts/score_fusion.py [RUNS_DIR]

RUNS_DIR (default data/interim/runs, git-ignored) holds the run folders copied from
Google Drive (MyDrive/codepulse/runs/fold{k}_{variant}/). Each folder has
predictions_<split>.csv files written by notebooks/finetune_fusion.ipynb.

Writes eval/results/fusion_cv.json and prints, for each variant, the test-fold scores next
to Baseline A and Baseline B on the same items. Needs the inputs of scripts/baseline_rules.py
and eval/results/baseline_xgb.json (scripts/baseline_xgb.py).
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evaluation import fusion_scores as fs  # noqa: E402
from evaluation.metrics import mean_sd  # noqa: E402
from scripts.baseline_xgb import _labelled  # noqa: E402

RUNS = ROOT / "data" / "interim" / "runs"
BASELINE_B = ROOT / "eval" / "results" / "baseline_xgb.json"
OUT = ROOT / "eval" / "results" / "fusion_cv.json"
SPLITS = ("test", "val", "heldout_2019")


def _fmt(x: dict) -> str:
    return "–" if x["mean"] is None else f"{x['mean']:.3f} ± {x['sd']:.3f}"


def main(argv: list[str]) -> int:
    root = Path(argv[0]) if argv else RUNS
    runs = fs.find_runs(root) if root.exists() else {}
    if not runs:
        print(f"no fold{{k}}_{{variant}} run folders in {root}")
        return 1
    items = _labelled()
    b_rounds = {r["test_fold"]: r for r in json.loads(BASELINE_B.read_text())["cv_2021"]["rounds"]}

    variants: dict[str, dict] = {}
    for (variant, k), run_dir in sorted(runs.items()):
        cfg_path = run_dir / "run_config.json"
        row = {"fold": k, "run": run_dir.name}
        if cfg_path.exists():
            cfg = json.loads(cfg_path.read_text())
            keys = ("git_commit", "train_minutes", "train_loss", "gpu")
            row["config"] = {key: cfg.get(key) for key in keys}
        for split in SPLITS:
            path = run_dir / f"predictions_{split}.csv"
            if path.exists():
                row[split] = fs.score(items, fs.read_predictions(path))
        if "test" in row:
            b = b_rounds[k]
            row["baseline_a_macro_f1"] = b["baseline_a"]["macro_f1"]
            row["baseline_b_macro_f1"] = b["test"]["macro_f1"]
        variants.setdefault(variant, []).append(row)

    result = {
        "model": "Qwen2.5-Coder-7B-Instruct + LoRA (QLoRA 4-bit)",
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "truth": "same items, labels and population weights as Baselines A and B",
        "variants": {},
    }
    for variant, rounds in variants.items():
        tested = [r for r in rounds if "test" in r]
        entry = {"rounds": rounds}
        if tested:
            entry["summary_test"] = fs.summarise(tested)
            for name in ("a", "b"):
                diff = [
                    (r["test"]["macro_f1"] or 0) - (r[f"baseline_{name}_macro_f1"] or 0)
                    for r in tested
                ]
                entry[f"macro_f1_minus_baseline_{name}"] = mean_sd(diff)
        result["variants"][variant] = entry
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2) + "\n")

    for variant, entry in result["variants"].items():
        print(f"== {variant}")
        for r in entry["rounds"]:
            parts = [f"fold {r['fold']}"]
            for split in SPLITS:
                if split in r and r[split]["macro_f1"] is not None:
                    parts.append(f"{split} macro-F1 {r[split]['macro_f1']:.3f}")
            if "test" in r:
                parts.append(f"A {r['baseline_a_macro_f1']:.3f}")
                parts.append(f"B {r['baseline_b_macro_f1']:.3f}")
            print("  " + ", ".join(parts))
        if "summary_test" in entry:
            s = entry["summary_test"]
            print(f"  test macro-F1 {_fmt(s['macro_f1'])} over {s['rounds']} round(s); "
                  f"minus A {_fmt(entry['macro_f1_minus_baseline_a'])}, "
                  f"minus B {_fmt(entry['macro_f1_minus_baseline_b'])}")  # fmt: skip
            for c, m in s["per_class"].items():
                print(f"    {c:18} precision {_fmt(m['precision'])}  F1 {_fmt(m['f1'])}")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
