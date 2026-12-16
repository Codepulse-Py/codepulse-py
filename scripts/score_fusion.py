"""Score the fine-tuned fusion classifier's Colab predictions (#15).

    python scripts/score_fusion.py [RUNS_DIR]

RUNS_DIR (default data/interim/runs, git-ignored) holds the run folders copied from
Google Drive (MyDrive/codepulse/runs/fold{k}_{variant}/). Each folder has the
predictions_<split>_e<epoch>.csv files written by notebooks/finetune_fusion.ipynb.

For each round, the epoch is chosen by validation macro-F1 (test is never used to choose),
and the test fold is reported at that epoch and at the last epoch (the issue's recipe), next
to Baseline A and Baseline B on the same items. Writes eval/results/fusion_cv.json.

Needs the inputs of scripts/baseline_rules.py and eval/results/baseline_xgb.json
(scripts/baseline_xgb.py).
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


def _fmt(x: dict) -> str:
    return "–" if x["mean"] is None else f"{x['mean']:.3f} ± {x['sd']:.3f}"


def _f1(x: float | None) -> str:
    return "–" if x is None else f"{x:.3f}"


def score_run(items, run_dir: Path, k: int, b_round: dict) -> dict:
    row: dict = {"fold": k, "run": run_dir.name}
    cfg_path = run_dir / "run_config.json"
    if cfg_path.exists():
        cfg = json.loads(cfg_path.read_text())
        keys = ("git_commit", "epochs", "train_minutes", "train_loss", "gpu")
        row["config"] = {key: cfg.get(key) for key in keys}
    epochs = {}
    for epoch, files in sorted(fs.prediction_files(run_dir).items()):
        epochs[epoch] = {s: fs.score(items, fs.read_predictions(p)) for s, p in files.items()}
    row["epochs"] = {str(e): v for e, v in epochs.items()}
    if not epochs:
        return row
    last = max(epochs)
    chosen = fs.choose_epoch({e: v["val"]["macro_f1"] for e, v in epochs.items() if "val" in v})
    row["last_epoch"], row["chosen_epoch"] = last, chosen
    if "test" in epochs[last]:
        row["test_last"] = epochs[last]["test"]
    if chosen is not None and "test" in epochs[chosen]:
        row["test_chosen"] = epochs[chosen]["test"]
    row["baseline_a_macro_f1"] = b_round["baseline_a"]["macro_f1"]
    row["baseline_b_macro_f1"] = b_round["test"]["macro_f1"]
    return row


def summarise(rounds: list[dict]) -> dict:
    out = {}
    for key in ("test_chosen", "test_last"):
        tested = [r for r in rounds if key in r]
        if not tested:
            continue
        entry = {"summary": fs.summarise(tested, key)}
        for name in ("a", "b"):
            diff = [
                (r[key]["macro_f1"] or 0) - (r[f"baseline_{name}_macro_f1"] or 0) for r in tested
            ]
            entry[f"minus_baseline_{name}"] = mean_sd(diff)
        out[key] = entry
    return out


def main(argv: list[str]) -> int:
    root = Path(argv[0]) if argv else RUNS
    runs = fs.find_runs(root) if root.exists() else {}
    if not runs:
        print(f"no fold{{k}}_{{variant}} run folders in {root}")
        return 1
    items = _labelled()
    b_rounds = {r["test_fold"]: r for r in json.loads(BASELINE_B.read_text())["cv_2021"]["rounds"]}

    variants: dict[str, list[dict]] = {}
    for (variant, k), run_dir in sorted(runs.items()):
        variants.setdefault(variant, []).append(score_run(items, run_dir, k, b_rounds[k]))

    result = {
        "model": "Qwen2.5-Coder-7B-Instruct + LoRA (QLoRA 4-bit)",
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "truth": "same items, labels and population weights as Baselines A and B",
        "epoch_choice": "per round, by validation macro-F1 only (ties: fewer epochs)",
        "variants": {v: {"rounds": r, **summarise(r)} for v, r in variants.items()},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2) + "\n")

    for variant, entry in result["variants"].items():
        print(f"== {variant}")
        for r in entry["rounds"]:
            per_epoch = ", ".join(
                f"e{e}: val {_f1(v.get('val', {}).get('macro_f1'))}"
                f" test {_f1(v.get('test', {}).get('macro_f1'))}"
                for e, v in r["epochs"].items()
            )  # fmt: skip
            a, b = _f1(r.get("baseline_a_macro_f1")), _f1(r.get("baseline_b_macro_f1"))
            print(
                f"  fold {r['fold']}  {per_epoch}  (chosen e{r.get('chosen_epoch')}; A {a}, B {b})"
            )
        for key, label in (("test_chosen", "epoch chosen on val"), ("test_last", "last epoch")):
            if key in entry:
                e = entry[key]
                print(f"  test macro-F1, {label}: {_fmt(e['summary']['macro_f1'])} over "
                      f"{e['summary']['rounds']} round(s); minus A {_fmt(e['minus_baseline_a'])}, "
                      f"minus B {_fmt(e['minus_baseline_b'])}")  # fmt: skip
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
