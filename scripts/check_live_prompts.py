"""Compare the live pipeline's prompts with the dataset the model was tested on (#23).

    python scripts/check_live_prompts.py

Feeds every 2021 session that has a labelled candidate through the live analysis, 10 s at a time and
only up to the moment of each decision, and compares the prompt with the one in
data/interim/fusion (scripts/build_fusion_dataset.py). Takes about two minutes; prints counts only.
"""

from __future__ import annotations

import json
import re
import sys
import time
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.app.db import StoredEvent  # noqa: E402
from backend.worker.analysis import LiveSession, decision_ms  # noqa: E402
from features.run_outcomes import load_run_outcomes  # noqa: E402
from features.states import activity  # noqa: E402
from features.windows import RunOutcome  # noqa: E402
from replay.progsnap import Event, iter_sessions, load_main_table  # noqa: E402
from scripts.baseline_xgb import _labelled  # noqa: E402

RAW = ROOT / "data" / "raw" / "2021"
FUSION = ROOT / "data" / "interim" / "fusion"
TICK_MS = 10_000


def _rows(events: list[Event], runs: dict[int, RunOutcome]) -> list[StoredEvent]:
    """The session as the live editor would have sent it."""
    out = []
    for e in events:
        if e.kind == "edit":
            data = {"offset": e.edit.offset, "insert": e.edit.insert, "delete": e.edit.delete}
            out.append((e.timestamp, 1, e.file, "edit", data))
        elif e.kind == "run":
            out.append((e.timestamp, 1, e.file, "run_start", {}))
    for r in runs.values():
        if r.end_ms is not None:
            code = 1 if r.errored else -9 if r.terminated else 0
            data = {"exit_code": code, "error_type": r.error_type}
            out.append((r.end_ms, 0, "", "run_end", data))
    out.sort(key=lambda x: x[:2])
    return [
        StoredEvent(event_id=i, t_ms=t, file=file, kind=kind, data=data)
        for i, (t, _, file, kind, data) in enumerate(out, 1)
    ]


def _live_prompts(job) -> tuple[list[tuple[str, str | None]], list[float]]:
    events, runs, items = job
    rows, live, i, looks, out = _rows(events, runs), LiveSession(), 0, [], []
    t0, decided = activity(events)[0].timestamp, set()
    for item_id, anchor, detector, file in sorted(items, key=lambda x: x[1]):
        due = decision_ms(t0, anchor)
        while i < len(rows) and rows[i].t_ms <= due:
            j, until = i, min(due, rows[i].t_ms + TICK_MS)
            while j < len(rows) and rows[j].t_ms <= until:
                j += 1
            began = time.perf_counter()
            live.feed(rows[i:j])
            looked = live.step(rows[j - 1].t_ms, decided)  # as the worker does after every batch
            looks.append(time.perf_counter() - began)
            decided |= {c.key for c in looked.ready}
            i = j
        step = live.step(due)
        hit = [c for c in step.ready if c.key[:3] == (anchor, file, detector)]
        out.append((item_id, hit[0].messages[1]["content"] if hit else None))
    return out, looks


def _post(prompt: str) -> str:
    return prompt.split("Window ending 30 s later (30 s):")[1]


def main() -> int:
    df = _labelled()
    df = df[(df.cohort.astype(str) == "2021") & (df.kind == "candidate")]
    offline = {}
    for path in FUSION.glob("fold*/fusion/test.jsonl"):
        for line in path.read_text().splitlines():
            x = json.loads(line)
            offline[x["id"]] = x["messages"][1]["content"]
    main_table = load_main_table(RAW / "keystrokes.csv")
    wanted = {k: g for k, g in df.groupby(["subject", "assignment"])}
    main_table = main_table[
        [k in wanted for k in zip(main_table.subject, main_table.assignment, strict=True)]
    ]
    runs: dict = {}
    for r in load_run_outcomes(RAW, "2021").itertuples(index=False):
        end = None if pd.isna(r.end_ms) else int(r.end_ms)
        outcome = RunOutcome(bool(r.errored), bool(r.terminated), r.error_type, end)
        runs.setdefault((r.subject, r.assignment), {})[int(r.timestamp)] = outcome
    jobs = [
        (events, runs.get((s, a), {}),
         [(r.item_id, int(r.anchor_ms), r.detector, r.file) for r in wanted[s, a].itertuples()])
        for s, a, events in iter_sessions(main_table)
    ]  # fmt: skip
    with Pool(6) as pool:
        done = list(pool.imap_unordered(_live_prompts, jobs))

    counts, lines = Counter(), Counter()
    for item_id, live in (x for out, _ in done for x in out):
        want = offline[item_id]
        if live is None:
            counts["not asked live"] += 1
        elif live == want:
            counts["identical"] += 1
        elif live.split("\n\nBehaviour:")[0] != want.split("\n\nBehaviour:")[0]:
            counts["code or flags differ"] += 1
        elif "no activity" in _post(live) and "no activity" not in _post(want):
            counts["dataset used a window from later"] += 1
        else:
            counts["behaviour numbers differ"] += 1
            changed = set(live.split("\n")) ^ set(want.split("\n"))
            lines.update({m[1] for x in changed if (m := re.match(r"- ([^:]+):", x))})
    print(f"{sum(counts.values())} candidates: {dict(counts)}")
    print("numbers that differ:", lines.most_common(8))
    looks = sorted(s for _, looks in done for s in looks)
    mean, p95 = sum(looks) / len(looks), looks[int(0.95 * len(looks))]
    print(f"{len(looks)} looks: mean {mean * 1000:.0f} ms, p95 {p95 * 1000:.0f} ms, "
          f"max {looks[-1]:.2f} s")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
