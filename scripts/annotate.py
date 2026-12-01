"""Manual verification of candidates (#10): build the sample, label it, export.

    python scripts/annotate.py prepare                      # sample + item content
    python scripts/annotate.py serve --annotator A          # label every item (the author)
    python scripts/annotate.py serve --annotator B --shared # second annotator, shared subset
    python scripts/annotate.py export                       # verified labels + gate

AI annotators (method change, see docs/annotation.md):

    python scripts/annotate.py packet --annotator A           # all items, batches
    python scripts/annotate.py packet --annotator B --shared  # shared subset only
    python scripts/annotate.py ingest --annotator A --model NAME OUT.jsonl ...

Unflagged extension sample (U0001..., estimates the detectors' misses):

    python scripts/annotate.py prepare-ext
    python scripts/annotate.py packet --set ext --annotator A
    python scripts/annotate.py packet --set ext --annotator B --shared --batch-size 40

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
from annotation.packet import ingest as ingest_jsonl  # noqa: E402
from annotation.packet import prompt_sha256, write_packets  # noqa: E402
from annotation.sample import build_extension, build_sample  # noqa: E402
from features.run_outcomes import load_run_outcomes  # noqa: E402
from features.windows import RunOutcome  # noqa: E402
from replay.progsnap import iter_sessions, load_main_table  # noqa: E402

INTERIM = ROOT / "data" / "interim"
LABELS = ROOT / "data" / "labels"
ITEMS = INTERIM / "annotation" / "items.jsonl"
SAMPLE = LABELS / "sample.csv"
GATE = 50
SOURCES = {"2021": ROOT / "data" / "raw" / "2021", "2019": ROOT / "data" / "raw" / "2019"}


def build_content(sample: pd.DataFrame) -> list[dict]:
    """Code and traces for every item in ``sample``, read from the raw dataset."""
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
    return content


def prepare() -> int:
    warnings.simplefilter("ignore")
    episodes = {c: pd.read_parquet(INTERIM / "rq1" / c / "episodes.parquet") for c in SOURCES}
    windows = {c: pd.read_parquet(INTERIM / "features" / c / "windows.parquet") for c in SOURCES}
    sample = build_sample(episodes, windows)
    LABELS.mkdir(parents=True, exist_ok=True)
    sample.to_csv(SAMPLE, index=False)

    content = build_content(sample)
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


EXT_SAMPLE = LABELS / "sample_ext.csv"
EXT_ITEMS = INTERIM / "annotation" / "items_ext.jsonl"


def prepare_ext() -> int:
    """The unflagged extension sample (U0001...) and its item content."""
    warnings.simplefilter("ignore")
    episodes = {c: pd.read_parquet(INTERIM / "rq1" / c / "episodes.parquet") for c in SOURCES}
    windows = {c: pd.read_parquet(INTERIM / "features" / c / "windows.parquet") for c in SOURCES}
    main = pd.read_csv(SAMPLE, keep_default_na=False)
    sample = build_extension(episodes, windows, main)
    sample.to_csv(EXT_SAMPLE, index=False)
    content = build_content(sample)
    shared = dict(zip(sample.item_id, sample.shared, strict=True))
    rank = {i: n for n, i in enumerate(sample.item_id)}
    content.sort(key=lambda c: rank[c["item_id"]])
    with EXT_ITEMS.open("w") as f:
        for c in content:
            f.write(json.dumps(c | {"shared": bool(shared[c["item_id"]])}) + "\n")
    counts = sample.groupby(["cohort", "stratum"]).size().to_dict()
    print(f"{len(sample)} extension items ({int(sample.shared.sum())} shared): {counts}")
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


def _items(shared: bool, which: str = "main") -> list[dict]:
    path = EXT_ITEMS if which == "ext" else ITEMS
    items = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    return [i for i in items if i["shared"]] if shared else items


def _prefix(which: str) -> str:
    return "ext_" if which == "ext" else ""


def packet(annotator: str, shared: bool, batch_size: int, which: str = "main") -> int:
    """Packets for an AI annotator: shared instructions + rendered items, no other labels."""
    out = INTERIM / "annotation" / "packets" / f"{_prefix(which)}{annotator}"
    paths = write_packets(_items(shared, which), out, annotator, batch_size)
    print(f"{len(paths)} packet(s) for annotator {annotator} in {out}")
    return 0


def ingest(annotator: str, model: str, shared: bool, paths: list[Path], which: str = "main") -> int:
    """Validate an AI annotator's JSON Lines output and record who produced it."""
    expected = [i["item_id"] for i in _items(shared, which)]
    out = LABELS / f"annotations_{_prefix(which)}{annotator}.csv"
    result = ingest_jsonl(paths, expected, annotator, out)
    registry_path = LABELS / "annotators.json"
    registry = json.loads(registry_path.read_text()) if registry_path.exists() else {}
    registry[f"{_prefix(which)}{annotator}"] = {
        "kind": "AI model (not a person)",
        "model": model,
        "instructions": "annotation/ai_prompt.md",
        "instructions_sha256": prompt_sha256(),
        "items": ("shared subset" if shared else "all")
        + (" (unflagged extension)" if which == "ext" else ""),
        "labelled": result["labelled"],
    }
    registry_path.write_text(json.dumps(registry, indent=2) + "\n")
    print(json.dumps({k: v if k != "missing" else len(v) for k, v in result.items()}, indent=2))
    return 0 if not result["missing"] and not result["problems"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("prepare")
    sub.add_parser("prepare-ext")
    s = sub.add_parser("serve")
    s.add_argument("--annotator", required=True)
    s.add_argument(
        "--shared", action="store_true", help="only the shared subset (second annotator)"
    )
    s.add_argument("--port", type=int, default=8765)
    e = sub.add_parser("export")
    e.add_argument("--annotator", default="A")
    p = sub.add_parser("packet")
    p.add_argument("--annotator", required=True)
    p.add_argument("--shared", action="store_true")
    p.add_argument("--batch-size", type=int, default=25)
    p.add_argument("--set", dest="which", choices=["main", "ext"], default="main")
    g = sub.add_parser("ingest")
    g.add_argument("--annotator", required=True)
    g.add_argument("--model", required=True, help="the model's exact name and version")
    g.add_argument("--shared", action="store_true")
    g.add_argument("--set", dest="which", choices=["main", "ext"], default="main")
    g.add_argument("paths", type=Path, nargs="+")
    args = parser.parse_args(argv)
    if args.command == "prepare":
        return prepare()
    if args.command == "prepare-ext":
        return prepare_ext()
    if args.command == "packet":
        return packet(args.annotator, args.shared, args.batch_size, args.which)
    if args.command == "ingest":
        return ingest(args.annotator, args.model, args.shared, args.paths, args.which)
    if args.command == "serve":
        return serve(args.annotator, args.shared, args.port)
    return export(args.annotator)


if __name__ == "__main__":
    sys.exit(main())
