"""Build the v2 fine-tuning data: trace prompts, 2019 training half, simulated sessions.

    python scripts/build_fusion_v2.py [--per-class 50]

Writes data/interim/fusion_v2/ (git-ignored, it holds dataset excerpts):

- ``fold{k}/{train,val,test}.jsonl``: 2021 as in v1 (test k, val k + 1), detector candidates only;
  ``train`` also has some unflagged windows and the 2019 training half;
- ``synthetic.jsonl``: simulated sessions, for training only;
- ``final/train.jsonl``: all of 2021 and the 2019 training half, for the final model;
- ``locked/test.jsonl``: the 2019 locked half. Score it once, with the chosen model.

Counts and hashes go to data/fusion_v2_manifest.json (committed). See docs/finetune_v2.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from models import fusion_v2 as v2  # noqa: E402
from models.fusion_data import splits, write_jsonl  # noqa: E402
from scripts.baseline_xgb import _labelled  # noqa: E402
from scripts.build_fusion_dataset import _items  # noqa: E402
from synthetic.sessions import dataset  # noqa: E402

OUT = ROOT / "data" / "interim" / "fusion_v2"
SPLIT = ROOT / "data" / "split_2019_v2.json"
MANIFEST = ROOT / "data" / "fusion_v2_manifest.json"
UNFLAGGED = 40  # NONE windows without a flag in each training set; the live system never asks


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-class", type=int, default=50, help="positives, and as many NONE")
    args = ap.parse_args()
    df, items = _labelled(), _items()
    half = json.loads(SPLIT.read_text())
    is19 = df.cohort.astype(str) == "2019"
    train19 = is19 & df.subject.isin(half["train"])
    locked = is19 & df.subject.isin(half["locked_test"])
    assert (train19 | locked).sum() == is19.sum() and not (train19 & locked).any()
    flagged = df.kind == "candidate"
    plain = df[~flagged & ~is19 & (df.truth == "NONE")]

    def rows(part):
        return [v2.example(items[r.item_id], r.truth) for r in part.itertuples()]

    files = {}
    for k in range(5):
        m = splits(df.fold, df.cohort, k)
        extra = plain[plain.index.isin(df.index[m["train"]])].sample(UNFLAGGED, random_state=1400)
        files[f"fold{k}/train"] = rows(df[(m["train"] | train19) & flagged]) + rows(extra)
        files[f"fold{k}/val"] = rows(df[m["val"] & flagged])
        files[f"fold{k}/test"] = rows(df[m["test"] & flagged])
    extra = plain.sample(UNFLAGGED, random_state=1400)
    files["final/train"] = rows(df[(~is19 | train19) & flagged]) + rows(extra)
    files["locked/test"] = rows(df[locked & flagged])
    files["synthetic"] = [v2.example(s, s["label"]) for s in dataset(args.per_class)]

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
