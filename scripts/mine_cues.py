"""Find more moments to label: errors and trial and error that the detectors do not flag.

    python scripts/mine_cues.py

Writes data/interim/cues.parquet (git-ignored). See mining/cues.py and docs/label_round3.md.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import warnings
from multiprocessing import Pool
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mining.cues import NEAR_MS, merge, session_cues  # noqa: E402
from replay.progsnap import iter_sessions, load_main_table  # noqa: E402

RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "interim" / "cues.parquet"
MESSAGE = re.compile(r"^\s*(\w+(?:Error|Exception)\b.*)$", re.M)


MESSAGE_2019 = re.compile(r"(\w+(?:Error|Exception): (?:(?!\w+Error: ).)*on line \d+)", re.S)


def _last_2019(text: str) -> str:
    """2019 logs a list of outputs, with the error as its last entry."""
    found = MESSAGE_2019.findall(text)
    return found[-1].replace("\\", "") if found else ""


FRAME = re.compile(r'^\s*File "([^"]+)", line (\d+)', re.M)
LIBRARY = re.compile(r"[/\\]lib[/\\]|site-packages|JetBrains|PyCharm|<", re.I)


def _last(text: str) -> str:
    """The error of a 2021 traceback, with the student's file and line where it was raised."""
    found = MESSAGE.findall(text)
    if not found:
        return ""
    own = [(re.split(r"[/\\]", f)[-1], n) for f, n in FRAME.findall(text) if not LIBRARY.search(f)]
    return found[-1] + (f" on line {own[-1][1]} of {own[-1][0]}" if own else "")


def messages_2019() -> pd.DataFrame:
    cols = ["SubjectID", "AssignmentID", "EventType", "ClientTimestamp", "X-RunHasError",
            "X-RunOutput"]  # fmt: skip
    df = pd.read_csv(RAW / "2019/keystrokes.csv", usecols=cols, dtype=str, keep_default_na=False)
    df = df[(df.EventType == "Run.Program") & (df["X-RunHasError"] == "True")]
    return pd.DataFrame({"subject": df.SubjectID, "assignment": df.AssignmentID,
                         "t": df.ClientTimestamp.astype("int64"),
                         "message": df["X-RunOutput"].map(_last_2019)})  # fmt: skip


def messages_2021(path: Path) -> pd.DataFrame:
    """The last error line of each run. stderr is logged in pieces, so pieces are joined first."""
    cols = ["SubjectID", "AssignmentID", "Action", "RunID", "OutputDestination", "Output",
            "ClientTimestamp"]  # fmt: skip
    key = ["SubjectID", "AssignmentID", "RunID"]
    starts, errors = [], []
    for c in pd.read_csv(path, usecols=cols, dtype=str, keep_default_na=False, chunksize=1_000_000):
        starts.append(c[c.Action == "r"][[*key, "ClientTimestamp"]])
        errors.append(c[(c.Action == "o") & (c.OutputDestination == "stderr")][[*key, "Output"]])
    runs = pd.concat(starts).drop_duplicates(key)
    text = pd.concat(errors).groupby(key).Output.agg("".join).map(_last)
    runs = runs.join(text.rename("message"), on=key).dropna(subset=["message"])
    return pd.DataFrame({"subject": runs.SubjectID, "assignment": runs.AssignmentID,
                         "t": runs.ClientTimestamp.astype(float).astype("int64"),
                         "message": runs.message})  # fmt: skip


def _messages(job: str) -> pd.DataFrame:
    return messages_2019() if job == "2019" else messages_2021(RAW / "2021" / job)


def _work(task) -> list[dict]:
    warnings.simplefilter("ignore")
    cohort, subject, assignment, events, errors = task
    return [
        {"cohort": cohort, "subject": subject, "assignment": assignment, "file": c.file,
         "detector": c.detector, "rule": c.rule, "anchor_ms": c.t, "line": c.line, "cues": n,
         "message": errors.get(c.t, "")}
        for c, n in merge(session_cues(events, errors))
    ]  # fmt: skip


def _tasks(cohort: str, messages: pd.DataFrame):
    errors: dict[tuple, dict[int, str]] = {}
    for r in messages.itertuples():
        errors.setdefault((r.subject, r.assignment), {})[r.t] = r.message
    for s, a, events in iter_sessions(load_main_table(RAW / cohort / "keystrokes.csv")):
        yield cohort, s, a, events, errors.get((s, a), {})


def labelled_moments() -> pd.DataFrame:
    names = ["sample.csv", "sample_ext.csv"]
    return pd.concat([pd.read_csv(ROOT / "data/labels" / n, dtype={"cohort": str}) for n in names])


def unseen(cues: pd.DataFrame, known: pd.DataFrame) -> pd.DataFrame:
    """Cues that are not within a minute of a moment that is already labelled."""
    at: dict[tuple, list[int]] = {}
    for r in known.itertuples():
        at.setdefault((r.cohort, r.subject, r.assignment), []).append(int(r.anchor_ms))
    far = [
        all(abs(r.anchor_ms - t) > NEAR_MS for t in at.get((r.cohort, r.subject, r.assignment), []))
        for r in cues.itertuples()
    ]
    return cues[far].reset_index(drop=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    args = ap.parse_args()
    rows = []
    with Pool(args.workers) as pool:
        m19, *m21 = pool.map(_messages, ["2019", "runs1.csv", "runs2.csv"], chunksize=1)
        for cohort, messages in (("2021", pd.concat(m21)), ("2019", m19)):
            for got in pool.imap_unordered(_work, _tasks(cohort, messages), chunksize=2):
                rows += got
    cues = pd.DataFrame(rows).sort_values(["cohort", "subject", "assignment", "anchor_ms"])
    new = unseen(cues, labelled_moments())
    new.to_parquet(OUT, index=False)
    print(f"{len(cues)} moments, {len(new)} not labelled yet")
    print(new.groupby(["detector", "rule", "cohort"]).agg(
        moments=("line", "size"), students=("subject", "nunique")).to_string())  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
