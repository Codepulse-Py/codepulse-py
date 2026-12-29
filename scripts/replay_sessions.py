"""Replay recorded sessions through the live analysis, model and hints (docs/live_replay.md).

    python scripts/replay_sessions.py pack PACK.jsonl.xz [--cohort 2021] [--fold 1]  (data/raw)
    python scripts/replay_sessions.py run PACK.jsonl.xz RESULTS.jsonl           (with LLM_URL)
    python scripts/replay_sessions.py show RESULTS.jsonl PAGE.html

``pack`` writes the sessions of students the model was not trained on, as the live editor would have
sent them: the locked half of 2019, or 2021 (all of it, or the test students of one fold). ``run``
does what the worker does, with the clock of the recording instead of the real one and lists in
memory instead of the database. The pack, the results and the page hold student code: keep them out
of git. ``scripts/stream_sessions.py`` sends a pack through the real service instead.
"""

from __future__ import annotations

import argparse
import html
import json
import lzma
import os
import sys
import time
from collections import Counter
from collections.abc import Iterator
from multiprocessing import Lock, Pool
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from annotation.codebook import CODEBOOK, NONE  # noqa: E402
from backend.app.convert import to_replay_events  # noqa: E402
from backend.app.db import StoredEvent  # noqa: E402
from backend.worker.analysis import Candidate, LiveSession  # noqa: E402
from backend.worker.hints import build, checked_question, question_prompt  # noqa: E402
from backend.worker.ladder import Given, next_help, resolved  # noqa: E402
from backend.worker.llm import Llm, LlmError  # noqa: E402
from features.windows import RunOutcome  # noqa: E402
from mining.episodes import mine_session  # noqa: E402
from replay.progsnap import Event, iter_sessions, load_main_table  # noqa: E402

RAW = ROOT / "data" / "raw"
SPLIT = ROOT / "data" / "split_2019_v2.json"
FOLDS = ROOT / "data" / "folds.json"
TICK_MS = 10_000
EDIT = ("offset", "insert", "delete")
RUN_MS = 1  # 2019 does not say when a run ended, only how


# ---------------------------------------------------------------- pack


def live_rows(events: list[Event], runs: dict[int, RunOutcome]) -> list[list]:
    """[t_ms, file, kind, data] of a session, as the live editor sends it, but an edit as a list
    (EDIT). ``runs``: the outcomes by the time of the start."""
    out = []
    for e in events:
        if e.kind == "edit":
            out.append([e.timestamp, e.file, "edit", [e.edit.offset, e.edit.insert, e.edit.delete]])
        elif e.kind == "run":
            out.append([e.timestamp, e.file, "run_start", {}])
            r = runs.get(e.timestamp)
            if r is not None and r.end_ms is not None:
                code = 1 if r.errored else -9 if r.terminated else 0
                data = {"exit_code": code, "error_type": r.error_type}
                out.append([r.end_ms, e.file, "run_end", data])
    out.sort(key=lambda r: (r[0], r[2] != "run_end"))
    return out


def stored(rows: list[list]) -> list[StoredEvent]:
    """The rows of ``live_rows`` as the API stores them."""
    return [
        StoredEvent(event_id=i, t_ms=t, file=file, kind=kind,
                    data=dict(zip(EDIT, data, strict=True)) if kind == "edit" else data)
        for i, (t, file, kind, data) in enumerate(rows, 1)
    ]  # fmt: skip


def pattern_ms(rows: list[list]) -> int | None:
    """When the first pattern appears that the live analysis decides on."""
    found = mine_session("", "", to_replay_events(stored(rows)))
    return min((ep.start_ms for ep in found if ep.persistent), default=None)


def outcomes(cohort: str) -> dict[tuple[str, str], dict[int, RunOutcome]]:
    """The outcomes of each session's runs by the time of the start."""
    from features.run_outcomes import load_run_outcomes

    runs: dict = {}
    for r in load_run_outcomes(RAW / cohort, cohort).itertuples(index=False):
        at = int(r.timestamp)
        end = at + RUN_MS if cohort == "2019" else None if pd.isna(r.end_ms) else int(r.end_ms)
        outcome = RunOutcome(bool(r.errored), bool(r.terminated), r.error_type, end)
        runs.setdefault((r.subject, r.assignment), {})[at] = outcome
    return runs


