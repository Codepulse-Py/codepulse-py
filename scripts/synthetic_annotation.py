"""Synthetic items for classes below the 50-case gate, labelled blind by annotator B.

    python scripts/synthetic_annotation.py prepare          # generate, mix with decoys, packets
    python scripts/synthetic_annotation.py ingest --model "Gemini Neon <version>" OUT.jsonl ...
    python scripts/synthetic_annotation.py gate             # real + confirmed synthetic per class

Supervisor-approved method change (docs/synthetic_annotation.md). Real cases come from
the final labels: the resolved shared labels over annotator A's. A synthetic case counts
only when B's blind label equals its intended label. Real and synthetic counts are always
reported separately.

Files:

- data/labels/synthetic_items.jsonl: AI-written items with intended labels (committed;
  no dataset content).
- data/labels/synthetic_task.csv: task id -> synthetic or real decoy (committed).
- data/labels/synthetic_generation.json: real counts used and items generated.
- data/interim/annotation/packets/S/: packets for B. These include real decoys, so they
  are not committed.
- data/labels/annotations_S_B.csv: B's labels.
- data/labels/synthetic_gate.csv: the gate report.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from annotation.packet import ingest as ingest_jsonl  # noqa: E402
from annotation.packet import prompt_sha256, write_packets  # noqa: E402
from annotation.synthetic import (  # noqa: E402
    GENERATOR,
    PROMPT_SYNTHETIC,  # noqa: E402
    SEED,
    build_task,
    gate,
    generate,
    needed,
    real_counts,
    task_items,
)

LABELS = ROOT / "data" / "labels"
ITEMS = ROOT / "data" / "interim" / "annotation" / "items.jsonl"
PACKETS = ROOT / "data" / "interim" / "annotation" / "packets" / "S"
SYNTHETIC = LABELS / "synthetic_items.jsonl"
TASK = LABELS / "synthetic_task.csv"
GENERATION = LABELS / "synthetic_generation.json"
B_OUT = LABELS / "annotations_S_B.csv"
GATE_OUT = LABELS / "synthetic_gate.csv"
BATCH = 41


def _final_labels() -> dict[str, str]:
    """Final real labels: the resolved shared labels (#11) over annotator A's labels."""
    final = _a_labels()
    resolved = LABELS / "resolved_shared.csv"
    if resolved.exists():
        r = pd.read_csv(resolved, keep_default_na=False)
        final.update(dict(zip(r.item_id, r.label, strict=True)))
    return final


def _a_labels() -> dict[str, str]:
    a = pd.read_csv(LABELS / "annotations_A.csv", keep_default_na=False)
    return dict(zip(a.item_id, a.label, strict=True))


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def prepare() -> int:
    real = real_counts(_a_labels())
    want = needed(real)
    synthetic = generate(want)
    real_items = _read_jsonl(ITEMS)
    task = build_task(synthetic, real_items)
    SYNTHETIC.write_text("".join(json.dumps(s) + "\n" for s in synthetic))
    pd.DataFrame(task).to_csv(TASK, index=False)
    GENERATION.write_text(
        json.dumps(
            {
                "generator": GENERATOR,
                "seed": SEED,
                "real_counts_from": "data/labels/annotations_A.csv",
                "real_counts": real,
                "positives_requested": want,
                "items": len(synthetic),
                "decoys": sum(r["source"] == "real" for r in task),
            },
            indent=2,
        )
        + "\n"
    )
    for old in PACKETS.glob("batch_*.md"):
        old.unlink()
    paths = write_packets(
        task_items(task, synthetic, real_items),
        PACKETS,
        "B",
        BATCH,
        show_cohort=False,
        prompt=PROMPT_SYNTHETIC,
    )
    print(f"{len(synthetic)} synthetic items + {len(task) - len(synthetic)} real decoys")
    print(f"{len(paths)} packets in {PACKETS}")
    return 0


def ingest(model: str, paths: list[Path]) -> int:
    expected = list(pd.read_csv(TASK).task_id)
    result = ingest_jsonl(paths, expected, "B", B_OUT)
    registry_path = LABELS / "annotators.json"
    registry = json.loads(registry_path.read_text()) if registry_path.exists() else {}
    registry["S_B"] = {
        "kind": "AI model (not a person)",
        "model": model,
        "instructions": "annotation/ai_prompt_synthetic.md",
        "instructions_sha256": prompt_sha256(PROMPT_SYNTHETIC),
        "items": "synthetic task (synthetic items + real decoys, blind)",
        "labelled": result["labelled"],
    }
    registry_path.write_text(json.dumps(registry, indent=2) + "\n")
    print(json.dumps({k: v if k != "missing" else len(v) for k, v in result.items()}, indent=2))
    return 0 if not result["missing"] and not result["problems"] else 1


def report() -> int:
    synthetic = _read_jsonl(SYNTHETIC)
    task = pd.read_csv(TASK).to_dict("records")
    b = pd.read_csv(B_OUT, keep_default_na=False)
    b_labels = dict(zip(b.item_id, b.label, strict=True))
    rows = gate(real_counts(_final_labels()), synthetic, task, b_labels)
    pd.DataFrame(rows).to_csv(GATE_OUT, index=False)
    print(pd.DataFrame(rows).to_string(index=False))
    decoys = [r for r in task if r["source"] == "real"]
    a = _a_labels()
    agree = sum(b_labels.get(r["task_id"]) == a[r["source_id"]] for r in decoys)
    print(f"\nreal decoys: B agrees with A on {agree} of {len(decoys)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("prepare")
    g = sub.add_parser("ingest")
    g.add_argument("--model", required=True, help="the model's exact name and version")
    g.add_argument("paths", type=Path, nargs="+")
    sub.add_parser("gate")
    args = parser.parse_args(argv)
    if args.command == "prepare":
        return prepare()
    if args.command == "ingest":
        return ingest(args.model, args.paths)
    return report()


if __name__ == "__main__":
    sys.exit(main())
