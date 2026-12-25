"""Build the training data with label round 3 and more simulated sessions.

    python scripts/build_fusion_v3.py

Writes data/interim/fusion_v3/ (git-ignored, it holds dataset excerpts). Compared with v2:

- ``fold{k}/train.jsonl``: also the round 3 items of the training folds and the 2019 training half;
- ``fold{k}/{val,test}.jsonl``: the same items as in v2, so scores stay comparable;
- ``fold{k}/{val,test}_round3.jsonl``: the round 3 items of those folds, scored on their own;
- ``round3_test.jsonl``: round 3 items of the 2019 locked students. They are in no training file;
- ``synthetic.jsonl``: simulated sessions, for training only.

Counts and hashes go to data/fusion_v3_manifest.json (committed). See docs/label_round3.md.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from models import fusion_v2 as v2  # noqa: E402
from models.fusion_data import splits, write_jsonl  # noqa: E402
from scripts.baseline_xgb import _labelled  # noqa: E402
from scripts.build_fusion_dataset import _items  # noqa: E402
from scripts.build_fusion_v2 import SPLIT, UNFLAGGED  # noqa: E402
from synthetic.sessions import dataset  # noqa: E402

LABELS = ROOT / "data" / "labels"
ITEMS3 = ROOT / "data" / "interim" / "annotation" / "items_round3.jsonl"
OUT = ROOT / "data" / "interim" / "fusion_v3"
MANIFEST = ROOT / "data" / "fusion_v3_manifest.json"
# Positives, and as many NONE. More where the real cohorts have no or almost no case.
PER_CLASS = {
    "mutable_default": 150,
    "aliasing": 150,
    "identity_literal": 150,
    "global_local": 100,
    "self_confusion": 100,
    "int_division": 100,
    "indentation_scope": 100,
}


def round3_parts(sample: pd.DataFrame, k: int) -> dict[str, pd.Series]:
    """Which round 3 items belong to train, val and test in round ``k`` (as in v2)."""
    test, val = sample.split == f"fold{k}", sample.split == f"fold{(k + 1) % 5}"
    locked = sample.split == "test"
    return {"train": ~test & ~val & ~locked, "val": val, "test": test}


def main() -> int:
    df, items = _labelled(), _items()
    half = json.loads(SPLIT.read_text())
    is19 = df.cohort.astype(str) == "2019"
    train19 = is19 & df.subject.isin(half["train"])
    flagged = df.kind == "candidate"
    plain = df[~flagged & ~is19 & (df.truth == "NONE")]

    r3 = pd.read_csv(LABELS / "sample_round3.csv").merge(
        pd.read_csv(LABELS / "annotations_round3_A.csv", keep_default_na=False)[
            ["item_id", "label"]
        ],
        on="item_id",
        validate="1:1",
    )
    is19r = r3.cohort.astype(str) == "2019"
    assert not set(r3[is19r & (r3.split != "test")].subject) & set(half["locked_test"])
    items3 = {x["item_id"]: x for x in map(json.loads, ITEMS3.read_text().splitlines())}

    def rows(part):
        return [v2.example(items[r.item_id], r.truth) for r in part.itertuples()]

    def rows3(part):
        return [v2.example(items3[r.item_id], r.label) for r in part.itertuples()]

    files = {}
    for k in range(5):
        m, new = splits(df.fold, df.cohort, k), round3_parts(r3, k)
        extra = plain[plain.index.isin(df.index[m["train"]])].sample(UNFLAGGED, random_state=1400)
        files[f"fold{k}/train"] = (
            rows(df[(m["train"] | train19) & flagged]) + rows(extra) + rows3(r3[new["train"]])
        )
        for part in ("val", "test"):
            files[f"fold{k}/{part}"] = rows(df[m[part] & flagged])
            files[f"fold{k}/{part}_round3"] = rows3(r3[new[part]])
    extra = plain.sample(UNFLAGGED, random_state=1400)
    files["final/train"] = (
        rows(df[(~is19 | train19) & flagged]) + rows(extra) + rows3(r3[r3.split != "test"])
    )
    files["round3_test"] = rows3(r3[r3.split == "test"])
    files["synthetic"] = [v2.example(s, s["label"]) for s in dataset(PER_CLASS)]

    manifest = {"system_prompt_sha256": hashlib.sha256(v2.SYSTEM.encode()).hexdigest()}
    for name, data in files.items():
        path = OUT / f"{name}.jsonl"
        write_jsonl(path, data)
        manifest[name] = {
            "examples": len(data),
            "labels": dict(sorted(Counter(e["label"] for e in data).items())),
            "max_prompt_chars": max(len(e["messages"][1]["content"]) for e in data),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        print(name, len(data), manifest[name]["labels"], manifest[name]["max_prompt_chars"])
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