def held_out(cohort: str, fold: int | None) -> list[str]:
    if cohort == "2019":
        return json.loads(SPLIT.read_text())["locked_test"]
    folds = json.loads(FOLDS.read_text())["folds"]
    return sum(folds, []) if fold is None else folds[fold - 1]


def pack(path: Path, cohort: str, fold: int | None, limit: int | None) -> None:
    students = sorted(held_out(cohort, fold))[:limit]
    table = load_main_table(RAW / cohort / "keystrokes.csv")
    table = table[table.subject.isin(students)]
    runs = outcomes(cohort)
    by_student: dict[str, list] = {}
    for student, assignment, events in iter_sessions(table):
        rows = live_rows(events, runs.get((student, assignment), {}))
        if rows:
            by_student.setdefault(student, []).append({"assignment": assignment, "rows": rows})
    # The slow part: the detectors look at every code state.
    every = [s for of_student in by_student.values() for s in of_student]
    with Pool(8) as pool:
        for s, at in zip(every, pool.imap(pattern_ms, [s["rows"] for s in every]), strict=True):
            s["pattern_ms"] = at
    with lzma.open(path, "wt") as f:
        for student, sessions in by_student.items():
            sessions.sort(key=lambda s: s["rows"][0][0])
            line = {"student": student, "sessions": sessions}
            f.write(json.dumps(line, separators=(",", ":")) + "\n")
    print(f"{len(by_student)} students, {len(every)} sessions, "
          f"{sum(s['pattern_ms'] is not None for s in every)} with a pattern, "
          f"{path.stat().st_size / 1e6:.1f} MB")  # fmt: skip


# ---------------------------------------------------------------- run


class Student:
    """The part of ``backend.worker.main`` that looks, decides and helps, for one student."""

    def __init__(self, llm, threshold: float, lock=None):
        self.llm, self.threshold, self.lock = llm, threshold, lock
        self.hints: list[dict] = []  # of all sessions; the unresolved ones carry over

    def ask(self, what, *args):
        """The answer and the seconds it took. One request at a time, so that none waits."""
        if self.lock:
            self.lock.acquire()
        try:
            began = time.perf_counter()
            return what(*args), time.perf_counter() - began
        finally:
            if self.lock:
                self.lock.release()

    def session(self, assignment: str, packed: list[list]) -> dict:
        self.live, self.name = LiveSession(), assignment
        self.judged: dict = {}
        self.out = {"assignment": assignment, "decisions": [], "hints": [], "resolved": []}
        self.looks: list[float] = []
        rows, i = stored(packed), 0
        while i < len(rows):
            j, until = i, rows[i].t_ms + TICK_MS
            while j < len(rows) and rows[j].t_ms <= until:
                j += 1
            again = self.look(rows[i:j], rows[j - 1].t_ms)
            # Without new activity the worker looks again when the next answer is due.
            while again is not None and (j == len(rows) or again < rows[j].t_ms):
                again = self.look([], again)
            i = j
        first, last = rows[0].t_ms, rows[-1].t_ms
        self.out |= {
            "start_ms": first,
            "end_ms": last,
            "edits": sum(r.kind == "edit" for r in rows),
            "runs": [
                [r.t_ms, r.data["exit_code"], r.data["error_type"]]
                for r in rows
                if r.kind == "run_end"
            ],
            "look_s": self.looks,
        }
        return self.out

    def look(self, rows: list[StoredEvent], now: int) -> int | None:
        began = time.perf_counter()
        self.live.feed(rows)
        step = self.live.step(now, self.judged)
        self.looks.append(round(time.perf_counter() - began, 4))
        for c in step.ready:
            self.decide(c, now)
        self.help(now)
        return step.next_ms

    def decide(self, c: Candidate, now: int) -> None:
        by, threshold, probs, took = "rule", 0.0, c.probs, 0.0
        if probs is None:
            by, threshold = "model", self.threshold
            probs, took = self.ask(self.llm.label_probs, c.messages)
        label = max(probs, key=probs.get)
        flagged = label != NONE and probs[label] >= threshold
        self.judged[c.key] = (label, flagged)
        start_ms, file, detector, rule = c.key
        self.out["decisions"].append(
            {
                "at_ms": now, "start_ms": start_ms, "file": file, "detector": detector,
                "rule": rule, "line": c.line, "present": c.present, "by": by, "label": label,
                "probs": {k: round(v, 4) for k, v in probs.items()}, "flagged": flagged,
                "seconds": round(took, 3), "prompt": c.messages[1]["content"],
            }
        )  # fmt: skip

    def help(self, now: int) -> None:
        open_hints = [h for h in self.hints if not h["resolved"]]
        given = [
            Given(h["label"], h["level"], h["at_ms"] if h["session"] == self.name else None)
            for h in open_hints
        ]
        rejected = {k for k, (_, flagged) in self.judged.items() if not flagged}
        over = resolved(self.live, now, given, rejected)
        for h in open_hints:
            h["resolved"] = h["label"] in over
        self.out["resolved"] += [[now, label] for label in sorted(over)]
        given = [g for g in given if g.label not in over]
        confirmed = {k: label for k, (label, flagged) in self.judged.items() if flagged}
        chosen = next_help(self.live, now, given, confirmed)
        found = self.live.finding(chosen.key) if chosen else None
        if found is None:
            return
        source, f = found
        hint, by, took = build(chosen.level, source, f), "template", None
        text = hint.text
        if chosen.level == 1:
            try:
                answer, took = self.ask(self.llm.ask, question_prompt(source, f))
            except LlmError:
                answer = ""
            if question := checked_question(answer, f):
                text, by = question, "model"
        self.hints.append(
            {"label": chosen.label, "level": chosen.level, "at_ms": now, "session": self.name,
             "resolved": False}
        )  # fmt: skip
        self.out["hints"].append(
            {"at_ms": now, "label": chosen.label, "level": chosen.level, "line": f.line,
             "content": hint.content() | {"text": text}, "written_by": by,
             "seconds": took and round(took, 3)}
        )  # fmt: skip


