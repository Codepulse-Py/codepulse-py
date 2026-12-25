"""What the live pipeline asks the model, and when (#23). No database, queue or network here.

The question is the one the model was trained on (docs/finetune_v2.md): for each *persistent*
detector episode, once, 30 s after the pattern first appeared, does the student hold the
misconception? The replay, detectors, episodes and prompt are the offline code. The episodes of the
indentation detector are answered by a rule and need no model.
"""

from __future__ import annotations

import math
from collections.abc import Collection
from dataclasses import dataclass, replace
from types import SimpleNamespace
from typing import TYPE_CHECKING

from annotation.codebook import NONE
from annotation.content import CONTEXT_MS, session_content
from annotation.moves import TRIED, depths_tried
from backend.app.convert import to_replay_events
from detectors import StructuralAnalyzer
from detectors.base import Finding
from features.windows import STRIDE_MS, WINDOW_MS, RunOutcome
from mining.episodes import Episode, EpisodeTracker
from models.fusion_v2 import SYSTEM, prompt
from replay.engine import FileState
from replay.progsnap import Event

if TYPE_CHECKING:  # the hosted platform runs this in the browser, without SQLAlchemy
    from backend.app.db import StoredEvent

# An answer later than this helps nobody: the model was down, or events arrived after a long
# time offline.
MAX_LATE_MS = 5 * 60_000

INDENTATION = "indentation_scope"
# How often the rule was right on the 183 labelled candidates of 2021 and the 2019 training half:
# 17 of 28 when it said yes, 152 of 155 when it said no.
RULE_YES, RULE_NO = 17 / 28, 152 / 155

Key = tuple[int, str, str, str]  # (start of the episode in ms, file, detector, rule)


@dataclass(frozen=True)
class Candidate:
    key: Key
    line: int
    present: bool  # is the pattern still in the code?
    messages: list[dict]  # the chat prompt
    probs: dict[str, float] | None = None  # the rule's answer; None: ask the model


@dataclass(frozen=True)
class Step:
    ready: list[Candidate]
    next_ms: int | None  # when to look again even if the student does nothing


def decision_ms(t0: int, start_ms: int) -> int:
    """End of the first window that ends at least 30 s after the start of the episode."""
    return t0 + math.ceil((start_ms + CONTEXT_MS - t0) / STRIDE_MS) * STRIDE_MS


def _key(ep: Episode) -> Key:
    return (ep.start_ms, ep.file, ep.detector, ep.rule)


def indentation_rule(states: list[dict]) -> dict[str, float]:
    """Did one statement run at several depths? (docs/finetune_v2.md)"""
    yes = RULE_YES if depths_tried(states) >= TRIED else 1 - RULE_NO
    return {INDENTATION: yes, NONE: 1 - yes}


