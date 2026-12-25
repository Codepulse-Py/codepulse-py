"""The third labelling round (docs/label_round3.md).

    python scripts/mine_cues.py                      # first: find the moments
    python scripts/round3.py prepare                 # choose the items, build code and traces
    python scripts/round3.py packet                  # annotator B: the shared fifth, blind
    python scripts/round3.py ingest --annotator B --model NAME OUT.jsonl ...
    python scripts/round3.py report                  # counts per class and split, agreement

``data/labels/sample_round3.csv`` and the labels are committed. The code and traces go to
data/interim/annotation/items_round3.jsonl, which is git-ignored: they are student code.
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from annotation.codebook import LABELS as NAMES  # noqa: E402
from annotation.packet import ingest, prompt_sha256, write_packets  # noqa: E402
from annotation.round3 import build_round3  # noqa: E402
from scripts.annotate import build_content  # noqa: E402

LABELS = ROOT / "data" / "labels"
SAMPLE = LABELS / "sample_round3.csv"
WORK = ROOT / "data" / "interim" / "annotation"
ITEMS = WORK / "items_round3.jsonl"
SPLIT = ROOT / "data" / "split_2019_v2.json"


def _content(sample: pd.DataFrame) -> list[dict]:
    warnings.simplefilter("ignore")
    return build_content(sample)


def with_cue(item: dict, row) -> dict:
    """The cue stands where the detector's finding stands in other items."""
    if item["flagged"]:
        return item
    line = row.line if 0 < row.line <= item["code"].count("\n") + 1 else 0
    what = row.message or {
        "ran_at_depths": "this statement ran at more than one depth",
        "global_changed": "a `global` statement was added or removed",
    }.get(row.rule, "the operator on this line was changed")
    found = {"line": line, "end_line": line, "message": what, "rule": row.rule}
    return {**item, "flagged": [found] if line else []}


def prepare() -> int:
    cues = pd.read_parquet(ROOT / "data" / "interim" / "cues.parquet")
    sample = build_round3(cues, set(json.loads(SPLIT.read_text())["locked_test"]))
    # Error messages can hold names from student code: they stay out of the committed file.
    sample.drop(columns="message").to_csv(SAMPLE, index=False)
    with ProcessPoolExecutor(2) as pool:
        parts = [g for _, g in sample.groupby("cohort")]
        got = {x["item_id"]: x for part in pool.map(_content, parts) for x in part}
    ITEMS.parent.mkdir(parents=True, exist_ok=True)
    with ITEMS.open("w") as f:
        for row in sample.itertuples():
            item = with_cue(got[row.item_id], row) | {"shared": bool(row.shared)}
            f.write(json.dumps(item) + "\n")
    print(f"{len(sample)} items, {sample.shared.sum()} shared")
    print(pd.crosstab([sample.detector, sample.rule], sample.split, margins=True).to_string())
    return 0


def _items(shared: bool) -> list[dict]:
    items = [json.loads(x) for x in ITEMS.read_text().splitlines()]
    return [i for i in items if i["shared"] or not shared]


def record(annotator: str, model: str, paths: list[Path]) -> int:
    shared = annotator != "A"
    ids = [i["item_id"] for i in _items(shared)]
    result = ingest(paths, ids, annotator, LABELS / f"annotations_round3_{annotator}.csv")
    path = LABELS / "annotators.json"
    registry = json.loads(path.read_text())
    registry[f"round3_{annotator}"] = {
        "kind": "AI model (not a person)",
        "model": model,
        "instructions": "annotation/ai_prompt.md",
        "instructions_sha256": prompt_sha256(),
        "items": "round 3, " + ("shared subset" if shared else "all"),
        "labelled": result["labelled"],
    }
    path.write_text(json.dumps(registry, indent=2) + "\n")
    print(result["labelled"], "labelled; missing", result["missing"], "; ", result["problems"])
    return int(bool(result["missing"] or result["problems"]))


def report() -> int:
    sample = pd.read_csv(SAMPLE)
    a = pd.read_csv(LABELS / "annotations_round3_A.csv", keep_default_na=False)
    df = sample.merge(a[["item_id", "label"]], on="item_id")
    df["part"] = df.split.where(~df.split.str.startswith("fold"), "2021")
    table = pd.crosstab(df.label, df.part, margins=True)
    print(table.reindex([n for n in [*NAMES, "All"] if n in table.index]).to_string())
    path = LABELS / "annotations_round3_B.csv"
    if path.exists():
        from sklearn.metrics import cohen_kappa_score

        b = pd.read_csv(path, keep_default_na=False)
        both = a.merge(b, on="item_id", suffixes=("_a", "_b"))
        kappa = cohen_kappa_score(both.label_a, both.label_b)
        same = (both.label_a == both.label_b).mean()
        print(f"A and B: {len(both)} items, same label {same:.1%}, kappa {kappa:.3f}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("prepare", "packet", "report"):
        sub.add_parser(name)
    g = sub.add_parser("ingest")
    g.add_argument("--annotator", required=True)
    g.add_argument("--model", required=True, help="the model's exact name and version")
    g.add_argument("paths", type=Path, nargs="+")
    args = ap.parse_args()
    if args.command == "packet":
        paths = write_packets(_items(True), WORK / "packets" / "round3_B", "B", 40)
        print(f"{len(paths)} packets in {paths[0].parent}")
        return 0
    if args.command == "ingest":
        return record(args.annotator, args.model, args.paths)
    return prepare() if args.command == "prepare" else report()


if __name__ == "__main__":
    sys.exit(main())