def _start(lock, threshold: float) -> None:
    global _LOCK, _LLM, _THRESHOLD
    _LOCK, _THRESHOLD = lock, threshold
    _LLM = Llm(os.environ["LLM_URL"], os.environ["LLM_MODEL"], 120, os.getenv("LLM_API_KEY", ""))


def _student(line: str) -> dict:
    packed = json.loads(line)
    student = Student(_LLM, _THRESHOLD, _LOCK)
    sessions = [student.session(s["assignment"], s["rows"]) for s in packed["sessions"]]
    return {"student": packed["student"], "sessions": sessions}


def results(path: Path) -> Iterator[dict]:
    with path.open() as f:
        yield from map(json.loads, f)


def run(packed: Path, out: Path, jobs: int, threshold: float) -> None:
    """Students that are in ``out`` already are not repeated."""
    done = {r["student"] for r in results(out)} if out.exists() else set()
    with lzma.open(packed, "rt") as f:
        todo = [line for line in f if json.loads(line)["student"] not in done]
    began = time.time()
    with Pool(jobs, _start, (Lock(), threshold)) as pool, out.open("a") as f:
        for n, r in enumerate(pool.imap_unordered(_student, todo), 1):
            f.write(json.dumps(r) + "\n")
            f.flush()
            if n % 10 == 0 or n == len(todo):
                print(f"{n}/{len(todo)} students, {(time.time() - began) / 60:.1f} min", flush=True)
    print(json.dumps(summary(results(out)), indent=1))