class LiveSession:
    """One session as far as it has been read. Running the detectors on every code state is the
    slow part, so it is done once per event and the result is kept."""

    def __init__(self) -> None:
        self.last_id = 0
        self.behind_ms = 0  # server clock minus student clock; set by the worker
        self.events: list[Event] = []
        self.runs: dict[int, RunOutcome] = {}
        self._t0: int | None = None  # first activity: the windows are counted from here
        self._run_start: int | None = None
        self._files: dict[str, FileState] = {}
        self._analyzer = StructuralAnalyzer()
        self._tracker = EpisodeTracker("", "")

    def feed(self, rows: list[StoredEvent]) -> None:
        """The session's next events, in event-id order."""
        if not rows:
            return
        events = to_replay_events(rows, self.events[-1].timestamp if self.events else 0)
        # As ``replay_session``: a code state is settled after its last edit at one timestamp.
        last_edit = {(e.file, e.timestamp): i for i, e in enumerate(events) if e.kind == "edit"}
        for i, (row, e) in enumerate(zip(rows, events, strict=True)):
            if self._t0 is None and e.kind in ("edit", "run"):
                self._t0 = e.timestamp
            if e.kind == "edit":
                state = self._files.setdefault(e.file, FileState())
                state.apply(e.edit)
                if last_edit[(e.file, e.timestamp)] == i:
                    found = self._analyzer.analyse(e.file, state.text)
                    self._tracker.observe(e, e.file, state.text, found.findings)
                    # The 2021 logs have this for every edit, and a feature is made from it.
                    events[i] = replace(e, compilable=found.parsed)
            elif row.kind == "run_start":
                self._run_start = e.timestamp
            elif row.kind == "run_end" and self._run_start is not None:
                # Read as ``features.run_outcomes`` reads the 2021 logs.
                code = row.data["exit_code"]
                self.runs[self._run_start] = RunOutcome(
                    code == 1, code not in (0, 1), row.data["error_type"], e.timestamp
                )
                self._run_start = None
        self.events += events
        self.last_id = rows[-1].event_id

    def _episodes(self, now: int) -> list[Episode]:
        """As ``mine_session``, but a pattern still in the code has lasted until ``now``."""
        runs = [e.timestamp for e in self.events if e.kind == "run"]
        out = []
        for ep in [*self._tracker.closed, *self._tracker.open.values()]:
            end = ep.end_ms or max(ep.start_ms, now if ep.absent_since is None else ep.absent_since)
            during = sum(ep.start_ms <= t <= end for t in runs)
            out.append(replace(ep, end_ms=end, runs_during=during))
        return out

    def present(self) -> set[Key]:
        """Episodes whose pattern is in the code now."""
        return {_key(ep) for ep in self._tracker.open.values() if ep.absent_since is None}

    def last_seen(self, detector: str, ignore: Collection[Key] = ()) -> int | None:
        """When the detector's pattern was last in the code. None if it never was."""
        seen = [
            ep.end_ms or ep.absent_since or self.events[-1].timestamp
            for ep in [*self._tracker.closed, *self._tracker.open.values()]
            if ep.detector == detector and _key(ep) not in ignore
        ]
        return max(seen, default=None)

    def finding(self, key: Key) -> tuple[str, Finding] | None:
        """The code of the file and where the pattern is in it. None while it does not parse."""
        _, file, detector, rule = key
        source = self._files[file].text
        found = self._analyzer.analyse(file, source)
        if not found.parsed:
            return None
        hits = (f for f in found.findings if (f.detector, f.rule) == (detector, rule))
        return next(((source, f) for f in hits), None)

    def windows_since(self, since: int | None, now: int) -> int:
        """Windows with activity that ended after ``since`` (None: the start) and up to ``now``."""
        since = self._t0 if since is None else since
        ends = set()
        for e in reversed(self.events):
            if e.timestamp <= since - WINDOW_MS:
                break
            if e.kind in ("edit", "run"):
                step = (e.timestamp - self._t0) // STRIDE_MS
                ends.update(range(step + 1, step + 1 + WINDOW_MS // STRIDE_MS))
        return sum(since < self._t0 + k * STRIDE_MS <= now for k in ends)

    def step(self, now: int, decided: Collection[Key] = ()) -> Step:
        """Episodes to ask the model about at ``now``, on the clock of the events."""
        if self._t0 is None:
            return Step([], None)
        now = max(now, self.events[-1].timestamp)
        ready: list[Episode] = []
        later: list[int] = []
        for ep in self._episodes(now):
            due = decision_ms(self._t0, ep.start_ms)
            if _key(ep) in decided or now - due > MAX_LATE_MS:
                continue
            if due > now:
                later.append(due)
            elif ep.persistent:
                ready.append(ep)
        candidates = self._candidates(ready) if ready else []
        return Step(candidates, min(later, default=None))

    def _candidates(self, ready: list[Episode]) -> list[Candidate]:
        items = [
            SimpleNamespace(
                item_id="",
                kind="candidate",
                cohort="live",
                file=ep.file,
                detector=ep.detector,
                rule=ep.rule,
                anchor_ms=ep.start_ms,
            )
            for ep in ready
        ]
        contents = session_content(items, self.events, self.runs)
        return [
            Candidate(
                key=_key(ep),
                line=ep.line,
                present=ep.absent_since is None,
                messages=[
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": prompt(item)},
                ],
                probs=indentation_rule(item["states"]) if ep.detector == INDENTATION else None,
            )
            for ep, item in zip(ready, contents, strict=True)
        ]
