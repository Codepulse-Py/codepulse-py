"""Does the served model answer as in the evaluation, and how fast? (#18, docs/serving.md)

    LLM_URL=... LLM_MODEL=... LLM_API_KEY=... \\
        python scripts/check_served_model.py PROMPTS.jsonl PREDICTIONS.csv [HOW_MANY]

Sends the prompts through the worker's own client and compares the labels and probabilities with
the predictions that notebooks/finetune_v2.py wrote for the same prompts. With ``-`` for
PREDICTIONS.csv it only measures the time. Prints numbers only.
"""

from __future__ import annotations

import csv
import json
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.worker.llm import Llm  # noqa: E402


def compare(llm: Llm, examples: list[dict], saved: dict[str, dict] | None) -> dict:
    same, gaps, times = 0, [], []
    for ex in examples:
        began = time.perf_counter()
        probs = llm.label_probs(ex["messages"][:2])
        times.append(time.perf_counter() - began)
        if saved is None:
            continue
        want = saved[ex["id"]]
        same += max(probs, key=probs.get) == want["pred"]
        gaps.append(max(abs(p - float(want[f"p_{label}"])) for label, p in probs.items()))
    times.sort()
    out = {
        "prompts": len(examples),
        "p50_s": round(statistics.median(times), 2),
        "p95_s": round(times[int(0.95 * (len(times) - 1))], 2),
        "max_s": round(times[-1], 2),
    }
    if saved is not None:
        out |= {
            "same_label": same,
            "largest_probability_gap": round(max(gaps), 4),
            "median_probability_gap": round(statistics.median(gaps), 4),
        }
    return out


def main() -> int:
    prompts, predictions, *most = sys.argv[1:]
    examples = [json.loads(x) for x in Path(prompts).read_text().splitlines() if x.strip()]
    saved = None
    if predictions != "-":
        with open(predictions, newline="") as f:
            saved = {r["id"]: r for r in csv.DictReader(f)}
    llm = Llm(os.environ["LLM_URL"], os.environ["LLM_MODEL"], 90, os.getenv("LLM_API_KEY", ""))
    print(json.dumps(compare(llm, examples[: int(most[0]) if most else None], saved)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