def _times(seconds: list[float]) -> dict | None:
    s = sorted(seconds)
    if not s:
        return None
    return {"n": len(s), "p50_s": round(s[len(s) // 2], 3), "p95_s": round(
        s[int(0.95 * (len(s) - 1))], 3), "max_s": round(s[-1], 3)}  # fmt: skip


def summary(students) -> dict:
    """Counts and times only."""
    students = list(students)
    sessions = [s for r in students for s in r["sessions"]]
    decisions = [d for s in sessions for d in s["decisions"]]
    hints = [h for s in sessions for h in s["hints"]]
    asked = [h for h in hints if h["seconds"] is not None]
    return {
        "students": len(students),
        "sessions": len(sessions),
        "edits": sum(s["edits"] for s in sessions),
        "runs": sum(len(s["runs"]) for s in sessions),
        "decisions": dict(Counter(d["by"] for d in decisions)),
        "flagged": dict(Counter(d["label"] for d in decisions if d["flagged"]).most_common()),
        "below_threshold": sum(d["label"] != NONE and not d["flagged"] for d in decisions),
        "sessions_with_hints": sum(bool(s["hints"]) for s in sessions),
        "hints_by_level": dict(sorted(Counter(h["level"] for h in hints).items())),
        "most_hints_in_a_session": max((len(s["hints"]) for s in sessions), default=0),
        "questions_by_model": sum(h["written_by"] == "model" for h in asked),
        "questions_asked": len(asked),
        "model_time": _times([d["seconds"] for d in decisions if d["by"] == "model"]),
        "question_time": _times([h["seconds"] for h in asked]),
        "analysis_time": _times([x for s in sessions for x in s["look_s"]]),
    }


# ---------------------------------------------------------------- show

STYLE = """
:root { --ink:#1c2430; --soft:#5b6675; --line:#dde2e9; --bg:#f6f7f9; --card:#fff; --flag:#b3441e;
  --ok:#2c6e49; --bar:#3b6fb6; --mark:#fff1c9 }
* { box-sizing:border-box } body { margin:0; background:var(--bg); color:var(--ink);
  font:16px/1.5 system-ui,sans-serif } main { max-width:960px; margin:auto; padding:32px 20px }
h1 { font-size:26px; margin:0 0 4px } h2 { font-size:19px; margin:0 } p { margin:6px 0 }
.soft { color:var(--soft) } select { font:inherit; padding:8px; max-width:100%; margin:14px 0 }
.facts { display:flex; flex-wrap:wrap; gap:10px 28px; margin:14px 0 }
.facts b { display:block; font-size:22px }
section { display:none } section.on { display:block }
.track { position:relative; height:34px; background:var(--card); border:1px solid var(--line);
  border-radius:6px; margin:14px 0 } .track i { position:absolute; top:5px; bottom:5px; width:3px;
  border-radius:2px; background:#b9c2ce } .track .bad { background:#d99a86 }
.track .hint { background:var(--flag); width:5px; top:0; bottom:0 }
article { background:var(--card); border:1px solid var(--line); border-radius:8px;
  padding:14px 16px; margin:12px 0 } article.hint { border-color:var(--flag) }
.when { font-variant-numeric:tabular-nums; color:var(--soft); margin-right:10px }
.flag { color:var(--flag) } .ok { color:var(--ok) }
pre { background:var(--bg); border-radius:6px; padding:10px; overflow-x:auto; font-size:13.5px;
  line-height:1.45; margin:10px 0 } pre mark { background:var(--mark); color:inherit }
.bar { display:grid; grid-template-columns:150px 1fr 48px; gap:8px; align-items:center;
  font-size:14px } .bar span { height:9px; background:var(--bar); border-radius:3px }
"""


def _clock(ms: int) -> str:
    s = max(0, ms) // 1000
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}"


def _code(prompt: str) -> str:
    """The numbered code of the prompt, with the marked line highlighted."""
    lines = [x for x in prompt.split("\n") if x[:2] in (">>", "  ") and " | " in x[:12]]
    at = next((i for i, x in enumerate(lines) if x.startswith(">>")), 0)
    shown = lines[max(0, at - 7) : at + 6]
    return "\n".join(
        f"<mark>{html.escape(x)}</mark>" if x.startswith(">>") else html.escape(x) for x in shown
    )


def _name(label: str) -> str:
    return "No misconception" if label == NONE else CODEBOOK[label][0]


def _decision(d: dict, t0: int) -> str:
    if d["flagged"]:
        verdict = f'<b class="flag">{html.escape(_name(d["label"]))}</b>'
    elif d["label"] == NONE:
        verdict = '<b class="ok">No misconception</b>'
    else:
        verdict = f"<b>{html.escape(_name(d['label']))}</b>, not sure enough to help"
    top = sorted(d["probs"].items(), key=lambda x: -x[1])[:3] if d["by"] == "model" else []
    bars = "".join(
        f'<div class="bar"><div>{html.escape(_name(k))}</div><div><span style="display:block;'
        f'width:{max(v * 100, 0.5):.1f}%"></span></div><div>{v:.0%}</div></div>'
        for k, v in top
    )
    who = f"Fine-tuned model, {d['seconds']:.1f} s" if d["by"] == "model" else "Indentation rule"
    return (
        f'<article><span class="when">{_clock(d["at_ms"] - t0)}</span>{verdict}'
        f'<p class="soft">Detector: {html.escape(_name(d["detector"]))}, line {d["line"]}. '
        f"Decided by: {who}.</p><pre>{_code(d['prompt'])}</pre>{bars}</article>"
    )


