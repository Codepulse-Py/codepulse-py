"""The third labelling round (docs/label_round3.md).

    python scripts/mine_cues.py                      # first: find the moments
    python scripts/round3.py prepare                 # choose the items, build code and traces
    python scripts/round3.py packet                  # annotator B: the shared fifth, blind
    python scripts/round3.py ingest --annotator B --model NAME OUT.jsonl ...
    python scripts/round3.py discuss --annotator B   # the disputed items, with both notes
    python scripts/round3.py ingest --discussion --annotator B --model NAME OUT.jsonl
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

from annotation import agreement as ag  # noqa: E402
from annotation.codebook import LABELS as NAMES  # noqa: E402
from annotation.packet import ingest, prompt_sha256, write_packets  # noqa: E402
from annotation.round3 import build_round3  # noqa: E402
from scripts.annotate import build_content  # noqa: E402

LABELS = ROOT / "data" / "labels"
SAMPLE = LABELS / "sample_round3.csv"
WORK = ROOT / "data" / "interim" / "annotation"
ITEMS = WORK / "items_round3.jsonl"
AGREEMENT = LABELS / "agreement_round3.json"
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


def _read(name: str) -> pd.DataFrame:
    path = LABELS / f"{name}.csv"
    return pd.read_csv(path, keep_default_na=False).set_index("item_id")


def _first_round() -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    a, b = _read("annotations_round3_A"), _read("annotations_round3_B")
    return a, b, ag.disagreements(a.label, b.label, list(b.index))


def discuss(annotator: str) -> int:
    """The disputed items with both first-round labels and notes, as in the first rounds."""
    a, b, ids = _first_round()
    notes = [{i: (x.label[i], x.note[i]) for i in ids} for x in (a, b)]
    own, other = notes if annotator == "A" else notes[::-1]
    items = {i["item_id"]: i for i in _items(True)}
    out = WORK / "packets" / "round3_discussion" / annotator / "discussion.md"
    ag.write_discussion_packet([items[i] for i in ids], own, other, out, annotator)
    print(f"{len(ids)} disputed items -> {out}")
    return 0


def record(annotator: str, model: str, paths: list[Path], discussion: bool = False) -> int:
    shared = annotator != "A" or discussion
    ids = _first_round()[2] if discussion else [i["item_id"] for i in _items(shared)]
    kind = "discussion" if discussion else "annotations"
    result = ingest(paths, ids, annotator, LABELS / f"{kind}_round3_{annotator}.csv")
    path = LABELS / "annotators.json"
    registry = json.loads(path.read_text())
    prompts = "annotation/ai_prompt.md"
    if discussion:
        prompts = "annotation/ai_prompt_discussion.md + " + prompts
    registry[f"round3_{kind}_{annotator}" if discussion else f"round3_{annotator}"] = {
        "kind": "AI model (not a person)",
        "model": model,
        "instructions": prompts,
        "instructions_sha256": prompt_sha256(*([ag.DISCUSSION_PROMPT] if discussion else [])),
        "items": "round 3, "
        + ("disputed shared items" if discussion else "shared subset" if shared else "all"),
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
    if (LABELS / "annotations_round3_B.csv").exists():
        a, b, _ = _first_round()
        ids = list(b.index)
        out = {"before": ag.summary(a.label, b.label, ids)}
        if all((LABELS / f"discussion_round3_{x}.csv").exists() for x in "AB"):
            now = [
                ag.after_discussion(
                    x.label[ids].to_dict(), _read(f"discussion_round3_{n}").label.to_dict()
                )
                for n, x in (("A", a), ("B", b))
            ]
            out["after"] = ag.summary(*now, ids)
            out["still_disputed"] = ag.disagreements(*now, ids)
        AGREEMENT.write_text(json.dumps(out, indent=2) + "\n")
        print(json.dumps(out, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("prepare", "packet", "report"):
        sub.add_parser(name)
    d = sub.add_parser("discuss")
    d.add_argument("--annotator", required=True, choices=["A", "B"])
    g = sub.add_parser("ingest")
    g.add_argument("--discussion", action="store_true", help="labels after the discussion")
    g.add_argument("--annotator", required=True)
    g.add_argument("--model", required=True, help="the model's exact name and version")
    g.add_argument("paths", type=Path, nargs="+")
    args = ap.parse_args()
    if args.command == "packet":
        paths = write_packets(_items(True), WORK / "packets" / "round3_B", "B", 40)
        print(f"{len(paths)} packets in {paths[0].parent}")
        return 0
    if args.command == "discuss":
        return discuss(args.annotator)
    if args.command == "ingest":
        return record(args.annotator, args.model, args.paths, args.discussion)
    return prepare() if args.command == "prepare" else report()


if __name__ == "__main__":
    sys.exit(main())
