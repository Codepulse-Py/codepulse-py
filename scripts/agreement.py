"""Inter-annotator agreement and the resolution round (#11).

    python scripts/agreement.py packet --annotator B      # discussion packet for B's disagreements
    python scripts/agreement.py ingest --annotator B --model "Gemini Neon <version>" OUT.jsonl
    python scripts/agreement.py report                    # κ, adjudication, final labels

Writes:

- data/labels/discussion_<annotator>.csv: labels after the discussion, for the disputed items.
- data/labels/adjudication.csv: items still disputed after the discussion. The author fills
  in ``final_label`` and ``reason``.
- data/labels/resolved_shared.csv: the final labels of the shared items.
- data/labels/agreement.json: κ overall and per class, before and after, plus A vs B on the
  real decoys of the synthetic task.

See docs/agreement.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from annotation.agreement import (  # noqa: E402
    DISCUSSION_PROMPT,
    after_discussion,
    disagreements,
    final_labels,
    summary,
    write_discussion_packet,
)
from annotation.codebook import LABELS  # noqa: E402
from annotation.packet import ingest as ingest_jsonl  # noqa: E402
from annotation.packet import prompt_sha256  # noqa: E402

LABELS_DIR = ROOT / "data" / "labels"
ITEMS = ROOT / "data" / "interim" / "annotation" / "items.jsonl"
PACKETS = ROOT / "data" / "interim" / "annotation" / "packets" / "discussion"
ADJUDICATION = LABELS_DIR / "adjudication.csv"
RESOLVED = LABELS_DIR / "resolved_shared.csv"
REPORT = LABELS_DIR / "agreement.json"


def _labels(name: str) -> pd.DataFrame:
    return pd.read_csv(LABELS_DIR / name, keep_default_na=False).set_index("item_id")


def _shared() -> list[str]:
    s = pd.read_csv(LABELS_DIR / "sample.csv", keep_default_na=False)
    return list(s[s.shared.astype(str) == "True"].item_id)


def _disputed() -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    a, b = _labels("annotations_A.csv"), _labels("annotations_B.csv")
    ids = _shared()
    return a, b, disagreements(a.label.to_dict(), b.label.to_dict(), ids)


def packet(annotator: str) -> int:
    a, b, ids = _disputed()
    own, other = (a, b) if annotator == "A" else (b, a)
    items = {}
    for line in ITEMS.read_text().splitlines():
        if line.strip():
            item = json.loads(line)
            if item["item_id"] in ids:
                items[item["item_id"]] = item
    pair = {i: (own.label[i], own.note[i]) for i in ids}
    others = {i: (other.label[i], other.note[i]) for i in ids}
    out = write_discussion_packet(
        [items[i] for i in ids], pair, others, PACKETS / annotator / "discussion.md", annotator
    )
    print(f"{len(ids)} disputed items -> {out}")
    return 0


def ingest(annotator: str, model: str, paths: list[Path]) -> int:
    _, _, ids = _disputed()
    result = ingest_jsonl(paths, ids, annotator, LABELS_DIR / f"discussion_{annotator}.csv")
    registry_path = LABELS_DIR / "annotators.json"
    registry = json.loads(registry_path.read_text())
    registry[f"discussion_{annotator}"] = {
        "kind": "AI model (not a person)",
        "model": model,
        "instructions": "annotation/ai_prompt_discussion.md + annotation/ai_prompt.md",
        "instructions_sha256": prompt_sha256(DISCUSSION_PROMPT),
        "items": "disputed shared items (resolution round)",
        "labelled": result["labelled"],
    }
    registry_path.write_text(json.dumps(registry, indent=2) + "\n")
    print(json.dumps({k: v if k != "missing" else len(v) for k, v in result.items()}, indent=2))
    return 0 if not result["missing"] and not result["problems"] else 1


def _decoys() -> dict | None:
    task_path, sb_path = LABELS_DIR / "synthetic_task.csv", LABELS_DIR / "annotations_S_B.csv"
    if not (task_path.exists() and sb_path.exists()):
        return None
    task = pd.read_csv(task_path)
    real = task[task.source == "real"]
    sb = _labels("annotations_S_B.csv").label
    a = _labels("annotations_A.csv").label
    b = {r.source_id: sb[r.task_id] for r in real.itertuples()}
    return summary(a.to_dict(), b, list(real.source_id))


def report() -> int:
    a, b, disputed = _disputed()
    ids = _shared()
    out: dict = {"shared_items": len(ids), "before": summary(a.label, b.label, ids)}
    decoys = _decoys()
    if decoys:
        out["real_decoys_supplementary"] = decoys
    paths = {x: LABELS_DIR / f"discussion_{x}.csv" for x in "AB"}
    if all(p.exists() for p in paths.values()):
        rev = {x: pd.read_csv(p, keep_default_na=False) for x, p in paths.items()}
        after_a = after_discussion(
            {i: a.label[i] for i in ids}, dict(zip(rev["A"].item_id, rev["A"].label, strict=True))
        )
        after_b = after_discussion(
            {i: b.label[i] for i in ids}, dict(zip(rev["B"].item_id, rev["B"].label, strict=True))
        )
        out["after"] = summary(after_a, after_b, ids)
        first = {"A": a.label, "B": b.label}
        changed = {
            x: int((rev[x].label.values != first[x][rev[x].item_id].values).sum()) for x in "AB"
        }
        out["discussion"] = {"disputed": len(disputed), "changed_by": changed}
        remaining = [i for i in ids if after_a[i] != after_b[i]]
        notes = {x: rev[x].set_index("item_id").note for x in "AB"}
        if not ADJUDICATION.exists():
            pd.DataFrame(
                [
                    {
                        "item_id": i,
                        "a_label": after_a[i],
                        "a_note": notes["A"].get(i, a.note[i]),
                        "b_label": after_b[i],
                        "b_note": notes["B"].get(i, b.note[i]),
                        "final_label": "",
                        "reason": "",
                    }
                    for i in remaining
                ]
            ).to_csv(ADJUDICATION, index=False)
        adj = pd.read_csv(ADJUDICATION, keep_default_na=False)
        decided = {r.item_id: r.final_label for r in adj.itertuples() if r.final_label in LABELS}
        out["adjudication"] = {"items": len(remaining), "decided": len(decided)}
        if len(decided) == len(remaining):
            final = final_labels(after_a, after_b, decided)
            source = {i: "adjudicated" if i in decided else "agreed" for i in ids}
            pd.DataFrame(
                [{"item_id": i, "label": final[i], "source": source[i]} for i in ids]
            ).to_csv(RESOLVED, index=False)
            out["final_label_counts"] = pd.Series(final).value_counts().to_dict()
    REPORT.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "real_decoys_supplementary"}, indent=2))
    if decoys:
        print(f"real decoys (supplementary): κ = {decoys['kappa']} on {decoys['items']} items")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("packet")
    p.add_argument("--annotator", required=True, choices=["A", "B"])
    g = sub.add_parser("ingest")
    g.add_argument("--annotator", required=True, choices=["A", "B"])
    g.add_argument("--model", required=True)
    g.add_argument("paths", type=Path, nargs="+")
    sub.add_parser("report")
    args = parser.parse_args(argv)
    if args.command == "packet":
        return packet(args.annotator)
    if args.command == "ingest":
        return ingest(args.annotator, args.model, args.paths)
    return report()


if __name__ == "__main__":
    sys.exit(main())