def _hint(h: dict, t0: int) -> str:
    c = h["content"]
    code = f"<pre>{html.escape(c['diagram'])}</pre>" if c["diagram"] else ""
    code += "".join(
        f"<p>{html.escape(x['caption'])}</p><pre>{html.escape(x['code'])}</pre>" for x in c["code"]
    )
    by = "written by the base model" if h["written_by"] == "model" else "from a template"
    return (
        f'<article class="hint"><span class="when">{_clock(h["at_ms"] - t0)}</span>'
        f'<b class="flag">Hint, level {h["level"]} of 5</b><p>{html.escape(c["text"])}</p>{code}'
        f'<p class="soft">Line {h["line"]}, {by}.</p></article>'
    )


def page(students: list[dict], most: int = 12) -> str:
    """The sessions with the most to see. ``most`` of them."""
    found = [(r["student"], s) for r in students for s in r["sessions"] if s["decisions"]]
    found.sort(key=lambda x: (-min(len(x[1]["hints"]), 5), len(x[1]["decisions"])))
    options, sections = [], []
    for n, (student, s) in enumerate(found[:most]):
        t0, length = s["start_ms"], max(1, s["end_ms"] - s["start_ms"])

        def at(ms: int, t0=t0, length=length) -> str:
            return f"left:{min(99.5, max(0, (ms - t0) / length * 100)):.2f}%"

        title = f"{student}, {s['assignment']}: {len(s['decisions'])} decisions, " + (
            f"{len(s['hints'])} hint" + ("" if len(s["hints"]) == 1 else "s")
        )
        options.append(f'<option value="s{n}">{html.escape(title)}</option>')
        marks = "".join(
            f'<i class="{"bad" if code == 1 else ""}" style="{at(t)}"></i>'
            for t, code, _ in s["runs"]
        ) + "".join(f'<i class="hint" style="{at(h["at_ms"])}"></i>' for h in s["hints"])
        steps = [(d["at_ms"], 0, _decision(d, t0)) for d in s["decisions"]]
        steps += [(h["at_ms"], 1, _hint(h, t0)) for h in s["hints"]]
        steps += [
            (t, 2, f'<article><span class="when">{_clock(t - t0)}</span><b class="ok">Resolved: '
             f"{html.escape(_name(label))}</b></article>")
            for t, label in s["resolved"]
        ]  # fmt: skip
        errors = sum(code == 1 for _, code, _ in s["runs"])
        sections.append(
            f'<section id="s{n}"><div class="facts"><div><b>{s["edits"]:,}</b>edits</div><div><b>'
            f"{len(s['runs'])}</b>runs</div><div><b>{errors}</b>with an error</div><div><b>"
            f"{len(s['decisions'])}</b>decisions</div><div><b>{len(s['hints'])}</b>hints</div></div>"
            f'<div class="track">{marks}</div><p class="soft">Grey: a run. Light red: a run with '
            f"an error. Dark red: a hint. Total time {_clock(length)}, breaks included.</p>"
            + "".join(x[2] for x in sorted(steps, key=lambda x: x[:2]))
            + "</section>"
        )
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<title>CodePulse-Py replay</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>{STYLE}</style><main>
<h1>CodePulse-Py: replay of recorded sessions</h1>
<p class="soft">Real keystrokes of 2019 students, played through the live analysis. The model was
not trained on these students. They never saw the hints, so they do not react to them.</p>
<select aria-label="Session" onchange="pick(this.value)">{"".join(options)}</select>
{"".join(sections)}</main><script>
function pick(id) {{ document.querySelectorAll("section").forEach(s =>
  s.classList.toggle("on", s.id === id)) }}
pick("s0")</script></html>
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="what", required=True)
    p = sub.add_parser("pack")
    p.add_argument("out", type=Path)
    p.add_argument("--cohort", choices=["2019", "2021"], default="2019")
    p.add_argument("--fold", type=int, choices=range(1, 6), help="test students of one 2021 fold")
    p.add_argument("--limit", type=int, help="number of students")
    p = sub.add_parser("run")
    p.add_argument("packed", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--threshold", type=float, default=0.75)
    p = sub.add_parser("show")
    p.add_argument("results", type=Path)
    p.add_argument("page", type=Path)
    args = ap.parse_args()
    if args.what == "pack":
        if args.fold and args.cohort != "2021":
            ap.error("only 2021 has folds")
        pack(args.out, args.cohort, args.fold, args.limit)
    elif args.what == "run":
        run(args.packed, args.out, args.jobs, args.threshold)
    else:
        args.page.write_text(page(list(results(args.results))))
        print("wrote", args.page)
    return 0


if __name__ == "__main__":
    sys.exit(main())
