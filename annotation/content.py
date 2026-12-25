"""What an annotator sees for each item: code, flagged lines and the ±30 s trace.

For every item the session is replayed (#3) to get the focus file's code at
the item's moment and 30 s later (to see whether the student corrected the
pattern), and the session's edits and runs in the 30 s either side are turned
into a readable trace: consecutive keystrokes are merged ("typed 'abc'"),
pastes are summarised and runs show their outcome (#7).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from detectors import analyse
from features.states import PASTE_CHARS
from replay.engine import FileState
from replay.progsnap import Event

CONTEXT_MS = 30_000
MERGE_GAP_MS = 2_000


@dataclass
class Step:
    t_s: float  # seconds relative to the item's moment
    file: str
    line: int
    action: str  # "typed", "deleted", "replaced", "pasted", "ran"
    text: str = ""
    count: int = 1
    end_s: float = 0.0
    _next_offset: int = field(default=-1, repr=False)

    def describe(self) -> str:
        if self.action == "ran":
            return f"ran {self.file}: {self.text}"
        if self.action == "pasted":
            return f"pasted {self.count} characters at line {self.line}"
        shown = self.text if len(self.text) <= 60 else self.text[:57] + "..."
        return f"{self.action} {shown!r} at line {self.line}"


def _run_text(outcome) -> str:
    if outcome is None:
        return "outcome not logged"
    if outcome.terminated:
        return "stopped by the student"
    if outcome.errored:
        return f"error ({outcome.error_type})" if outcome.error_type else "error"
    return "finished without error"


def trace(events: list[Event], anchor: int, runs: dict, lines_before: dict[int, int]) -> list[dict]:
    lo, hi = anchor - CONTEXT_MS, anchor + CONTEXT_MS
    steps: list[Step] = []
    for e in events:
        if not lo <= e.timestamp <= hi or e.kind not in ("edit", "run"):
            continue
        t = round((e.timestamp - anchor) / 1000, 1)
        if e.kind == "run":
            steps.append(Step(t, e.file, 0, "ran", _run_text(runs.get(e.timestamp))))
            continue
        ins, dele = e.edit.insert, e.edit.delete
        line = lines_before.get(id(e), 0)
        if len(ins) > PASTE_CHARS:
            steps.append(Step(t, e.file, line, "pasted", count=len(ins)))
            continue
        action = "replaced" if ins and dele else "typed" if ins else "deleted"
        last = steps[-1] if steps else None
        if (
            last is not None
            and action in ("typed", "deleted")
            and last.action == action
            and last.file == e.file
            and (e.timestamp - anchor) / 1000 - last.end_s <= MERGE_GAP_MS / 1000
            and (
                (action == "typed" and e.edit.offset == last._next_offset)
                or (action == "deleted" and e.edit.offset + len(dele) == last._next_offset)
            )
        ):
            last.text = last.text + ins if action == "typed" else dele + last.text
            last.end_s = t
            last._next_offset = e.edit.offset + len(ins) if action == "typed" else e.edit.offset
            continue
        text = ins if action == "typed" else dele if action == "deleted" else f"{dele} -> {ins}"
        step = Step(t, e.file, line, action, text, end_s=t)
        step._next_offset = e.edit.offset + len(ins) if action == "typed" else e.edit.offset
        steps.append(step)
    return [
        {"t": s.t_s, "file": s.file, "line": s.line, "what": s.describe(), "action": s.action}
        for s in steps
    ]


def states(item, run_events: list[Event], runs: dict, texts: dict) -> list[dict]:
    """The file 30 s before the moment, at every run and 30 s after it."""
    at = [(item.anchor_ms - CONTEXT_MS, "30 s before")]
    at += [(e.timestamp, f"ran: {_run_text(runs.get(e.timestamp))}") for e in run_events]
    at.append((item.anchor_ms + CONTEXT_MS, "30 s later"))
    return [
        {
            "t": round((int(t) - int(item.anchor_ms)) / 1000, 1),
            "what": what,
            "code": texts.get((t, item.file), ""),
        }
        for t, what in at
    ]


def session_content(items: Iterable, events: list[Event], runs: dict) -> list[dict]:
    """Content for every item of one session (events in replay order).

    ``items`` is a data frame, or any objects with its columns: ``item_id``, ``kind``, ``cohort``,
    ``file``, ``detector``, ``rule`` and ``anchor_ms``.
    """
    items = list(items.itertuples() if hasattr(items, "itertuples") else items)
    anchors = [i.anchor_ms for i in items]
    run_at = {
        a: [e for e in events if e.kind == "run" and abs(e.timestamp - a) <= CONTEXT_MS]
        for a in anchors
    }
    wanted = {t for a in anchors for t in (a - CONTEXT_MS, a, a + CONTEXT_MS)}
    wanted = sorted(wanted | {e.timestamp for es in run_at.values() for e in es})
    files: dict[str, FileState] = {}
    lines_before: dict[int, int] = {}
    texts: dict[tuple[int, str], str] = {}
    pending = iter(events)
    e = next(pending, None)
    for t in wanted:
        while e is not None and e.timestamp <= t:
            if e.kind == "edit":
                f = files.setdefault(e.file, FileState())
                lines_before[id(e)] = f.text.count("\n", 0, min(e.edit.offset, len(f.text))) + 1
                f.apply(e.edit)
            elif e.kind == "checkpoint":
                files.setdefault(e.file, FileState()).checkpoint(e.checkpoint)
            e = next(pending, None)
        for name, f in files.items():
            texts[(t, name)] = f.text
    # Line numbers for edits after the last snapshot time are not needed (outside every trace).
    out = []
    for item in items:
        code = texts.get((item.anchor_ms, item.file), "")
        after = texts.get((item.anchor_ms + CONTEXT_MS, item.file), code)
        flagged = []
        if item.detector:
            flagged = [
                {"line": f.line, "end_line": f.end_line, "message": f.message, "rule": f.rule}
                for f in analyse(code, only=[item.detector]).findings
            ]
        out.append(
            {
                "item_id": item.item_id,
                "kind": item.kind,
                "cohort": item.cohort,
                "file": item.file,
                "detector": item.detector,
                "rule": item.rule,
                "code": code,
                "code_after_30s": after,
                "flagged": flagged,
                "trace": trace(events, int(item.anchor_ms), runs, lines_before),
                "states": states(item, run_at[item.anchor_ms], runs, texts),
            }
        )
    return out
