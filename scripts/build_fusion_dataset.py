"""Build the fusion instruction dataset (#14).

    python scripts/build_fusion_dataset.py

Writes data/interim/fusion/fold{k}/{variant}/{train,val,test,heldout_2019}.jsonl for k = 0..4
and the three variants, plus data/interim/fusion/synthetic_ast_only_train.jsonl. These files
hold dataset excerpts, so they are git-ignored. The counts, prompt lengths and SHA-256 of every
file go to data/fusion_manifest.json (committed). See docs/fusion_dataset.md.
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

from models import fusion_data as fd  # noqa: E402
from scripts.baseline_xgb import _features, _labelled  # noqa: E402

INTERIM = ROOT / "data" / "interim"
OUT = INTERIM / "fusion"
MANIFEST = ROOT / "data" / "fusion_manifest.json"
ITEM_FILES = [INTERIM / "annotation" / "items.jsonl", INTERIM / "annotation" / "items_ext.jsonl"]
LABELS = ROOT / "data" / "labels"


def _items() -> dict[str, dict]:
    out = {}
    for path in ITEM_FILES:
        for line in path.read_text().splitlines():
            if line.strip():
                item = json.loads(line)
                out[item["item_id"]] = item
    return out


def _windows(x: pd.DataFrame, idx) -> tuple[dict, dict]:
    row = x.loc[idx]
    at = {c[3:]: row[c] for c in x.columns if c.startswith("at_")}
    post = {c[5:]: row[c] for c in x.columns if c.startswith("post_")}
    return at, post


def _synthetic_ast_only() -> list[dict]:
    """AI-written gate items whose intended label B confirmed blind (#88): ast_only train only."""
    syn = [json.loads(x) for x in (LABELS / "synthetic_items.jsonl").read_text().splitlines()]
    task = pd.read_csv(LABELS / "synthetic_task.csv")
    b = pd.read_csv(LABELS / "annotations_S_B.csv", keep_default_na=False)
    b_label = dict(zip(b.item_id, b.label, strict=True))
    to_task = {r.source_id: r.task_id for r in task.itertuples() if r.source == "synthetic"}
    rows = []
    for s in syn:
        if b_label.get(to_task[s["synthetic_id"]]) != s["intended"]:
            continue
        item = {**s, "item_id": s["synthetic_id"]}
        rows.append(fd.example(item, {}, {}, s["intended"], "ast_only"))
    return rows


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    df = _labelled()
    x = _features(df)
    items = _items()
    missing = [i for i in df.item_id if i not in items]
    if missing:
        raise SystemExit(f"{len(missing)} labelled items have no content; run annotate.py prepare")
    manifest: dict = {
        "system_prompt_sha256": hashlib.sha256(fd.SYSTEM.encode()).hexdigest(),
        "labels": list(fd.LABELS),
        "folds": {},
    }
    lengths = {v: [] for v in fd.VARIANTS}
    for k in range(fd.K):
        masks = fd.splits(df.fold, df.cohort, k)
        fold_info = {}
        for variant in fd.VARIANTS:
            for split, mask in masks.items():
                rows = []
                for idx, r in df[mask].iterrows():
                    at, post = _windows(x, idx)
                    rows.append(fd.example(items[r.item_id], at, post, r.truth, variant))
                path = OUT / f"fold{k}" / variant / f"{split}.jsonl"
                fd.write_jsonl(path, rows)
                if k == 0 and split in ("train", "val", "test"):
                    lengths[variant] += [len(e["messages"][1]["content"]) for e in rows]
                fold_info[f"{variant}/{split}"] = {
                    "examples": len(rows),
                    "labels": dict(Counter(e["label"] for e in rows)),
                    "sha256": _sha(path),
                }
        manifest["folds"][f"fold{k}"] = fold_info
    syn = _synthetic_ast_only()
    syn_path = OUT / "synthetic_ast_only_train.jsonl"
    fd.write_jsonl(syn_path, syn)
    manifest["synthetic_ast_only_train"] = {
        "examples": len(syn),
        "labels": dict(Counter(e["label"] for e in syn)),
        "sha256": _sha(syn_path),
    }
    manifest["prompt_chars"] = {
        v: {
            "median": int(pd.Series(n).median()),
            "p95": int(pd.Series(n).quantile(0.95)),
            "max": int(max(n)),
        }  # fmt: skip
        for v, n in lengths.items()
    }
    manifest["behaviour_features_per_window"] = len(fd.BEHAVIOUR)
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
    f0 = manifest["folds"]["fold0"]
    for v in fd.VARIANTS:
        print(v, {s: f0[f"{v}/{s}"]["examples"] for s in ("train", "val", "test", "heldout_2019")})
    print("fold0 fusion train labels:", f0["fusion/train"]["labels"])
    print("prompt characters:", manifest["prompt_chars"])
    print(f"synthetic ast_only extra: {len(syn)}", manifest["synthetic_ast_only_train"]["labels"])
    print(f"wrote {OUT} and {MANIFEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
