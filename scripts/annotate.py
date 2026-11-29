"""Manual verification of candidates (#10): build the sample, label it, export.

    python scripts/annotate.py prepare                      # sample + item content
    python scripts/annotate.py serve --annotator A          # label every item (the author)
    python scripts/annotate.py serve --annotator B --shared # second annotator, shared subset
    python scripts/annotate.py export                       # verified labels + gate

``prepare`` writes data/labels/sample.csv (item metadata, committed) and
data/interim/annotation/items.jsonl (code and traces from the dataset,
git-ignored). Labels are written to data/labels/annotations_<annotator>.csv.
``export`` turns annotator A's labels into data/labels/verified.csv and
reports verified counts per misconception against the 50-case gate.

Needs: the RQ1 episodes and the window features for both cohorts.
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from annotation.codebook import CODEBOOK, NONE  # noqa: E402
from annotation.content import session_content  # noqa: E402
from annotation.sample import build_sample  # noqa: E402
from features.run_outcomes import load_run_outcomes  # noqa: E402
from features.windows import RunOutcome  # noqa: E402
from replay.progsnap import iter_sessions, load_main_table  # noqa: E402

INTERIM = ROOT / "data" / "interim"
LABELS = ROOT / "data" / "labels"
ITEMS = INTERIM / "annotation" / "items.jsonl"
SAMPLE = LABELS / "sample.csv"
GATE = 50
SOURCES = {"2021": ROOT / "data" / "raw" / "2021", "2019": ROOT / "data" / "raw" / "2019"}


def prepare() -> int:
    warnings.simplefilter("ignore")
    episodes = {c: pd.read_parquet(INTERIM / "rq1" / c / "episodes.parquet") for c in SOURCES}
    windows = {c: pd.read_parquet(INTERIM / "features" / c / "windows.parquet") for c in SOURCES}
    sample = build_sample(episodes, windows)
    LABELS.mkdir(parents=True, exist_ok=True)
    sample.to_csv(SAMPLE, index=False)

    content = []
    for cohort, source in SOURCES.items():
        items = sample[sample.cohort == cohort]
        keys = set(zip(items.subject, items.assignment, strict=True))
        outcomes = load_run_outcomes(source, cohort)
        runs: dict = {}
        for r in outcomes.itertuples(index=False):
            runs.setdefault((r.subject, r.assignment), {})[int(r.timestamp)] = RunOutcome(
                bool(r.errored), bool(r.terminated), r.error_type
            )
        df = load_main_table(source / "keystrokes.csv")
        df = df[[(s, a) in keys for s, a in zip(df.subject, df.assignment, strict=True)]]
        for s, a, events in iter_sessions(df):
            here = items[(items.subject == s) & (items.assignment == a)]
            content += session_content(here, events, runs.get((s, a), {}))
    shared = dict(zip(sample.item_id, sample.shared, strict=True))
    rank = {i: n for n, i in enumerate(sample.item_id)}
    content.sort(key=lambda c: rank[c["item_id"]])
    ITEMS.parent.mkdir(parents=True, exist_ok=True)
    with ITEMS.open("w") as f:
        for c in content:
            f.write(json.dumps(c | {"shared": bool(shared[c["item_id"]])}) + "\n")
    counts = sample.groupby(["kind", "cohort"]).size().to_dict()
    print(f"{len(sample)} items ({int(sample.shared.sum())} shared): {counts}")
    print(f"wrote {SAMPLE} and {ITEMS}")
    return 0


def serve(annotator: str, shared: bool, port: int) -> int:
    import uvicorn

    from annotation.app import create_app

    if not ITEMS.exists():
        print("run `python scripts/annotate.py prepare` first")
        return 1
    app = create_app(ITEMS, LABELS, annotator, shared)
    print(f"annotator {annotator}: open http://127.0.0.1:{port}")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


def export(annotator: str) -> int:
    sample = pd.read_csv(SAMPLE, keep_default_na=False)
    path = LABELS / f"annotations_{annotator}.csv"
    if not path.exists():
        print(f"no labels yet: {path}")
        return 1
    labels = pd.read_csv(path, keep_default_na=False)
    verified = sample.merge(labels[["item_id", "label", "note"]], on="item_id", how="inner")
    verified.to_csv(LABELS / "verified.csv", index=False)

    cand = verified[verified.kind == "candidate"]
    unfl = verified[verified.kind == "unflagged"]
    print(f"labelled {len(verified)} of {len(sample)} items "
          f"({len(cand)} candidates, {len(unfl)} unflagged)\n")  # fmt: skip
    print(f"{'misconception':18} {'candidates':>10} {'labelled':>8} {'verified':>8} "
          f"{'precision':>9}  gate (>= {GATE} verified, both cohorts)")  # fmt: skip
    for name in CODEBOOK:
        total = int((sample.detector == name).sum())
        done = cand[cand.detector == name]
        ok = int((done.label == name).sum())
        precision = ok / len(done) if len(done) else float("nan")
        status = (
            "PASS" if ok >= GATE else ("not yet decided" if len(done) < total else "below gate")
        )
        print(f"{name:18} {total:>10} {len(done):>8} {ok:>8} {precision:>9.2f}  {status}")
    if len(unfl):
        missed = unfl[unfl.label != NONE]
        share = len(missed) / len(unfl)
        print(f"\nunflagged windows labelled as a misconception: {len(missed)} of {len(unfl)} "
              f"({share:.1%}) {missed.label.value_counts().to_dict()}")  # fmt: skip
    print(f"\nwrote {LABELS / 'verified.csv'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("prepare")
    s = sub.add_parser("serve")
    s.add_argument("--annotator", required=True)
    s.add_argument(
        "--shared", action="store_true", help="only the shared subset (second annotator)"
    )
    s.add_argument("--port", type=int, default=8765)
    e = sub.add_parser("export")
    e.add_argument("--annotator", default="A")
    args = parser.parse_args(argv)
    if args.command == "prepare":
        return prepare()
    if args.command == "serve":
        return serve(args.annotator, args.shared, args.port)
    return export(args.annotator)


if __name__ == "__main__":
    sys.exit(main())
